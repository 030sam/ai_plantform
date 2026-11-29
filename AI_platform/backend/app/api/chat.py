import json
import re
import asyncio
import datetime
import logging
from typing import Annotated, List, Literal, Optional, Dict, Any, Union
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel, BeforeValidator, Field
from app.core.database import get_db, AsyncSessionLocal
from app.core.crypto import get_crypto_service, CryptoService
from app.models.conversations import Conversation
from app.models.chat_modes import ChatMode
from app.models.messages import Message
from app.models.api_keys import APIKey
from app.services.keys_repository import BaseUrlOverrideError, KeysRepository, resolve_effective_base_url
from app.services.llm import LLMService
from app.services.usage import UsageService, compute_request_cost, describe_tier_impact, resolve_model_pricing
from app.services.quota import check_projected_quota
from app.services.fake_provider import FakeProviderError

logger = logging.getLogger("app.api.chat")
router = APIRouter(prefix="/api/conversations", tags=["Chat"])


def classify_chat_error(
    e: Exception,
    model_name: str,
    api_key_alias: str,
    decrypted_key: str = "",
    base_url: Optional[str] = None,
    local_estimate: Optional[Dict[str, int]] = None,
    suspected_windows: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    依 06-spec-amendments.md §B.4.1 與 04-api-contract.md 6.4:
    把上游或系統例外分類為：
    RATE_LIMITED, QUOTA_EXHAUSTED, AUTH_FAILED, MODEL_NOT_FOUND, TIMEOUT, NETWORK_ERROR, SERVER_ERROR, UNKNOWN
    並遮罩金鑰與自架位址、長度截斷、解析 retry_after_seconds。
    """
    raw_msg = str(e)
    masked_msg = raw_msg
    if decrypted_key and len(decrypted_key) >= 6:
        masked_msg = masked_msg.replace(decrypted_key, "[MASKED_KEY]")
    if base_url and base_url.strip():
        masked_msg = masked_msg.replace(base_url.strip(), "[MASKED_URL]")
    masked_msg = CryptoService.mask_secrets_in_text(masked_msg)
    # 截斷過長錯誤字串（上限 500 字）
    if len(masked_msg) > 500:
        masked_msg = masked_msg[:500] + "... (truncated)"

    provider = LLMService().get_model_info(model_name, base_url=base_url).get("provider", "unknown")

    http_status: Optional[int] = None
    retry_after_seconds: Optional[int] = None
    code: str = "UNKNOWN"
    user_message: str = "處理請求時發生未預期的錯誤"
    resolved_suspected: Optional[List[str]] = list(suspected_windows) if suspected_windows is not None else None
    resolved_estimate: Optional[Dict[str, int]] = dict(local_estimate) if local_estimate is not None else None

    if isinstance(e, FakeProviderError):
        http_status = e.status_code
        code = e.error_code
        retry_after_seconds = e.retry_after
    else:
        # 嘗試從例外屬性讀取 status_code 或 response
        http_status = getattr(e, "status_code", None)
        if http_status is None:
            resp = getattr(e, "response", None)
            if resp:
                http_status = getattr(resp, "status_code", None)

        # 嘗試讀取 retry_after
        retry_val = getattr(e, "retry_after", None)
        if retry_val is not None:
            try:
                retry_after_seconds = int(retry_val)
            except (ValueError, TypeError):
                pass

        # 嘗試從 headers 讀取 retry-after
        if retry_after_seconds is None:
            headers = getattr(e, "headers", None) or getattr(getattr(e, "response", None), "headers", None)
            if headers and hasattr(headers, "get"):
                header_retry = headers.get("retry-after") or headers.get("Retry-After")
                if header_retry:
                    try:
                        retry_after_seconds = int(header_retry)
                    except (ValueError, TypeError):
                        pass

        # 從訊息本文 regex 解析 retry 秒數 (例如 "retry after 15s" 或 "retry in 10 seconds")
        if retry_after_seconds is None:
            retry_match = re.search(r'retry\s+(?:after|in)\s+(\d+)\s*(?:seconds|s)?', raw_msg, re.IGNORECASE)
            if retry_match:
                try:
                    retry_after_seconds = int(retry_match.group(1))
                except (ValueError, TypeError):
                    pass

        # 判斷分類 code
        err_lower = raw_msg.lower()
        class_name = e.__class__.__name__.lower()

        if http_status == 429 or "rate_limit" in class_name or "rate limit" in err_lower or "429" in err_lower or "resource_exhausted" in err_lower:
            if "quota" in err_lower or ("exhausted" in err_lower and "rate" not in err_lower):
                code = "QUOTA_EXHAUSTED"
                http_status = http_status or 429
            else:
                code = "RATE_LIMITED"
                http_status = http_status or 429
        elif http_status in (401, 403) or "auth" in class_name or "permission" in class_name or "unauthorized" in err_lower or "api_key" in err_lower or "invalid api key" in err_lower:
            code = "AUTH_FAILED"
            http_status = http_status or 401
        elif http_status == 404 or "notfound" in class_name or "not found" in err_lower or "is not found for api version" in err_lower:
            code = "MODEL_NOT_FOUND"
            http_status = http_status or 404
        elif http_status in (408, 504) or "timeout" in class_name or "timed out" in err_lower:
            code = "TIMEOUT"
            http_status = http_status or 408
        elif "connection" in class_name or "network" in class_name or "connection error" in err_lower or "connecterror" in class_name:
            code = "NETWORK_ERROR"
            http_status = http_status or 503
        elif "provider not provided" in err_lower or "llm provider not provided" in err_lower or "badrequesterror" in class_name or "bad_request" in err_lower:
            code = "INVALID_REQUEST"
            http_status = http_status or 400
        elif http_status in (500, 502, 503) or "server" in class_name:
            code = "SERVER_ERROR"
            http_status = http_status or 500
        else:
            code = "UNKNOWN"
            http_status = http_status or 500

    # 給使用者看的簡短說明 (繁體中文)
    if code == "RATE_LIMITED":
        user_message = "請求過於頻繁（達到 Rate Limit），請稍後再試"
        if resolved_suspected is None:
            resolved_suspected = []
    elif code == "QUOTA_EXHAUSTED":
        user_message = "額度已用罄（Quota Exhausted），請至供應商控制台確認額度"
        if resolved_suspected is None:
            resolved_suspected = []
    elif code == "AUTH_FAILED":
        user_message = "金鑰無效或身分驗證失敗，請檢查 API Key 是否正確"
    elif code == "MODEL_NOT_FOUND":
        user_message = f"模型不存在或無法存取：{model_name}"
    elif code == "TIMEOUT":
        user_message = "呼叫模型逾時，請稍後重試"
    elif code == "NETWORK_ERROR":
        user_message = "網路連線異常，無法連線至模型供應商"
    elif code == "SERVER_ERROR":
        user_message = "模型供應商或伺服器發生內部錯誤"
    elif code == "INVALID_REQUEST":
        user_message = "模型調用參數或前綴設定不正確，請確認模型供應商設定"
    else:
        user_message = "處理請求時發生未預期的錯誤"

    return {
        "code": code,
        "http_status": http_status,
        "provider": provider,
        "model": model_name,
        "api_key_alias": api_key_alias,
        "message": user_message,
        "upstream_message": masked_msg,
        "retry_after_seconds": retry_after_seconds,
        "suspected_windows": resolved_suspected,
        "local_estimate": resolved_estimate,
        "details": {}
    }


class TextContentBlock(BaseModel):
    type: Literal["text"] = "text"
    text: str


class FileContentBlock(BaseModel):
    type: Literal["file"]
    attachment_id: int
    mime_type: str = "application/pdf"
    filename: str


class ImageContentBlock(BaseModel):
    type: Literal["image"]
    attachment_id: int
    mime_type: str = "image/png"
    caption: Optional[str] = None


def _default_block_type(v: Any) -> Any:
    if isinstance(v, dict) and "type" not in v:
        return {**v, "type": "text"}
    return v


ContentBlock = Annotated[
    Union[TextContentBlock, FileContentBlock, ImageContentBlock],
    BeforeValidator(_default_block_type),
    Field(discriminator="type"),
]


class ChatRequest(BaseModel):
    content_blocks: List[ContentBlock] = Field(..., min_length=1)
    api_key_id: Optional[int] = None
    model: str
    base_url: Optional[str] = None
    mode_id: Optional[int] = None
    scenario: Optional[str] = "normal"  # 測試用：normal | 429 | mid_error
    # D-034：使用者已在介面按下「同意」接受長上下文階梯價
    confirm_tiered_pricing: bool = False


def sse_format(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def resolve_usage_tokens(
    llm_service: LLMService,
    model_name: str,
    normalized_messages: List[Dict[str, Any]],
    accumulated_text: str,
    final_usage: Optional[Dict[str, Any]],
    base_url: Optional[str] = None,
) -> tuple[int, int, bool]:
    """
    統一解析本次對話的輸入／輸出 Token 數與是否為估算值，避免多處重複或使用粗略字數 // 4。
    """
    est_in = max(llm_service.estimate_tokens(model_name, normalized_messages, base_url=base_url), 1)
    est_out = llm_service.estimate_text_tokens(model_name, accumulated_text, base_url=base_url) if accumulated_text else 0

    if final_usage:
        prompt_tok = final_usage.get("prompt_tokens")
        completion_tok = final_usage.get("completion_tokens")
        in_tok = int(prompt_tok) if prompt_tok is not None else est_in
        out_tok = int(completion_tok) if completion_tok is not None else est_out
        is_est = (prompt_tok is None) or (completion_tok is None)
        return in_tok, out_tok, is_est

    return est_in, est_out, True


@router.post("/{conv_id}/chat")
async def chat_stream(
    conv_id: int,
    req_body: ChatRequest,
    request: Request,
    db: AsyncSession = Depends(get_db)
):
    # 1. 驗證對話室
    conv = await db.get(Conversation, conv_id)
    if not conv:
        raise HTTPException(status_code=404, detail="對話室不存在")

    # 2. 驗證金鑰或自架 API 位置
    key_obj = None
    if req_body.api_key_id is not None:
        repo = KeysRepository(db)
        key_obj = await repo.get_by_id(req_body.api_key_id, include_deleted=False)
        if not key_obj:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"error": {"code": "KEY_UNUSABLE", "message": "此金鑰不存在或已被刪除，無法發送訊息"}}
            )

    try:
        effective_base_url = resolve_effective_base_url(key_obj, req_body.base_url)
    except BaseUrlOverrideError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error": {"code": "KEY_UNUSABLE", "message": str(exc)}},
        )

    if key_obj is None and not effective_base_url:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error": {"code": "KEY_UNUSABLE", "message": "請先選擇可用 API Key，或設定自架 API 位置"}}
        )

    # 3. 載入對話歷史並依序執行：滑動視窗 -> MessageNormalizer (P2-10 / Q31-A)
    #    並於送往額度預檢前估算本次請求 Token（P-09）
    from app.services.context_window import ContextWindowService
    from app.normalizer.message_normalizer import MessageNormalizer

    user_text_parts = [b.text for b in req_body.content_blocks if isinstance(b, TextContentBlock)]
    user_text = "".join(user_text_parts)
    stored_user_blocks = [b.model_dump() for b in req_body.content_blocks]
    model_name = req_body.model

    effective_mode_id = req_body.mode_id if req_body.mode_id is not None else conv.mode_id
    mode_system_prompt: Optional[str] = None
    if effective_mode_id is not None:
        mode_obj = await db.get(ChatMode, effective_mode_id)
        if mode_obj and mode_obj.system_prompt and mode_obj.system_prompt.strip():
            mode_system_prompt = mode_obj.system_prompt.strip()

    hist_stmt = (
        select(Message)
        .where(Message.conversation_id == conv_id)
        .order_by(Message.id.asc())
    )
    hist_res = await db.execute(hist_stmt)
    history_rows = hist_res.scalars().all()

    raw_history = [
        {
            "role": m.role,
            "status": m.status,
            "content": m.content_blocks,
        }
        for m in history_rows
    ]
    raw_history.append({
        "role": "user",
        "status": "completed",
        "content": stored_user_blocks,
    })

    window_service = ContextWindowService()
    windowed = window_service.apply_sliding_window(
        raw_history,
        model_name=model_name,
        system_prompt=mode_system_prompt,
        base_url=effective_base_url,
    )
    normalized_messages = MessageNormalizer.normalize(windowed)

    # 4. 送上游前檢查付費 Key 軟／硬上限（含本次預估輸入用量 P-09）與未知單價防呆 (P1-25)
    llm_est_svc = LLMService()
    projected_tokens_high = sum(
        llm_est_svc.estimate_text_tokens(model_name, str(m.get("content") or ""), base_url=effective_base_url) + 4
        for m in normalized_messages
    )
    projected_usd_high: Optional[float] = None
    tier_impact: Optional[Dict[str, Any]] = None
    if key_obj is not None and (key_obj.billing_mode or "free").lower() == "paid":
        pricing = await resolve_model_pricing(db, model_name)
        if pricing is not None:
            # D-034：本次輸入超過階梯門檻時，預估改用階梯單價（輸出 Token 尚未知，僅估輸入）
            if key_obj.hard_limit_usd is not None or key_obj.soft_limit_usd is not None:
                projected_usd_high = compute_request_cost(pricing, projected_tokens_high, 0)
            tier_impact = describe_tier_impact(pricing, [(projected_tokens_high, 0)])

    quota_res = await check_projected_quota(
        db,
        key_obj,
        model_name,
        projected_tokens_high=projected_tokens_high,
        projected_usd_high=projected_usd_high,
    )
    if quota_res["blocked"]:
        err_provider = llm_est_svc.get_model_info(model_name, base_url=effective_base_url).get("provider", "unknown")
        raise HTTPException(
            status_code=quota_res.get("http_status", 403),
            detail={
                "error": {
                    "code": quota_res["code"],
                    "http_status": quota_res.get("http_status", 403),
                    "provider": err_provider,
                    "model": model_name,
                    "api_key_alias": key_obj.alias if key_obj else "自架 API",
                    "message": quota_res["message"],
                    "upstream_message": None,
                    "retry_after_seconds": None,
                    "suspected_windows": [],
                    "local_estimate": None,
                    "details": quota_res.get("details", {}),
                }
            },
        )

    # 4.1 D-034：長上下文階梯價必須經使用者同意才送出（未同意前不建訊息、不呼叫上游）
    if tier_impact is not None and not req_body.confirm_tiered_pricing:
        err_provider = llm_est_svc.get_model_info(model_name, base_url=effective_base_url).get("provider", "unknown")
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "error": {
                    "code": "TIERED_PRICE_CONFIRM_REQUIRED",
                    "http_status": 409,
                    "provider": err_provider,
                    "model": model_name,
                    "api_key_alias": key_obj.alias if key_obj else "自架 API",
                    "message": (
                        f"本次輸入約 {projected_tokens_high:,} Tokens，超過 {tier_impact['threshold_tokens']:,} Tokens 門檻，"
                        f"將改用長上下文階梯價：輸入 ${tier_impact['base_input_price_per_m']:.4f} → "
                        f"${tier_impact['tier_input_price_per_m']:.4f}／1M、輸出 ${tier_impact['base_output_price_per_m']:.4f} → "
                        f"${tier_impact['tier_output_price_per_m']:.4f}／1M。"
                        f"輸入費用約 ${tier_impact['tiered_usd']:.4f}（基本價 ${tier_impact['base_usd']:.4f}，"
                        f"多 ${tier_impact['extra_usd']:.4f}），輸出費用另計。請按「同意並送出」後才會執行。"
                    ),
                    "upstream_message": None,
                    "retry_after_seconds": None,
                    "suspected_windows": [],
                    "local_estimate": None,
                    "details": {**tier_impact, "input_tokens": projected_tokens_high},
                }
            },
        )

    # 5. 解密金鑰（若為無金鑰之本機自架服務，帶入預設佔位字串）
    if key_obj is not None:
        crypto = get_crypto_service()
        try:
            decrypted_key = crypto.decrypt(key_obj.encrypted_key or "")
        except Exception:
            raise HTTPException(status_code=500, detail="金鑰解密失敗，請檢查 Master Key 設定")
    else:
        decrypted_key = "local-no-key"

    # 6. 建立 user 訊息與 assistant 佔位訊息（P-04：初始 status="streaming"）
    user_msg = Message(
        conversation_id=conv_id,
        role="user",
        status="completed",
        content_blocks=stored_user_blocks,
        api_key_id=key_obj.id if key_obj else None,
        model=model_name,
        created_at=datetime.datetime.now(datetime.timezone.utc)
    )
    db.add(user_msg)

    asst_msg = Message(
        conversation_id=conv_id,
        role="assistant",
        status="streaming",
        content_blocks=[{"type": "text", "text": ""}],
        api_key_id=key_obj.id if key_obj else None,
        model=model_name,
        created_at=datetime.datetime.now(datetime.timezone.utc)
    )
    db.add(asst_msg)

    # 若對話為預設標題，以第一則前 30 字命名 (Q7 選項 A)
    if conv.title == "新對話":
        if user_text:
            conv.title = user_text[:30].strip()
        else:
            first_file = next((b for b in req_body.content_blocks if isinstance(b, FileContentBlock)), None)
            if first_file and first_file.filename:
                conv.title = first_file.filename[:30].strip()

    await db.commit()
    await db.refresh(user_msg)
    await db.refresh(asst_msg)

    asst_msg_id = asst_msg.id
    api_key_id_val = key_obj.id if key_obj else None
    api_key_alias = key_obj.alias if key_obj else "自架 API"
    api_key_billing = key_obj.billing_mode if key_obj else "free"

    async def event_generator():
        accumulated_text = ""
        is_aborted = False
        is_failed = False
        final_usage = None
        failed_error_info: Optional[Dict[str, Any]] = None
        start_time = datetime.datetime.now()

        # 首先發送 meta 事件
        yield sse_format("meta", {
            "user_message_id": user_msg.id,
            "assistant_message_id": asst_msg_id
        })

        # 若觸及付費軟上限，於 meta 之後發出 SSE warning 事件 (契約 §6.5, P1-25)
        for warning_evt in quota_res.get("warnings", []):
            yield sse_format("warning", warning_evt)

        llm_service = LLMService()
        stream = None
        disconnect_event = asyncio.Event()

        async def _watch_disconnect() -> None:
            while not disconnect_event.is_set():
                try:
                    if await request.is_disconnected():
                        disconnect_event.set()
                        return
                except Exception:
                    return
                try:
                    await asyncio.wait_for(disconnect_event.wait(), timeout=0.05)
                except asyncio.TimeoutError:
                    pass

        watch_task = asyncio.create_task(_watch_disconnect())

        try:
            stream = llm_service.stream_chat(
                model_name=model_name,
                messages=normalized_messages,
                decrypted_api_key=decrypted_key,
                base_url=effective_base_url,
                scenario=req_body.scenario or "normal"
            )
            stream_iter = stream.__aiter__()

            while True:
                if disconnect_event.is_set() or await request.is_disconnected():
                    is_aborted = True
                    break

                next_task = asyncio.create_task(stream_iter.__anext__())
                disc_task = asyncio.create_task(disconnect_event.wait())
                done, pending = await asyncio.wait(
                    {next_task, disc_task},
                    return_when=asyncio.FIRST_COMPLETED,
                )

                for p in pending:
                    p.cancel()
                if pending:
                    await asyncio.gather(*pending, return_exceptions=True)

                if disc_task in done and next_task not in done:
                    # 上游尚未吐出下一個 chunk 時客戶端已斷線 (P-03)
                    is_aborted = True
                    break

                try:
                    chunk = next_task.result()
                except StopAsyncIteration:
                    break

                choices = chunk.get("choices") or []
                if choices:
                    delta = choices[0].get("delta") or {}
                    delta_text = delta.get("content") or ""
                    if delta_text:
                        accumulated_text += delta_text
                        yield sse_format("delta", {"text": delta_text})

                if chunk.get("usage"):
                    final_usage = chunk["usage"]

            if not is_aborted:
                # 正常完成
                input_toks, output_toks, is_est = resolve_usage_tokens(
                    llm_service=llm_service,
                    model_name=model_name,
                    normalized_messages=normalized_messages,
                    accumulated_text=accumulated_text,
                    final_usage=final_usage,
                    base_url=effective_base_url,
                )

                yield sse_format("usage", {
                    "input_tokens": input_toks,
                    "output_tokens": output_toks,
                    "is_estimated": is_est
                })
                yield sse_format("done", {"status": "completed"})

        except (asyncio.CancelledError, GeneratorExit):
            # P-02：必須捕捉 CancelledError / GeneratorExit，否則半截串流會被誤記成 completed
            is_aborted = True
            raise
        except Exception as e:
            is_failed = True
            real_estimate: Optional[Dict[str, int]] = None
            real_suspected: Optional[List[str]] = None
            if api_key_id_val is not None:
                try:
                    from app.services.rate_limiter import RateLimiterService
                    from app.services.limit_reference import LimitReferenceService
                    async with AsyncSessionLocal() as err_session:
                        err_provider = llm_service.get_model_info(model_name, base_url=effective_base_url).get("provider", "unknown")
                        ref_svc = LimitReferenceService()
                        default_tier = "free" if api_key_billing == "free" else "tier1"
                        ref_info = ref_svc.get_model_limit(err_provider, model_name, tier=default_tier)
                        limits_res = await RateLimiterService(err_session).calculate_limits(
                            api_key_id=api_key_id_val,
                            model=model_name,
                            ref_model_info=ref_info,
                        )
                        real_estimate = {
                            "rpm": limits_res["rpm"]["used"],
                            "tpm": limits_res["tpm"]["used"],
                            "rpd": limits_res["rpd"]["used"],
                        }
                        # 僅當本機計數已達使用者設定或 verified 參考值上限時才填入 suspected_windows (P1-27)
                        real_suspected = [
                            dim
                            for dim in ("rpm", "tpm", "rpd")
                            if limits_res[dim]["source"] in ("user", "reference_verified")
                            and limits_res[dim]["limit"] is not None
                            and limits_res[dim]["used"] >= limits_res[dim]["limit"]
                        ]
                except Exception:
                    real_estimate = None
                    real_suspected = None

            error_info = classify_chat_error(
                e=e,
                model_name=model_name,
                api_key_alias=api_key_alias,
                decrypted_key=decrypted_key,
                base_url=effective_base_url,
                local_estimate=real_estimate,
                suspected_windows=real_suspected,
            )
            failed_error_info = error_info
            yield sse_format("error", {"error": error_info})
            yield sse_format("done", {"status": "failed"})

        finally:
            # 依硬性規範 #5：立即停止斷線監看、明確 aclose() 上游串流 (P-01)，並以 asyncio.shield 安全寫入最終狀態與用量
            disconnect_event.set()
            watch_task.cancel()
            try:
                await asyncio.shield(asyncio.gather(watch_task, return_exceptions=True))
            except Exception:
                pass

            if stream is not None:
                try:
                    await asyncio.shield(stream.aclose())
                except Exception:
                    pass

            async def _finalize_chat() -> None:
                try:
                    async with AsyncSessionLocal() as post_session:
                        msg_to_update = await post_session.get(Message, asst_msg_id)
                        status_str = "aborted" if is_aborted else ("failed" if is_failed else "completed")

                        in_tok, out_tok, tok_is_est = resolve_usage_tokens(
                            llm_service=llm_service,
                            model_name=model_name,
                            normalized_messages=normalized_messages,
                            accumulated_text=accumulated_text,
                            final_usage=final_usage,
                            base_url=effective_base_url,
                        )
                        effective_is_estimated = bool(is_aborted or is_failed or tok_is_est)

                        if msg_to_update:
                            msg_to_update.status = status_str
                            msg_to_update.content_blocks = [{"type": "text", "text": accumulated_text}]
                            msg_to_update.usage = {
                                "input_tokens": in_tok,
                                "output_tokens": out_tok,
                                "is_estimated": effective_is_estimated,
                            }
                            await post_session.commit()

                        # 寫入 usage_logs (依 06-spec-amendments.md §C)
                        usage_service = UsageService(post_session)
                        key_in_db = await post_session.get(APIKey, api_key_id_val) if api_key_id_val is not None else None
                        latency = int((datetime.datetime.now() - start_time).total_seconds() * 1000)

                        usage_status = "aborted" if is_aborted else ("failed" if is_failed else "success")

                        http_status_val = 200
                        error_code_val = None
                        error_msg_val = None
                        retry_after_val = None

                        if is_failed and failed_error_info:
                            http_status_val = failed_error_info.get("http_status") or 500
                            error_code_val = failed_error_info.get("code")
                            error_msg_val = failed_error_info.get("upstream_message")
                            retry_after_val = failed_error_info.get("retry_after_seconds")
                        elif is_aborted:
                            http_status_val = 499

                        await usage_service.record_usage(
                            api_key=key_in_db,
                            model=model_name,
                            input_tokens=in_tok,
                            output_tokens=out_tok,
                            is_estimated=effective_is_estimated,
                            status=usage_status,
                            http_status=http_status_val,
                            error_code=error_code_val,
                            error_message=error_msg_val,
                            retry_after_seconds=retry_after_val,
                            latency_ms=latency
                        )
                except Exception as finally_err:
                    logger.exception("Error during chat stream cleanup in finally block: %s", finally_err)

            await asyncio.shield(_finalize_chat())

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no"
        }
    )
