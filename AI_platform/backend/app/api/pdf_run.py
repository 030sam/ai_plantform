"""
PDF 快速功能與 Map-Reduce 執行 SSE 端點 (P2-09)

依 09-phase2-api-contract.md §3 與 13-phase2-quick-actions.md §7：
- 端點：POST /api/conversations/{conv_id}/pdf-run
- 送出前驗證（皆在進入 SSE 前回傳 JSON 錯誤，不建立訊息、不呼叫模型）：
  1. 對話室存在性（404 NOT_FOUND）
  2. action_id 存在性（404 NOT_FOUND）與 params 驗證（422 ACTION_PARAM_INVALID）
  3. 附件存在性與歸屬對話（404 NOT_FOUND）
  4. 抽取 sidecar 與掃描檔檢查（422 PDF_SCANNED_SUSPECTED）
  5. 金鑰可用性（409 KEY_UNUSABLE）
  6. direct 型態文件長度上限（422 ACTION_DOC_TOO_LONG）
  7. estimate_digest 伺服端重算比對（409 ESTIMATE_NOT_CONFIRMED / ESTIMATE_STALE）
  8. 付費 Key 額度與未知單價檢查（403 QUOTA_HARD_LIMIT / PRICE_UNKNOWN）
- 事件：meta, warning, progress, delta, usage, error, done
- 斷線取消：request.is_disconnected() 或 CancelledError 立即停止後續呼叫，
  並於 finally 寫入 status=aborted 與 is_estimated=True 用量（規範 #5；D-054 改在獨立 task 收尾）
- D-055：同一對話同時只能有一個回答在進行（記憶體登記，services/active_turns.py）；
  串流中途發生未預期錯誤時也一定送出 error 與 done（前端才知道失敗了）。
"""

import asyncio
import datetime
import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.quota import check_projected_quota
from app.api.chat import sse_format
from app.core.crypto import get_crypto_service
from app.core.database import AsyncSessionLocal, get_db
from app.models.api_keys import APIKey
from app.models.attachments import Attachment
from app.models.conversations import Conversation
from app.models.messages import Message
from app.services.keys_repository import BaseUrlOverrideError, KeysRepository, resolve_effective_base_url
from app.services.llm import LLMService
from app.services.map_reduce import MapReduceEngine
from app.services.pdf import PDFError, extract_pdf
from app.services.pdf_actions import (
    ActionNotFoundError,
    ActionParamInvalidError,
    get_action_definition,
    validate_action_params,
)
from app.services.embedding import EmbeddingUnavailableError
from app.services.pdf_chunker import ActionDocTooLongError, build_pdf_estimate
from app.services.pdf_index import RetrievalNoMatchError
from app.services.pdf_prompts import format_user_action_label
from app.services.storage import StorageService
from app.services.stream_finalizer import run_finalizer, run_finalizer_in_finally
from app.services import active_turns

logger = logging.getLogger("app.api.pdf_run")

router = APIRouter(prefix="/api/conversations", tags=["PDF Run"])


class PdfRunRequest(BaseModel):
    attachment_id: int
    api_key_id: Optional[int] = None
    model: str = Field(..., min_length=1, max_length=128)
    base_url: Optional[str] = Field(None, max_length=2048)  # D-067：限制長度，避免超長字串撞到資料庫欄位上限變成 500
    action_id: str = "summary"
    params: Optional[Dict[str, Any]] = None
    chunk_target_tokens: Optional[int] = Field(None, ge=50, le=32000)
    chunk_overlap_tokens: Optional[int] = Field(None, ge=0, le=8000)
    estimate_digest: Optional[str] = None
    scenario: Optional[str] = "normal"
    # D-034：使用者已在預估卡按下同意，接受長上下文階梯價
    confirm_tiered_pricing: bool = False


def _raise_pdf_run_error(
    http_status: int,
    code: str,
    message: str,
    details: Optional[Dict[str, Any]] = None,
    **extra_fields: Any,
) -> None:
    payload: Dict[str, Any] = {
        "code": code,
        "http_status": http_status,
        "message": message,
        "details": details or {},
    }
    payload.update(extra_fields)
    raise HTTPException(status_code=http_status, detail={"error": payload})


