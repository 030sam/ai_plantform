"""
情境式快捷欄 API（第三階段第二批模組 G，P3-37，D-045 第 5 點 / D-047）

POST /api/conversations/{conv_id}/messages/{message_id}/quick-replies
- 一則已完成的 assistant 訊息，請模型建議 2 ~ 4 個下一步按鈕，存到該訊息的 messages.metadata.quick_replies。
- 已經產生過就直接回傳，不會再呼叫模型（重新整理頁面、切換對話不會重複花費）。
- 這次呼叫和一般對話相同：金鑰檢查、付費額度預檢、num_retries=0 不重試（#24）、逐次寫 usage_logs、
  前端中止（斷線）時取消上游呼叫並記為 aborted（#5）。
- 失敗不影響原本的回答；前端只顯示一行提示。
"""
import asyncio
import datetime
import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.chat import _chat_error, classify_chat_error, resolve_usage_tokens
from app.core.crypto import get_crypto_service
from app.core.database import get_db
from app.models.messages import Message
from app.services.keys_repository import BaseUrlOverrideError, KeysRepository, resolve_effective_base_url
from app.services.llm import LLMService
from app.services.quick_replies import blocks_to_text, build_quick_reply_messages, parse_quick_replies
from app.services.quota import check_projected_quota
from app.services.usage import UsageService, compute_request_cost, resolve_model_pricing
from app.services.stream_finalizer import run_cleanup

logger = logging.getLogger("app.api.quick_replies")
router = APIRouter(prefix="/api/conversations", tags=["QuickReplies"])

_DISCONNECT_POLL_SECONDS = 0.05


class QuickReplyRequest(BaseModel):
    api_key_id: Optional[int] = None
    model: str = Field(..., min_length=1, max_length=255)
    base_url: Optional[str] = Field(None, max_length=2048)
    scenario: Optional[str] = "normal"  # 測試用（FakeProvider 情境）


class QuickReplyItem(BaseModel):
    label: str
    prompt: str


class QuickReplyResponse(BaseModel):
    message_id: int
    items: List[QuickReplyItem]
    cached: bool
    model: Optional[str] = None


