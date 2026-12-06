"""
圖片生成與圖片庫 API（第三階段模組 E，D-049）

POST /api/conversations/{conv_id}/images/generate
- 只接自架 OpenAI 相容生圖伺服器（PO 2026-12-02 決定卡）。雲端網址、Gemini／Anthropic 金鑰一律 422。
- 檢查都在寫入訊息、呼叫伺服器之前完成；被擋下時不寫資料、不呼叫。
- 先寫入使用者訊息（提示詞）與 status=streaming 的回覆佔位，再呼叫；結束後如實寫成 completed／failed／aborted（#12）。
- 不重試（#16）；前端中止（斷線）時取消請求並記 aborted（HTTP 499，#5）；每次呼叫寫一筆 usage_logs。
- 生成的圖片存成 attachments（source=generated、prompt），回覆訊息只存 attachment_id（#7）。
- 自架伺服器在本機執行，不計費：不顯示費用確認（D-045 的「每張先預估並確認」是針對付費生圖，本次不接付費服務）。

GET /api/images
- 圖片庫：列出已送出訊息中的圖片（預設只列生成的），可依對話與來源篩選。刪除沿用 DELETE /api/attachments/{id}。
"""
import asyncio
import datetime
import logging
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.chat import CONVERSATION_BUSY_MESSAGE, _chat_error, classify_chat_error, resolve_key_and_base_url
from app.services import active_turns
from app.services.stream_finalizer import run_cleanup
from app.core.config import settings
from app.core.crypto import get_crypto_service
from app.core.database import get_db
from app.models.api_keys import APIKey
from app.models.attachments import Attachment
from app.models.conversations import Conversation
from app.models.messages import Message
from app.services.image_generation import (
    ImageGenBadResponse,
    SavedImage,
    is_cloud_base_url,
    save_generated_image,
)
from app.services.llm import LLMService
from app.services.storage import StorageService
from app.services.usage import UsageService

logger = logging.getLogger("app.api.image_generation")
router = APIRouter(prefix="/api", tags=["ImageGeneration"])

_DISCONNECT_POLL_SECONDS = 0.05
CLOUD_PROVIDERS = ("gemini", "anthropic")


class ImageGenerateRequest(BaseModel):
    prompt: str = Field(..., max_length=20000)
    model: str = Field(..., min_length=1, max_length=255)
    base_url: Optional[str] = Field(None, max_length=2048)
    api_key_id: Optional[int] = None
    size: Optional[str] = Field(None, max_length=32)
    scenario: Optional[str] = "normal"  # 測試用（FakeProvider 情境）


class ImageGenerateResponse(BaseModel):
    user_message_id: int
    assistant_message_id: int
    attachment_id: int
    filename: str
    mime_type: str
    width: int
    height: int
    size: str


class GalleryItem(BaseModel):
    attachment_id: int
    conversation_id: int
    conversation_title: Optional[str] = None
    message_id: Optional[int] = None
    source: str
    prompt: Optional[str] = None
    filename: str
    mime_type: str
    file_size_bytes: int
    created_at: datetime.datetime


class GalleryResponse(BaseModel):
    items: List[GalleryItem]
    total: int


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def _generated_filename(now: datetime.datetime, fmt: str) -> str:
    ext = {"png": "png", "jpeg": "jpg", "webp": "webp"}.get(fmt, "png")
    return f"生成圖片-{now.strftime('%Y%m%d-%H%M%S')}.{ext}"


def _bad_response_error(exc: ImageGenBadResponse, model_name: str, api_key_alias: str) -> Dict[str, Any]:
    return {
        "code": ImageGenBadResponse.code,
        "http_status": 502,
        "provider": "openai",
        "model": model_name,
        "api_key_alias": api_key_alias,
        "message": exc.message,
        "upstream_message": None,
        "retry_after_seconds": None,
        "suspected_windows": None,
        "local_estimate": None,
        "details": {},
    }


