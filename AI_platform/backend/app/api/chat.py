import json
import asyncio
import datetime
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel
from app.core.database import get_db, AsyncSessionLocal
from app.core.crypto import get_crypto_service
from app.models.conversations import Conversation
from app.models.messages import Message
from app.services.keys_repository import KeysRepository
from app.services.llm import LLMService
from app.services.usage import UsageService
from app.services.fake_provider import FakeProviderError

router = APIRouter(prefix="/api/conversations", tags=["Chat"])


class ContentBlock(BaseModel):
    type: str = "text"
    text: str


class ChatRequest(BaseModel):
    content_blocks: List[ContentBlock]
    api_key_id: int
    model: str
    mode_id: Optional[int] = None
    scenario: Optional[str] = "normal"  # 測試用：normal | 429 | mid_error


def sse_format(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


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

    # 2. 驗證金鑰 (repository 層強制過濾已刪除 Key)
    repo = KeysRepository(db)
    key_obj = await repo.get_by_id(req_body.api_key_id, include_deleted=False)
    if not key_obj:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error": {"code": "KEY_UNUSABLE", "message": "此金鑰不存在或已被刪除，無法發送訊息"}}
        )

    # 3. 解密金鑰
    crypto = get_crypto_service()
    try:
        decrypted_key = crypto.decrypt(key_obj.encrypted_key or "")
    except Exception:
        raise HTTPException(status_code=500, detail="金鑰解密失敗，請檢查 Master Key 設定")

    # 4. 建立 user 訊息
    user_text = "".join(b.text for b in req_body.content_blocks)
    user_msg = Message(
        conversation_id=conv_id,
        role="user",
        status="completed",
        content_blocks=[{"type": "text", "text": user_text}],
        api_key_id=key_obj.id,
        model=req_body.model,
        created_at=datetime.datetime.now(datetime.timezone.utc)
    )
    db.add(user_msg)

    # 5. 建立 assistant 占位訊息 (供串流中途有 ID 可更新狀態)
    asst_msg = Message(
        conversation_id=conv_id,
        role="assistant",
        status="completed",
        content_blocks=[{"type": "text", "text": ""}],
        api_key_id=key_obj.id,
        model=req_body.model,
        created_at=datetime.datetime.now(datetime.timezone.utc)
    )
    db.add(asst_msg)

    # 若對話為預設標題，以第一則前 30 字命名 (Q7 選項 A)
    if conv.title == "新對話" and user_text:
        conv.title = user_text[:30].strip()

    await db.commit()
    await db.refresh(user_msg)
    await db.refresh(asst_msg)

    asst_msg_id = asst_msg.id
    api_key_id_val = key_obj.id
    api_key_alias = key_obj.alias
    api_key_billing = key_obj.billing_mode
    model_name = req_body.model

    # 6. 構造傳送給模型的上下文並依序執行：滑動視窗 -> MessageNormalizer
    from app.services.context_window import ContextWindowService
    from app.normalizer.message_normalizer import MessageNormalizer

    raw_history = [{"role": "user", "content": user_text}]
    window_service = ContextWindowService()
    windowed = window_service.apply_sliding_window(raw_history, model_name=model_name)
    normalized_messages = MessageNormalizer.normalize(windowed)

    async def event_generator():
        accumulated_text = ""
        is_aborted = False
        is_failed = False
        final_usage = None
        start_time = datetime.datetime.now()

        # 首先發送 meta 事件
        yield sse_format("meta", {
            "user_message_id": user_msg.id,
            "assistant_message_id": asst_msg_id
        })

        llm_service = LLMService()

        try:
            stream = llm_service.stream_chat(
                model_name=model_name,
                messages=normalized_messages,
                decrypted_api_key=decrypted_key,
                scenario=req_body.scenario or "normal"
            )

            async for chunk in stream:
                # 依硬性規範 #5：偵測客戶端是否中斷連線
                if await request.is_disconnected():
                    is_aborted = True
                    break

                delta_text = chunk["choices"][0]["delta"].get("content", "")
                if delta_text:
                    accumulated_text += delta_text
                    yield sse_format("delta", {"text": delta_text})

                if "usage" in chunk:
                    final_usage = chunk["usage"]

            if not is_aborted:
                # 正常完成
                input_toks = final_usage.get("prompt_tokens", len(user_text) // 4) if final_usage else len(user_text) // 4
                output_toks = final_usage.get("completion_tokens", len(accumulated_text) // 4) if final_usage else len(accumulated_text) // 4
                is_est = final_usage is None

                yield sse_format("usage", {
                    "input_tokens": input_toks,
                    "output_tokens": output_toks,
                    "is_estimated": is_est
                })
                yield sse_format("done", {"status": "completed"})

        except FakeProviderError as e:
            is_failed = True
            error_payload = {
                "error": {
                    "code": e.error_code,
                    "http_status": e.status_code,
                    "provider": "gemini" if "gemini" in model_name else "anthropic",
                    "model": model_name,
                    "api_key_alias": api_key_alias,
                    "message": "請求過於頻繁或額度已用罄" if e.status_code == 429 else str(e),
                    "upstream_message": str(e),
                    "retry_after_seconds": e.retry_after,
                    "suspected_windows": ["rpd"] if e.status_code == 429 else None,
                    "local_estimate": {"rpm": 1, "tpm": 100, "rpd": 1},
                    "details": {}
                }
            }
            yield sse_format("error", error_payload)
            yield sse_format("done", {"status": "failed"})

        except Exception as e:
            is_failed = True
            error_payload = {
                "error": {
                    "code": "SERVER_ERROR",
                    "http_status": 500,
                    "provider": "gemini" if "gemini" in model_name else "anthropic",
                    "model": model_name,
                    "api_key_alias": api_key_alias,
                    "message": "伺服器處理串流時發生內部錯誤",
                    "upstream_message": str(e),
                    "retry_after_seconds": None,
                    "suspected_windows": None,
                    "local_estimate": None,
                    "details": {}
                }
            }
            yield sse_format("error", error_payload)
            yield sse_format("done", {"status": "failed"})

        finally:
            # 依硬性規範 #5：finally 收尾更新 assistant 訊息與 usage_logs
            # 建立獨立 session 避免因外部斷線取消交易
            async with AsyncSessionLocal() as post_session:
                msg_to_update = await post_session.get(Message, asst_msg_id)
                status_str = "aborted" if is_aborted else ("failed" if is_failed else "completed")
                
                if msg_to_update:
                    msg_to_update.status = status_str
                    msg_to_update.content_blocks = [{"type": "text", "text": accumulated_text}]
                    if final_usage:
                        msg_to_update.usage = {
                            "input_tokens": final_usage.get("prompt_tokens", 0),
                            "output_tokens": final_usage.get("completion_tokens", 0),
                            "is_estimated": False
                        }
                    else:
                        msg_to_update.usage = {
                            "input_tokens": max(len(user_text) // 4, 1),
                            "output_tokens": max(len(accumulated_text) // 4, 1),
                            "is_estimated": True
                        }
                    await post_session.commit()

                # 寫入 usage_logs
                usage_service = UsageService(post_session)
                key_in_db = await post_session.get(APIKey, api_key_id_val)
                latency = int((datetime.datetime.now() - start_time).total_seconds() * 1000)
                
                in_tok = max(len(user_text) // 4, 1)
                out_tok = max(len(accumulated_text) // 4, 1)
                
                await usage_service.record_usage(
                    api_key=key_in_db,
                    model=model_name,
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    is_estimated=True if (is_aborted or is_failed or not final_usage) else False,
                    status=status_str,
                    http_status=429 if is_failed else (200 if not is_aborted else 499),
                    error_code="RATE_LIMITED" if is_failed else None,
                    latency_ms=latency
                )

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no"
        }
    )