def _cached_payload(meta: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    cached = meta.get("quick_replies")
    if isinstance(cached, dict) and isinstance(cached.get("items"), list):
        return cached
    return None


@router.post("/{conv_id}/messages/{message_id}/quick-replies", response_model=QuickReplyResponse)
async def create_quick_replies(
    conv_id: int,
    message_id: int,
    req_body: QuickReplyRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    model_name = req_body.model.strip()

    # 1. 只接受本對話、已完成的 assistant 訊息
    msg = await db.get(Message, message_id)
    if msg is None or msg.conversation_id != conv_id or msg.role != "assistant":
        _chat_error(404, "NOT_FOUND", "找不到這則回覆", model_name)
    if msg.status != "completed":
        _chat_error(409, "QUICK_REPLY_NOT_READY", "回覆尚未完成，無法產生建議", model_name)

    meta = dict(msg.metadata_ or {})
    cached = _cached_payload(meta)
    if cached is not None:
        return QuickReplyResponse(
            message_id=message_id,
            items=[QuickReplyItem(**it) for it in cached["items"] if isinstance(it, dict) and "label" in it and "prompt" in it],
            cached=True,
            model=cached.get("model"),
        )

    assistant_text = blocks_to_text(msg.content_blocks).strip()
    if not assistant_text:
        return QuickReplyResponse(message_id=message_id, items=[], cached=False, model=model_name)

    prev_user = (
        await db.execute(
            select(Message)
            .where(Message.conversation_id == conv_id, Message.id < message_id, Message.role == "user")
            .order_by(Message.id.desc())
            .limit(1)
        )
    ).scalars().first()
    user_text = blocks_to_text(prev_user.content_blocks) if prev_user else ""

    # 2. 金鑰與自架網址（規則同 /chat，P-06）
    key_obj = None
    if req_body.api_key_id is not None:
        key_obj = await KeysRepository(db).get_by_id(req_body.api_key_id, include_deleted=False)
        if not key_obj:
            _chat_error(409, "KEY_UNUSABLE", "此金鑰不存在或已被刪除", model_name)
    try:
        effective_base_url = resolve_effective_base_url(key_obj, req_body.base_url)
    except BaseUrlOverrideError as exc:
        _chat_error(409, "KEY_UNUSABLE", str(exc), model_name)
    if key_obj is None and not effective_base_url:
        _chat_error(409, "KEY_UNUSABLE", "請先選擇可用 API Key，或設定自架 API 位置", model_name)

    messages = build_quick_reply_messages(user_text, assistant_text)
    llm_service = LLMService()

    # 3. 付費額度預檢（含本次預估輸入）；被擋就不呼叫模型
    projected_tokens = max(llm_service.estimate_tokens(model_name, messages, base_url=effective_base_url), 1)
    projected_usd: Optional[float] = None
    if key_obj is not None and (key_obj.billing_mode or "free").lower() == "paid":
        pricing = await resolve_model_pricing(db, model_name)
        if pricing is not None and (key_obj.hard_limit_usd is not None or key_obj.soft_limit_usd is not None):
            projected_usd = compute_request_cost(pricing, projected_tokens, 0)
    quota_res = await check_projected_quota(
        db, key_obj, model_name, projected_tokens_high=projected_tokens, projected_usd_high=projected_usd
    )
    if quota_res["blocked"]:
        _chat_error(
            quota_res.get("http_status", 403), quota_res["code"], quota_res["message"], model_name, quota_res.get("details", {})
        )

    # 4. 解密金鑰
    if key_obj is not None:
        try:
            decrypted_key = get_crypto_service().decrypt(key_obj.encrypted_key or "")
        except Exception:
            raise HTTPException(status_code=500, detail="金鑰解密失敗，請檢查 Master Key 設定")
    else:
        decrypted_key = "local-no-key"
    api_key_id_val = key_obj.id if key_obj else None
    api_key_alias = key_obj.alias if key_obj else "自架 API"

    # 5. 呼叫模型（不重試）；前端中止時取消上游呼叫
    state: Dict[str, Any] = {"text": "", "usage": None}
    start_time = datetime.datetime.now()
    stream = llm_service.stream_chat(
        model_name=model_name,
        messages=messages,
        decrypted_api_key=decrypted_key,
        base_url=effective_base_url,
        scenario=req_body.scenario or "normal",
    )

    async def _consume() -> None:
        async for chunk in stream:
            choices = chunk.get("choices") or []
            if choices:
                delta = choices[0].get("delta") or {}
                piece = delta.get("content") or ""
                if piece:
                    state["text"] += piece
            if chunk.get("usage"):
                state["usage"] = chunk["usage"]

    is_aborted = False
    cancelled = False
    failed_info: Optional[Dict[str, Any]] = None
    consume_task = asyncio.create_task(_consume())
    try:
        while not consume_task.done():
            await asyncio.wait({consume_task}, timeout=_DISCONNECT_POLL_SECONDS)
            if consume_task.done():
                break
            if await request.is_disconnected():
                is_aborted = True
                break
        if not is_aborted:
            consume_task.result()
    except (asyncio.CancelledError, GeneratorExit):
        is_aborted = True
        cancelled = True
        raise
    except Exception as exc:
        failed_info = classify_chat_error(
            e=exc,
            model_name=model_name,
            api_key_alias=api_key_alias,
            decrypted_key=decrypted_key,
            base_url=effective_base_url,
        )
    finally:

        async def _finalize() -> None:
            # D-055：停止上游與寫用量放在同一個收尾；被取消時在獨立 task 跑完（見 services/stream_finalizer.py）
            if not consume_task.done():
                consume_task.cancel()
            await asyncio.gather(consume_task, return_exceptions=True)
            try:
                await stream.aclose()
            except Exception:
                pass
            try:
                in_tok, out_tok, tok_is_est = resolve_usage_tokens(
                    llm_service=llm_service,
                    model_name=model_name,
                    normalized_messages=messages,
                    accumulated_text=state["text"],
                    final_usage=state["usage"],
                    base_url=effective_base_url,
                )
                usage_status = "aborted" if is_aborted else ("failed" if failed_info else "success")
                if is_aborted:
                    http_status_val = 499
                elif failed_info:
                    http_status_val = failed_info.get("http_status") or 500
                else:
                    http_status_val = 200
                key_in_db = key_obj if api_key_id_val is not None else None
                await UsageService(db).record_usage(
                    api_key=key_in_db,
                    model=model_name,
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    is_estimated=bool(is_aborted or failed_info or tok_is_est),
                    status=usage_status,
                    http_status=http_status_val,
                    error_code=(failed_info or {}).get("code"),
                    error_message=(failed_info or {}).get("upstream_message"),
                    retry_after_seconds=(failed_info or {}).get("retry_after_seconds"),
                    latency_ms=int((datetime.datetime.now() - start_time).total_seconds() * 1000),
                )
            except Exception as err:
                logger.exception("快捷欄建議寫入用量紀錄失敗：%s", err)

        await run_cleanup(_finalize(), cancelled)

    if is_aborted:
        return JSONResponse(status_code=499, content={"detail": {"error": {"code": "CLIENT_ABORTED", "message": "已取消"}}})
    if failed_info is not None:
        raise HTTPException(
            status_code=int(failed_info.get("http_status") or 502),
            detail={"error": failed_info},
        )

    # 6. 解析並存到訊息 metadata（格式不符就存空清單，不重試）
    items = parse_quick_replies(state["text"])
    payload = {
        "items": items,
        "model": model_name,
        "created_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    }
    fresh = await db.get(Message, message_id, populate_existing=True)
    if fresh is not None:
        fresh_meta = dict(fresh.metadata_ or {})
        fresh_meta["quick_replies"] = payload
        fresh.metadata_ = fresh_meta
        await db.commit()

    return QuickReplyResponse(
        message_id=message_id,
        items=[QuickReplyItem(**it) for it in items],
        cached=False,
        model=model_name,
    )