@router.post("/conversations/{conv_id}/images/generate", response_model=ImageGenerateResponse)
async def generate_image(
    conv_id: int,
    req_body: ImageGenerateRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    model_name = req_body.model.strip()

    # 1. 對話、提示詞、尺寸
    conv = await db.get(Conversation, conv_id)
    if conv is None:
        _chat_error(404, "NOT_FOUND", "對話室不存在", model_name)
    prompt = (req_body.prompt or "").strip()
    if not prompt:
        _chat_error(422, "IMAGE_PROMPT_EMPTY", "請輸入想生成的圖片內容", model_name)
    max_chars = int(settings.IMAGE_GEN_MAX_PROMPT_CHARS)
    if len(prompt) > max_chars:
        _chat_error(
            422, "IMAGE_PROMPT_TOO_LONG", f"提示詞最多 {max_chars} 字（目前 {len(prompt)} 字）", model_name,
            {"max_chars": max_chars, "length": len(prompt)},
        )
    size = (req_body.size or settings.IMAGE_GEN_DEFAULT_SIZE).strip().lower()
    allowed_sizes = settings.image_gen_sizes
    if size not in allowed_sizes:
        _chat_error(422, "IMAGE_SIZE_INVALID", f"不支援的尺寸：{size}", model_name, {"allowed": allowed_sizes})

    # 2. 金鑰與自架網址（規則同 /chat，P-06）；只接自架生圖伺服器
    key_obj, effective_base_url = await resolve_key_and_base_url(db, req_body.api_key_id, req_body.base_url)
    if (
        not effective_base_url
        or is_cloud_base_url(effective_base_url)
        or (key_obj is not None and (key_obj.provider or "").lower() in CLOUD_PROVIDERS)
    ):
        _chat_error(
            422,
            "IMAGE_GEN_SELF_HOSTED_ONLY",
            "目前只支援自架生圖伺服器（OpenAI 相容的 /v1/images/generations，例如 stable-diffusion.cpp 的 sd-server、LocalAI）。"
            "LM Studio、Gemini、Claude 都不能用來生圖。",
            model_name,
        )

    # 3. 對話還在產生回覆時不能生圖（避免兩個回覆交錯）
    # D-055：改看記憶體登記（services/active_turns.py），停止後收尾還在寫入時不會被資料庫的 streaming 誤擋
    if not active_turns.claim(conv_id):
        _chat_error(409, "CONVERSATION_BUSY", CONVERSATION_BUSY_MESSAGE, model_name)
    try:
        return await _generate_and_save(
            conv_id=conv_id,
            conv=conv,
            req_body=req_body,
            request=request,
            db=db,
            key_obj=key_obj,
            effective_base_url=effective_base_url,
            model_name=model_name,
            prompt=prompt,
            size=size,
        )
    finally:
        active_turns.release(conv_id)


async def _generate_and_save(
    *,
    conv_id: int,
    conv: Conversation,
    req_body: "ImageGenerateRequest",
    request: Request,
    db: AsyncSession,
    key_obj: Optional[APIKey],
    effective_base_url: Optional[str],
    model_name: str,
    prompt: str,
    size: str,
):
    # 4. 解密金鑰（自架伺服器通常不需要金鑰）
    if key_obj is not None:
        try:
            decrypted_key = get_crypto_service().decrypt(key_obj.encrypted_key or "")
        except Exception:
            raise HTTPException(status_code=500, detail="金鑰解密失敗，請檢查 Master Key 設定")
    else:
        decrypted_key = "local-no-key"
    api_key_id_val = key_obj.id if key_obj else None
    api_key_alias = key_obj.alias if key_obj else "自架 API"

    # 5. 寫入使用者訊息與回覆佔位（#12）
    now = _now()
    gen_meta = {"size": size}
    user_msg = Message(
        conversation_id=conv_id,
        role="user",
        status="completed",
        content_blocks=[{"type": "text", "text": prompt}],
        api_key_id=api_key_id_val,
        model=model_name,
        metadata_={"image_generation": dict(gen_meta)},
        created_at=now,
    )
    db.add(user_msg)
    await db.flush()
    asst_msg = Message(
        conversation_id=conv_id,
        role="assistant",
        status="streaming",
        content_blocks=[],
        api_key_id=api_key_id_val,
        model=model_name,
        metadata_={"image_generation": dict(gen_meta)},
        created_at=now,
    )
    db.add(asst_msg)
    if conv.title == "新對話":
        conv.title = prompt[:30].strip() or conv.title
    conv.updated_at = now
    await db.commit()
    await db.refresh(user_msg)
    await db.refresh(asst_msg)
    user_msg_id, asst_msg_id = user_msg.id, asst_msg.id
    # D-055：生圖可能超過開始前登記的保留時間，改登記這則回覆，收尾寫完才移除
    active_turns.mark_streaming(conv_id, asst_msg_id)

    # 6. 呼叫生圖伺服器（不重試）；前端中止時取消請求
    llm_service = LLMService()
    start_time = datetime.datetime.now()
    call_task = asyncio.create_task(
        llm_service.generate_image(
            model_name=model_name,
            prompt=prompt,
            size=size,
            decrypted_api_key=decrypted_key,
            base_url=effective_base_url,
            scenario=req_body.scenario or "normal",
        )
    )
    is_aborted = False
    cancelled = False
    failed_info: Optional[Dict[str, Any]] = None
    saved: Optional[SavedImage] = None
    att_id: Optional[int] = None
    filename = ""
    try:
        while not call_task.done():
            await asyncio.wait({call_task}, timeout=_DISCONNECT_POLL_SECONDS)
            if call_task.done():
                break
            if await request.is_disconnected():
                is_aborted = True
                break
        if not is_aborted:
            raw = call_task.result()
            saved = await save_generated_image(conv_id, raw)
    except (asyncio.CancelledError, GeneratorExit):
        is_aborted = True
        cancelled = True
        raise
    except ImageGenBadResponse as exc:
        failed_info = _bad_response_error(exc, model_name, api_key_alias)
    except Exception as exc:
        failed_info = classify_chat_error(
            e=exc,
            model_name=model_name,
            api_key_alias=api_key_alias,
            decrypted_key=decrypted_key,
            base_url=effective_base_url,
        )
        # 自架生圖伺服器最常見的兩種失敗，改成看得懂的說明（分類碼不變）
        if failed_info.get("code") == "NETWORK_ERROR":
            failed_info["message"] = "連不到生圖伺服器，請確認它已經啟動、網址正確（例如 http://127.0.0.1:7860/v1）"
        elif failed_info.get("code") == "MODEL_NOT_FOUND":
            failed_info["message"] = (
                f"生圖伺服器找不到模型「{model_name}」或不支援 /images/generations，請確認模型名稱與伺服器類型"
            )
    finally:

        async def _finalize() -> None:
            nonlocal att_id, filename
            status_str = "aborted" if is_aborted else ("failed" if failed_info else "completed")
            in_tok = max(llm_service.estimate_text_tokens(model_name, prompt, base_url=effective_base_url), 1)
            try:
                msg = await db.get(Message, asst_msg_id, populate_existing=True)
                meta = dict((msg.metadata_ if msg else None) or {"image_generation": dict(gen_meta)})
                gen = dict(meta.get("image_generation") or gen_meta)
                if saved is not None and status_str == "completed":
                    filename = _generated_filename(now, saved.format)
                    att = Attachment(
                        conversation_id=conv_id,
                        message_id=asst_msg_id,
                        attachment_type="image",
                        original_filename=filename,
                        mime_type=saved.mime_type,
                        file_size_bytes=saved.size_bytes,
                        storage_relpath=saved.relpath,
                        sha256=saved.sha256,
                        source="generated",
                        prompt=prompt,
                    )
                    db.add(att)
                    await db.flush()
                    att_id = att.id
                    gen.update({"width": saved.width, "height": saved.height})
                    if msg is not None:
                        msg.content_blocks = [
                            {"type": "image", "attachment_id": att.id, "mime_type": saved.mime_type, "filename": filename}
                        ]
                if failed_info:
                    meta["error"] = failed_info
                meta["image_generation"] = gen
                if msg is not None:
                    msg.status = status_str
                    msg.metadata_ = meta
                    msg.usage = {"input_tokens": in_tok, "output_tokens": 0, "is_estimated": True}
                await db.commit()
            except Exception as err:
                logger.exception("生圖結果寫入資料庫失敗：%s", err)
                if saved is not None and att_id is None:
                    await StorageService().delete_file(saved.relpath)
            try:
                if is_aborted:
                    http_status_val = 499
                elif failed_info:
                    http_status_val = failed_info.get("http_status") or 500
                else:
                    http_status_val = 200
                await UsageService(db).record_usage(
                    api_key=key_obj if api_key_id_val is not None else None,
                    model=model_name,
                    input_tokens=in_tok,
                    output_tokens=0,
                    is_estimated=True,
                    status="aborted" if is_aborted else ("failed" if failed_info else "success"),
                    http_status=http_status_val,
                    error_code=(failed_info or {}).get("code"),
                    error_message=(failed_info or {}).get("upstream_message"),
                    retry_after_seconds=(failed_info or {}).get("retry_after_seconds"),
                    latency_ms=int((datetime.datetime.now() - start_time).total_seconds() * 1000),
                )
            except Exception as err:
                logger.exception("生圖寫入用量紀錄失敗：%s", err)

        async def _cleanup() -> None:
            # D-055：停止呼叫與寫入結果放在同一個收尾；被取消時在獨立 task 跑完（asyncio.shield 擋不住 anyio 的持續取消）
            try:
                if not call_task.done():
                    call_task.cancel()
                await asyncio.gather(call_task, return_exceptions=True)
                await _finalize()
            finally:
                active_turns.mark_finished(asst_msg_id)

        await run_cleanup(_cleanup(), cancelled)

    if is_aborted:
        return JSONResponse(status_code=499, content={"detail": {"error": {"code": "CLIENT_ABORTED", "message": "已取消"}}})
    if failed_info is not None:
        raise HTTPException(
            status_code=int(failed_info.get("http_status") or 502),
            detail={"error": {**failed_info, "details": {**(failed_info.get("details") or {}), "assistant_message_id": asst_msg_id}}},
        )
    if att_id is None or saved is None:
        raise HTTPException(status_code=500, detail={"error": {"code": "SERVER_ERROR", "message": "生成的圖片無法存檔"}})

    return ImageGenerateResponse(
        user_message_id=user_msg_id,
        assistant_message_id=asst_msg_id,
        attachment_id=att_id,
        filename=filename,
        mime_type=saved.mime_type,
        width=saved.width,
        height=saved.height,
        size=size,
    )


@router.get("/images", response_model=GalleryResponse)
async def list_gallery_images(
    source: Literal["generated", "upload", "all"] = "generated",
    conversation_id: Optional[int] = None,
    limit: int = Query(60, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
):
    """圖片庫：已送出訊息中的圖片（還沒送出的暫存圖片不列入），新的在前。"""
    conditions = [Attachment.attachment_type == "image", Attachment.message_id.is_not(None)]
    if source != "all":
        conditions.append(Attachment.source == source)
    if conversation_id is not None:
        conditions.append(Attachment.conversation_id == conversation_id)

    total = int((await db.execute(select(func.count(Attachment.id)).where(*conditions))).scalar() or 0)
    stmt = (
        select(Attachment, Conversation.title)
        .join(Conversation, Conversation.id == Attachment.conversation_id)
        .where(*conditions)
        .order_by(Attachment.id.desc())
        .limit(limit)
        .offset(offset)
    )
    rows = (await db.execute(stmt)).all()
    items = [
        GalleryItem(
            attachment_id=att.id,
            conversation_id=att.conversation_id,
            conversation_title=title,
            message_id=att.message_id,
            source=att.source or "upload",
            prompt=att.prompt,
            filename=att.original_filename,
            mime_type=att.mime_type,
            file_size_bytes=int(att.file_size_bytes or 0),
            created_at=att.created_at,
        )
        for att, title in rows
    ]
    return GalleryResponse(items=items, total=total)