@router.post("/{conv_id}/pdf-run")
async def pdf_run_stream(
    conv_id: int,
    req_body: PdfRunRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    # 1. 驗證對話室存在
    conv = await db.get(Conversation, conv_id)
    if not conv:
        _raise_pdf_run_error(404, "NOT_FOUND", "找不到指定的對話室")

    # 2. 驗證 action_id 存在與參數合法性（路由中不拼寫任何提示詞）
    try:
        get_action_definition(req_body.action_id)
        validate_action_params(req_body.action_id, req_body.params)
    except ActionNotFoundError as exc:
        _raise_pdf_run_error(404, "NOT_FOUND", str(exc))
    except ActionParamInvalidError as exc:
        _raise_pdf_run_error(422, "ACTION_PARAM_INVALID", exc.message, details=exc.details)

    # 3. 驗證附件存在且屬於此對話
    att = await db.get(Attachment, req_body.attachment_id)
    if not att or att.conversation_id != conv_id or att.attachment_type == "image":
        # D-046：圖片附件不能走 PDF 流程
        _raise_pdf_run_error(404, "NOT_FOUND", "找不到指定的 PDF 附件")

    # 4. 讀取 sidecar 並檢查是否為掃描疑似檔（嚴禁呼叫模型）
    storage = StorageService()
    try:
        sidecar = await storage.read_json_sidecar(att.storage_relpath)
        if sidecar is None:
            abs_pdf = storage.resolve_safe_path(att.storage_relpath)
            sidecar = await extract_pdf(abs_pdf, sha256=att.sha256)
            await storage.write_json_sidecar(att.storage_relpath, sidecar)
    except PDFError as exc:
        _raise_pdf_run_error(422, exc.code, exc.message)
    except Exception:
        _raise_pdf_run_error(422, "PDF_UNREADABLE", "無法讀取 PDF 附件解析內容")

    stats = sidecar.get("stats") or {}
    if stats.get("is_scanned_suspected"):
        _raise_pdf_run_error(
            422,
            "PDF_SCANNED_SUSPECTED",
            stats.get("scan_note") or "偵測為疑似掃描型 PDF，請先執行 OCR 文字辨識",
            details={"analysis": stats},
        )

    # 5. 驗證金鑰或自架端點可用性
    key_obj: Optional[APIKey] = None
    if req_body.api_key_id is not None:
        key_obj = await KeysRepository(db).get_by_id(req_body.api_key_id, include_deleted=False)
        if not key_obj:
            _raise_pdf_run_error(
                status.HTTP_409_CONFLICT,
                "KEY_UNUSABLE",
                "此金鑰不存在或已被刪除，無法執行 PDF 任務",
            )

    try:
        effective_base_url = resolve_effective_base_url(key_obj, req_body.base_url)
    except BaseUrlOverrideError as exc:
        _raise_pdf_run_error(status.HTTP_409_CONFLICT, "KEY_UNUSABLE", str(exc))

    if key_obj is None and not effective_base_url:
        _raise_pdf_run_error(
            status.HTTP_409_CONFLICT,
            "KEY_UNUSABLE",
            "請先選擇可用 API Key，或設定自架 API 位置",
        )

    # 6. 檢查 direct 長度限制並於伺服端重算預估與 estimate_digest（不呼叫模型）
    try:
        est_bundle = await build_pdf_estimate(
            db=db,
            attachment=att,
            sidecar_data=sidecar,
            key_obj=key_obj,
            model=req_body.model,
            action_id=req_body.action_id,
            raw_params=req_body.params,
            chunk_target_tokens=req_body.chunk_target_tokens,
            chunk_overlap_tokens=req_body.chunk_overlap_tokens,
            base_url=effective_base_url,
        )
    except ActionDocTooLongError as exc:
        _raise_pdf_run_error(
            422,
            "ACTION_DOC_TOO_LONG",
            str(exc),
            details={"doc_tokens": exc.doc_tokens, "limit_tokens": exc.limit_tokens},
        )
    except EmbeddingUnavailableError as exc:
        # P3-01：本地 Embedding 未就緒，不呼叫模型（#26）
        _raise_pdf_run_error(
            422, exc.code, f"{exc.message}。{exc.hint}", details={"reason": exc.reason, "hint": exc.hint}
        )
    except RetrievalNoMatchError as exc:
        # P3-02 / AC-A2：找不到相關段落，不呼叫模型、不扣額度
        _raise_pdf_run_error(
            422,
            exc.code,
            exc.message,
            details={
                "best_score": round(exc.best_score, 4) if exc.best_score is not None else None,
                "min_score": exc.min_score,
            },
        )

    estimate_data = est_bundle["estimate"]
    chunks = est_bundle["chunks"]
    normalized_params = est_bundle["normalized_params"]
    context_window = int(est_bundle["context_window"])
    strategy = str(estimate_data["strategy"])
    chunk_count = int(estimate_data["chunk_count"])
    expected_digest = str(estimate_data["estimate_digest"])
    # P3-02：只記錄檢索段落的頁碼與分數（不含原文，#22）
    retrieval_meta: Optional[Dict[str, Any]] = None
    if estimate_data.get("retrieval"):
        r = estimate_data["retrieval"]
        retrieval_meta = {
            "passage_count": r.get("passage_count"),
            "passages": [
                {"page_start": p.get("page_start"), "page_end": p.get("page_end"), "score": p.get("score")}
                for p in (r.get("passages") or [])
            ],
            "embedding_model": r.get("embedding_model"),
        }

    # 7. 驗證 estimate_digest（硬性規範 #23）
    provided_digest = (req_body.estimate_digest or "").strip()
    if not provided_digest:
        _raise_pdf_run_error(
            status.HTTP_409_CONFLICT,
            "ESTIMATE_NOT_CONFIRMED",
            "尚未確認 Token 與費用預估（缺少 estimate_digest），請先執行預估並確認",
        )
    if provided_digest != expected_digest:
        _raise_pdf_run_error(
            status.HTTP_409_CONFLICT,
            "ESTIMATE_STALE",
            "預估結果已過期或與目前設定不符，請重新預估後再確認送出",
        )

    # 7.1 D-034：預估套用階梯價時，必須帶 confirm_tiered_pricing=true（使用者在預估卡按下同意）
    tiered_info = (estimate_data.get("cost") or {}).get("tiered")
    if tiered_info and not req_body.confirm_tiered_pricing:
        _raise_pdf_run_error(
            status.HTTP_409_CONFLICT,
            "TIERED_PRICE_CONFIRM_REQUIRED",
            "本次預估會套用長上下文階梯價，請在預估卡確認金額並按下同意後再執行",
            details=dict(tiered_info),
        )

    # 8. 送出前付費 Key 額度／未知單價檢查（已用量 + 本次預估高值）
    proj_tokens_high = int(estimate_data["tokens"]["input_high"]) + int(estimate_data["tokens"]["output_high"])
    proj_usd_high = estimate_data["cost"].get("usd_high")
    quota_res = await check_projected_quota(
        db=db,
        key_obj=key_obj,
        model=req_body.model,
        projected_tokens_high=proj_tokens_high,
        projected_usd_high=proj_usd_high,
    )
    if quota_res["blocked"]:
        err_provider = LLMService().get_model_info(req_body.model, base_url=effective_base_url).get("provider", "unknown")
        _raise_pdf_run_error(
            quota_res.get("http_status", 403),
            quota_res["code"],
            quota_res["message"],
            details=quota_res.get("details", {}),
            provider=err_provider,
            model=req_body.model,
            api_key_alias=key_obj.alias if key_obj else "自架 API",
            upstream_message=None,
            retry_after_seconds=None,
            suspected_windows=[],
            local_estimate=None,
        )

    # 9. 解密金鑰
    if key_obj is not None:
        crypto = get_crypto_service()
        try:
            decrypted_key = crypto.decrypt(key_obj.encrypted_key or "")
        except Exception:
            raise HTTPException(status_code=500, detail="金鑰解密失敗，請檢查 Master Key 設定")
    else:
        decrypted_key = "local-no-key"

    # 9.1 D-055：同一對話已有進行中的回答時不建訊息（停止後收尾寫完就會解除）
    if not active_turns.claim(conv_id):
        _raise_pdf_run_error(
            409,
            "CONVERSATION_BUSY",
            "這個對話還在產生回覆，請等它完成或按「停止生成」後再試",
            model=req_body.model,
        )
    try:
        return await _persist_and_stream(
            conv_id=conv_id,
            conv=conv,
            req_body=req_body,
            request=request,
            db=db,
            key_obj=key_obj,
            decrypted_key=decrypted_key,
            effective_base_url=effective_base_url,
            att=att,
            normalized_params=normalized_params,
            strategy=strategy,
            chunk_count=chunk_count,
            chunks=chunks,
            context_window=context_window,
            retrieval_meta=retrieval_meta,
            quota_res=quota_res,
        )
    except BaseException:
        active_turns.release(conv_id)
        raise


async def _persist_and_stream(
    *,
    conv_id: int,
    conv: Conversation,
    req_body: PdfRunRequest,
    request: Request,
    db: AsyncSession,
    key_obj: Optional[APIKey],
    decrypted_key: str,
    effective_base_url: Optional[str],
    att: Attachment,
    normalized_params: Dict[str, Any],
    strategy: str,
    chunk_count: int,
    chunks: List[Dict[str, Any]],
    context_window: Any,
    retrieval_meta: Optional[Dict[str, Any]],
    quota_res: Dict[str, Any],
) -> StreamingResponse:
    # 10. 建立 user 訊息（僅含功能標籤 + file 區塊，絕不存全文）與 assistant 占位訊息，並關聯 attachments.message_id
    action_label = format_user_action_label(req_body.action_id, normalized_params)
    now_utc = datetime.datetime.now(datetime.timezone.utc)

    user_msg = Message(
        conversation_id=conv_id,
        role="user",
        status="completed",
        content_blocks=[
            {"type": "text", "text": action_label},
            {
                "type": "file",
                "attachment_id": att.id,
                "mime_type": att.mime_type or "application/pdf",
                "filename": att.original_filename,
            },
        ],
        api_key_id=key_obj.id if key_obj else None,
        model=req_body.model,
        created_at=now_utc,
    )
    db.add(user_msg)

    asst_msg = Message(
        conversation_id=conv_id,
        role="assistant",
        status="streaming",
        content_blocks=[{"type": "text", "text": ""}],
        api_key_id=key_obj.id if key_obj else None,
        model=req_body.model,
        metadata_={
            "action_id": req_body.action_id,
            "params": normalized_params,
            "strategy": strategy,
            "chunk_count": chunk_count,
            "attachment_id": att.id,
            **({"retrieval": retrieval_meta} if retrieval_meta else {}),
        },
        created_at=now_utc,
    )
    db.add(asst_msg)

    if conv.title == "新對話":
        conv.title = f"{action_label}：{att.original_filename}"[:30].strip()
    conv.updated_at = now_utc

    await db.commit()
    await db.refresh(user_msg)
    await db.refresh(asst_msg)
    att.message_id = user_msg.id
    await db.commit()

    user_msg_id = user_msg.id
    asst_msg_id = asst_msg.id
    source_filename = att.original_filename
    attachment_id_val = att.id
    api_key_id_val = key_obj.id if key_obj else None
    api_key_alias = key_obj.alias if key_obj else "自架 API"
    api_key_billing = key_obj.billing_mode if key_obj else "free"
    model_name = req_body.model
    action_id_val = req_body.action_id
    scenario_val = req_body.scenario or "normal"
    soft_warnings = list(quota_res.get("warnings", []))

    async def event_generator():
        # D-055：串流開始，登記這則回覆；收尾寫完才移除
        active_turns.mark_streaming(conv_id, asst_msg_id)
        accumulated_output = ""
        run_started_at = datetime.datetime.now()  # D-051：生成耗時
        completed_map_results: List[Dict[str, Any]] = []
        last_progress: Optional[Dict[str, Any]] = None
        failed_error_info: Optional[Dict[str, Any]] = None
        agg_usage: Dict[str, Any] = {
            "input_tokens": 0,
            "output_tokens": 0,
            "is_estimated": True,
            "calls": 0,
        }
        started_calls = 0
        is_aborted = False
        is_failed = False

        engine = MapReduceEngine()
        engine_gen = engine.execute(
            action_id=action_id_val,
            strategy=strategy,
            chunks=chunks,
            source_filename=source_filename,
            model_name=model_name,
            decrypted_key=decrypted_key,
            api_key_id=api_key_id_val,
            api_key_alias=api_key_alias,
            api_key_billing=api_key_billing,
            context_window=context_window,
            params=normalized_params,
            base_url=effective_base_url,
            scenario=scenario_val,
            is_disconnected=request.is_disconnected,
        )

        async def _stop_and_persist(status_str: str) -> None:
            """停止 Map-Reduce、補齊用量並寫入最終狀態（D-054：在獨立 task 執行，見 services/stream_finalizer.py）。"""
            try:
                await _stop_and_persist_inner(status_str)
            finally:
                # D-055：最終狀態寫完才解除忙碌
                active_turns.mark_finished(asst_msg_id)

        async def _stop_and_persist_inner(status_str: str) -> None:
            nonlocal completed_map_results
            try:
                await engine_gen.aclose()
            except Exception:
                pass

            # 若因 CancelledError / GeneratorExit 直接中斷而未收到 summary_result，補齊已完成中間結果與估算用量
            if not completed_map_results:
                engine_map_results = getattr(engine, "last_map_results", None)
                if isinstance(engine_map_results, list):
                    completed_map_results = list(engine_map_results)

            effective_usage = dict(agg_usage)
            if effective_usage.get("calls", 0) == 0:
                engine_usage = getattr(engine, "last_usage", None)
                if isinstance(engine_usage, dict) and engine_usage.get("calls", 0) > 0:
                    effective_usage = dict(engine_usage)
                elif started_calls > 0:
                    llm_est = LLMService()
                    est_in = sum(
                        max(int(c.get("tokens") or 0), 1)
                        for c in chunks[: min(started_calls, len(chunks))]
                    )
                    est_out = (
                        llm_est.estimate_text_tokens(model_name, accumulated_output, base_url=effective_base_url)
                        if accumulated_output
                        else 0
                    )
                    effective_usage = {
                        "input_tokens": max(est_in, 1),
                        "output_tokens": est_out,
                        "is_estimated": True,
                        "calls": started_calls,
                    }

            async def _persist_final_message() -> None:
                try:
                    async with AsyncSessionLocal() as post_session:
                        msg_to_update = await post_session.get(Message, asst_msg_id)
                        if not msg_to_update:
                            return

                        final_usage = {
                            "input_tokens": int(effective_usage.get("input_tokens", 0)),
                            "output_tokens": int(effective_usage.get("output_tokens", 0)),
                            "is_estimated": bool(status_str != "completed" or effective_usage.get("is_estimated", True)),
                            "calls": int(effective_usage.get("calls", 0)),
                            "duration_ms": int((datetime.datetime.now() - run_started_at).total_seconds() * 1000),
                        }
                        meta_payload: Dict[str, Any] = {
                            "action_id": action_id_val,
                            "params": normalized_params,
                            "strategy": strategy,
                            "chunk_count": chunk_count,
                            "attachment_id": attachment_id_val,
                        }
                        if retrieval_meta:
                            meta_payload["retrieval"] = retrieval_meta
                        if completed_map_results:
                            meta_payload["pdf_map_results"] = completed_map_results
                        if last_progress:
                            meta_payload["pdf_progress"] = last_progress
                        if status_str == "failed" and failed_error_info:
                            meta_payload["error"] = failed_error_info

                        msg_to_update.status = status_str
                        msg_to_update.content_blocks = [{"type": "text", "text": accumulated_output}]
                        msg_to_update.usage = final_usage
                        msg_to_update.metadata_ = meta_payload
                        await post_session.commit()
                except Exception as finally_err:
                    logger.exception("Error persisting pdf-run final message state: %s", finally_err)

            await _persist_final_message()

        finished = False

        async def _finish_once() -> None:
            """D-054：收尾只做一次；正常完成與失敗時在送出 done 之前就寫好最終狀態。"""
            nonlocal finished
            if finished:
                return
            finished = True
            status_str = "aborted" if is_aborted else ("failed" if is_failed else "completed")
            await run_finalizer(_stop_and_persist(status_str))

        def _unexpected_error_info(message: str) -> Dict[str, Any]:
            return {
                "code": "SERVER_ERROR",
                "http_status": 500,
                "provider": None,
                "model": model_name,
                "api_key_alias": api_key_alias,
                "message": message,
                "upstream_message": None,
                "retry_after_seconds": None,
                "suspected_windows": [],
                "local_estimate": None,
                "details": {},
            }

        try:
            # D-055：meta／warning 也放在 try 裡，在這裡就斷線時收尾一樣會寫入 aborted
            yield sse_format("meta", {
                "user_message_id": user_msg_id,
                "assistant_message_id": asst_msg_id,
                "action_id": action_id_val,
                "strategy": strategy,
                "chunk_count": chunk_count,
            })

            for warning_evt in soft_warnings:
                yield sse_format("warning", warning_evt)

            async for evt in engine_gen:
                evt_name = evt["event"]
                evt_data = evt["data"]

                if evt_name == "progress":
                    last_progress = evt_data
                    if evt_data.get("status") == "start":
                        started_calls += 1
                    yield sse_format("progress", evt_data)

                elif evt_name == "delta":
                    accumulated_output += evt_data.get("text", "")
                    yield sse_format("delta", evt_data)

                elif evt_name == "error":
                    is_failed = True
                    failed_error_info = evt_data.get("error")
                    yield sse_format("error", evt_data)

                elif evt_name == "summary_result":
                    res_status = evt_data.get("status", "completed")
                    completed_map_results = evt_data.get("map_results") or []
                    agg_usage = evt_data.get("usage") or agg_usage
                    if evt_data.get("output_text"):
                        accumulated_output = evt_data["output_text"]

                    if res_status == "aborted":
                        is_aborted = True
                        break
                    elif res_status == "failed":
                        is_failed = True
                        await _finish_once()
                        yield sse_format("done", {"status": "failed"})
                        break
                    else:
                        # D-054：先寫好 completed 再送 done（前端收到 done 會立刻重新載入訊息）
                        await _finish_once()
                        yield sse_format("usage", agg_usage)
                        yield sse_format("done", {"status": "completed"})
                        break

            if not finished and not is_aborted:
                # D-055：執行流程沒有給出最後結果就結束了：當成失敗並告訴前端（不然畫面會以為成功）
                is_failed = True
                already_reported = failed_error_info is not None
                if failed_error_info is None:
                    failed_error_info = _unexpected_error_info("PDF 功能沒有正常結束，回覆可能不完整，請重新執行")
                await _finish_once()
                if not already_reported:
                    yield sse_format("error", {"error": failed_error_info})
                yield sse_format("done", {"status": "failed"})

        except (asyncio.CancelledError, GeneratorExit):
            is_aborted = True
            raise
        except Exception as exc:
            logger.exception("Unexpected error during pdf-run SSE stream: %s", exc)
            is_failed = True
            # D-055：原本這裡不送 error／done，前端會把半截的結果當成功；現在先寫好 failed 再告訴前端
            if failed_error_info is None:
                failed_error_info = _unexpected_error_info("PDF 功能執行時發生未預期的錯誤，回覆可能不完整")
            if not finished:
                await _finish_once()
                yield sse_format("error", {"error": failed_error_info})
                yield sse_format("done", {"status": "failed"})
        finally:
            # D-054：被取消（停止生成、重新整理頁面）時，收尾在獨立 task 跑完，不會被持續的取消打斷
            if not finished:
                await run_finalizer_in_finally(_finish_once())

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
