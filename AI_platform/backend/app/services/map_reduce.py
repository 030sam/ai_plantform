"""
PDF Map-Reduce / Map-only / Direct 執行引擎 (P2-08, P2-17)

硬性規範與設計原則：
- 循序執行每個 Map 塊（避免瞬間耗盡免費層 RPM/RPD）
- 每次上游呼叫前檢查：客戶端斷線、check_projected_quota（已用量 + 本次預估）、RateLimiterService
- 統一透過 LLMService.stream_chat（live 模式為 litellm.acompletion + api_key= + num_retries=0；mock 模式為 FakeProvider）
- 每個 LLM 呼叫各寫入一筆 usage_logs（含成功、失敗、aborted）
- 任一呼叫失敗立即停止，不自動重試（規範 #16 / D-009），並回傳 phase/index 與已完成之 chunk 摘要供寫入 metadata
- 斷線時呼叫 stream.aclose() / Task.cancel() 停止當前上游呼叫，不再發出後續任何呼叫，並以 is_estimated=True 寫入 aborted 用量（規範 #5）
"""

import asyncio
import datetime
import logging
from typing import Any, Awaitable, Callable, Dict, List, Optional

from app.api.attachments import check_projected_quota
from app.api.chat import classify_chat_error, resolve_usage_tokens
from app.core.database import AsyncSessionLocal
from app.models.api_keys import APIKey
from app.services.limit_reference import LimitReferenceService
from app.services.llm import LLMService
from app.services.pdf_chunker import (
    MAP_SUMMARY_MAX_TOKENS,
    PROMPT_OVERHEAD_TOKENS,
    REDUCE_OUTPUT_MAX_TOKENS,
    count_text_tokens,
)
from app.services.pdf_prompts import (
    build_direct_messages,
    build_map_messages,
    build_reduce_messages,
    build_retrieval_qa_messages,
)
from app.services.rate_limiter import RateLimiterService
from app.services.usage import UsageService

logger = logging.getLogger("app.services.map_reduce")


def _format_pages(page_start: int, page_end: int) -> str:
    return f"{page_start}" if page_start == page_end else f"{page_start}-{page_end}"


async def _collect_local_rate_limit_context(
    api_key_id: Optional[int],
    model_name: str,
    api_key_billing: str,
    provider: str,
) -> tuple[Optional[Dict[str, int]], Optional[List[str]]]:
    """查詢本機 RateLimiter 統計供錯誤分類回報 (P1-27)。"""
    if api_key_id is None:
        return None, None
    try:
        async with AsyncSessionLocal() as err_session:
            ref_svc = LimitReferenceService()
            default_tier = "free" if api_key_billing == "free" else "tier1"
            ref_info = ref_svc.get_model_limit(provider, model_name, tier=default_tier)
            limits_res = await RateLimiterService(err_session).calculate_limits(
                api_key_id=api_key_id,
                model=model_name,
                ref_model_info=ref_info,
            )
            local_est = {
                "rpm": limits_res["rpm"]["used"],
                "tpm": limits_res["tpm"]["used"],
                "rpd": limits_res["rpd"]["used"],
            }
            suspected = [
                dim
                for dim in ("rpm", "tpm", "rpd")
                if limits_res[dim]["source"] in ("user", "reference_verified")
                and limits_res[dim]["limit"] is not None
                and limits_res[dim]["used"] >= limits_res[dim]["limit"]
            ]
            return local_est, suspected
    except Exception:
        return None, None


class MapReduceEngine:
    """
    驅動 PDF 分析執行（map_reduce / map_only / direct），回呼事件供 /pdf-run SSE 端點串流。
    """

    def __init__(self, llm_service: Optional[LLMService] = None):
        self.llm_service = llm_service or LLMService()

    async def _check_pre_call_guards(
        self,
        api_key_id: Optional[int],
        model_name: str,
        api_key_alias: str,
        api_key_billing: str,
        provider: str,
        est_call_tokens: int,
        phase: str,
        index: int,
    ) -> Optional[Dict[str, Any]]:
        """
        每次上游呼叫前檢查額度（已用量 + 本次預估）與查詢限流狀態。
        若阻擋，回傳與 #16 相容的錯誤 payload。
        """
        async with AsyncSessionLocal() as guard_session:
            key_obj = await guard_session.get(APIKey, api_key_id) if api_key_id is not None else None
            if api_key_id is not None and (key_obj is None or key_obj.deleted_at is not None):
                return {
                    "code": "KEY_UNUSABLE",
                    "http_status": 409,
                    "provider": provider,
                    "model": model_name,
                    "api_key_alias": api_key_alias,
                    "message": "金鑰已失效或已被刪除，已停止後續呼叫",
                    "upstream_message": None,
                    "retry_after_seconds": None,
                    "suspected_windows": [],
                    "local_estimate": None,
                    "details": {},
                    "phase": phase,
                    "index": index,
                }

            # 檢查 RateLimiter（不主動預先阻擋，但確保 RPD/RPM/TPM 計算路徑可觀測）
            if key_obj is not None:
                try:
                    ref_svc = LimitReferenceService()
                    default_tier = "free" if api_key_billing == "free" else "tier1"
                    ref_info = ref_svc.get_model_limit(provider, model_name, tier=default_tier)
                    await RateLimiterService(guard_session).calculate_limits(
                        api_key_id=key_obj.id,
                        model=model_name,
                        ref_model_info=ref_info,
                    )
                except Exception:
                    pass

            quota_res = await check_projected_quota(
                db=guard_session,
                key_obj=key_obj,
                model=model_name,
                projected_tokens_high=est_call_tokens,
                projected_usd_high=None,
            )
            if quota_res["blocked"]:
                return {
                    "code": quota_res["code"],
                    "http_status": quota_res.get("http_status", 403),
                    "provider": provider,
                    "model": model_name,
                    "api_key_alias": api_key_alias,
                    "message": quota_res["message"],
                    "upstream_message": None,
                    "retry_after_seconds": None,
                    "suspected_windows": [],
                    "local_estimate": None,
                    "details": quota_res.get("details", {}),
                    "phase": phase,
                    "index": index,
                }
        return None

    async def _record_single_call_usage(
        self,
        api_key_id: Optional[int],
        model_name: str,
        input_tokens: int,
        output_tokens: int,
        is_estimated: bool,
        status: str,
        http_status: int,
        error_code: Optional[str] = None,
        error_message: Optional[str] = None,
        retry_after_seconds: Optional[int] = None,
        latency_ms: Optional[int] = None,
    ) -> None:
        async with AsyncSessionLocal() as usage_session:
            key_obj = await usage_session.get(APIKey, api_key_id) if api_key_id is not None else None
            await UsageService(usage_session).record_usage(
                api_key=key_obj,
                model=model_name,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                is_estimated=is_estimated,
                status=status,
                http_status=http_status,
                error_code=error_code,
                error_message=error_message,
                retry_after_seconds=retry_after_seconds,
                latency_ms=latency_ms,
            )

    async def _stream_single_call(
        self,
        messages: List[Dict[str, str]],
        model_name: str,
        decrypted_key: str,
        base_url: Optional[str],
        api_key_id: Optional[int],
        api_key_alias: str,
        api_key_billing: str,
        provider: str,
        scenario: str,
        phase: str,
        index: int,
        is_disconnected: Callable[[], Awaitable[bool]],
        emit_delta: bool,
    ):
        """
        Async generator：產生 {"kind": "delta", "text": ...} 與最終 {"kind": "result", ...}。
        """
        est_in_tokens = max(self.llm_service.estimate_tokens(model_name, messages, base_url=base_url), 1)
        guard_err = await self._check_pre_call_guards(
            api_key_id=api_key_id,
            model_name=model_name,
            api_key_alias=api_key_alias,
            api_key_billing=api_key_billing,
            provider=provider,
            est_call_tokens=est_in_tokens,
            phase=phase,
            index=index,
        )
        if guard_err is not None:
            await self._record_single_call_usage(
                api_key_id=api_key_id,
                model_name=model_name,
                input_tokens=0,
                output_tokens=0,
                is_estimated=True,
                status="failed",
                http_status=guard_err.get("http_status") or 403,
                error_code=guard_err.get("code"),
                error_message=guard_err.get("message"),
                latency_ms=0,
            )
            yield {"kind": "error", "error": guard_err}
            return

        if await is_disconnected():
            yield {"kind": "aborted"}
            return

        accumulated = ""
        final_usage = None
        is_aborted = False
        is_failed = False
        error_payload: Optional[Dict[str, Any]] = None
        start_ts = datetime.datetime.now()

        stream = self.llm_service.stream_chat(
            model_name=model_name,
            messages=messages,
            decrypted_api_key=decrypted_key,
            base_url=base_url,
            scenario=scenario or "normal",
        )
        try:
            async for chunk in stream:
                if await is_disconnected():
                    is_aborted = True
                    break
                choices = chunk.get("choices") or []
                if choices:
                    delta = choices[0].get("delta") or {}
                    delta_text = delta.get("content") or ""
                    if delta_text:
                        accumulated += delta_text
                        if emit_delta:
                            yield {"kind": "delta", "text": delta_text}
                if chunk.get("usage"):
                    final_usage = chunk["usage"]
        except (asyncio.CancelledError, GeneratorExit):
            is_aborted = True
            raise
        except Exception as exc:
            is_failed = True
            local_est, suspected = await _collect_local_rate_limit_context(
                api_key_id=api_key_id,
                model_name=model_name,
                api_key_billing=api_key_billing,
                provider=provider,
            )
            error_payload = classify_chat_error(
                e=exc,
                model_name=model_name,
                api_key_alias=api_key_alias,
                decrypted_key=decrypted_key,
                base_url=base_url,
                local_estimate=local_est,
                suspected_windows=suspected,
            )
            error_payload["phase"] = phase
            error_payload["index"] = index
        finally:
            try:
                await asyncio.shield(stream.aclose())
            except Exception:
                pass

            latency_ms = int((datetime.datetime.now() - start_ts).total_seconds() * 1000)
            in_tok, out_tok, tok_is_est = resolve_usage_tokens(
                llm_service=self.llm_service,
                model_name=model_name,
                normalized_messages=messages,
                accumulated_text=accumulated,
                final_usage=final_usage,
                base_url=base_url,
            )
            eff_is_est = bool(is_aborted or is_failed or tok_is_est)
            usage_status = "aborted" if is_aborted else ("failed" if is_failed else "success")
            http_status = 499 if is_aborted else ((error_payload.get("http_status") or 500) if is_failed and error_payload else 200)

            await asyncio.shield(
                self._record_single_call_usage(
                    api_key_id=api_key_id,
                    model_name=model_name,
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    is_estimated=eff_is_est,
                    status=usage_status,
                    http_status=http_status,
                    error_code=error_payload.get("code") if error_payload else None,
                    error_message=error_payload.get("upstream_message") if error_payload else None,
                    retry_after_seconds=error_payload.get("retry_after_seconds") if error_payload else None,
                    latency_ms=latency_ms,
                )
            )

        if is_aborted:
            yield {"kind": "aborted", "input_tokens": in_tok, "output_tokens": out_tok, "is_estimated": True}
            return
        if is_failed and error_payload is not None:
            yield {"kind": "error", "error": error_payload, "input_tokens": in_tok, "output_tokens": out_tok}
            return

        yield {
            "kind": "result",
            "text": accumulated,
            "input_tokens": in_tok,
            "output_tokens": out_tok,
            "is_estimated": eff_is_est,
        }

    async def execute(
        self,
        action_id: str,
        strategy: str,
        chunks: List[Dict[str, Any]],
        source_filename: str,
        model_name: str,
        decrypted_key: str,
        api_key_id: Optional[int],
        api_key_alias: str,
        api_key_billing: str,
        context_window: int,
        params: Optional[Dict[str, Any]] = None,
        base_url: Optional[str] = None,
        scenario: str = "normal",
        is_disconnected: Optional[Callable[[], Awaitable[bool]]] = None,
    ):
        """
        依策略執行 direct / map_only / map_reduce，逐步 yield 事件：
        - {"event": "progress", "data": ...}
        - {"event": "delta", "data": {"text": ...}}
        - {"event": "error", "data": {"error": ...}}
        - {"event": "summary_result", "data": {"status": ..., "output_text": ..., "map_results": [...], "usage": ...}}
        """
        async def _never_disconnected() -> bool:
            return False

        check_disconnect = is_disconnected or _never_disconnected
        provider = self.llm_service.get_model_info(model_name, base_url=base_url).get("provider", "unknown")

        total_input_tokens = 0
        total_output_tokens = 0
        any_estimated = False
        total_calls = 0
        completed_map_results: List[Dict[str, Any]] = []
        final_output_text = ""

        def _usage_summary(force_estimated: bool = False) -> Dict[str, Any]:
            return {
                "input_tokens": total_input_tokens,
                "output_tokens": total_output_tokens,
                "is_estimated": bool(force_estimated or any_estimated),
                "calls": total_calls,
            }

        # === 1. Direct 模式 ===
        if strategy == "direct":
            first_chunk = chunks[0]
            p_start = int(first_chunk.get("page_start", 1))
            p_end = int(first_chunk.get("page_end", 1))
            pages_str = _format_pages(p_start, p_end)

            if await check_disconnect():
                yield {
                    "event": "summary_result",
                    "data": {
                        "status": "aborted",
                        "output_text": "",
                        "map_results": [],
                        "usage": _usage_summary(force_estimated=True),
                    },
                }
                return

            yield {
                "event": "progress",
                "data": {"phase": "direct", "index": 1, "total": 1, "status": "start", "pages": pages_str},
            }

            if first_chunk.get("retrieved_passages"):
                # P3-02：長文件問答只送出檢索段落，包在 <retrieved_passages>（#25）
                messages = build_retrieval_qa_messages(
                    passages=first_chunk["retrieved_passages"],
                    source=source_filename,
                    params=params,
                    index_total=first_chunk.get("index_passages"),
                )
            else:
                messages = build_direct_messages(
                    action_id=action_id,
                    document_text=first_chunk["text"],
                    source=source_filename,
                    page_start=p_start,
                    page_end=p_end,
                    params=params,
                    max_output_tokens=REDUCE_OUTPUT_MAX_TOKENS,
                )

            call_status = "completed"
            call_gen = self._stream_single_call(
                messages=messages,
                model_name=model_name,
                decrypted_key=decrypted_key,
                base_url=base_url,
                api_key_id=api_key_id,
                api_key_alias=api_key_alias,
                api_key_billing=api_key_billing,
                provider=provider,
                scenario=scenario,
                phase="direct",
                index=1,
                is_disconnected=check_disconnect,
                emit_delta=True,
            )
            try:
                async for item in call_gen:
                    if item["kind"] == "delta":
                        final_output_text += item["text"]
                        yield {"event": "delta", "data": {"text": item["text"]}}
                    elif item["kind"] == "aborted":
                        call_status = "aborted"
                        total_calls += 1
                        total_input_tokens += int(item.get("input_tokens", 0))
                        total_output_tokens += int(item.get("output_tokens", 0))
                        any_estimated = True
                    elif item["kind"] == "error":
                        call_status = "failed"
                        total_calls += 1
                        total_input_tokens += int(item.get("input_tokens", 0))
                        total_output_tokens += int(item.get("output_tokens", 0))
                        any_estimated = True
                        yield {"event": "error", "data": {"error": item["error"]}}
                    elif item["kind"] == "result":
                        total_calls += 1
                        total_input_tokens += int(item["input_tokens"])
                        total_output_tokens += int(item["output_tokens"])
                        any_estimated = any_estimated or bool(item["is_estimated"])
                        final_output_text = item["text"]
            finally:
                try:
                    await asyncio.shield(call_gen.aclose())
                except Exception:
                    pass

            if call_status == "completed":
                yield {
                    "event": "progress",
                    "data": {"phase": "direct", "index": 1, "total": 1, "status": "done", "pages": pages_str},
                }

            yield {
                "event": "summary_result",
                "data": {
                    "status": call_status,
                    "output_text": final_output_text,
                    "map_results": [],
                    "usage": _usage_summary(force_estimated=(call_status != "completed")),
                },
            }
            return

        # === 2. Map 階段（map_reduce 與 map_only 共用循序處理）===
        total_chunks = len(chunks)
        for idx, chunk in enumerate(chunks, start=1):
            if await check_disconnect():
                yield {
                    "event": "summary_result",
                    "data": {
                        "status": "aborted",
                        "output_text": final_output_text,
                        "map_results": completed_map_results,
                        "usage": _usage_summary(force_estimated=True),
                    },
                }
                return

            p_start = int(chunk["page_start"])
            p_end = int(chunk["page_end"])
            pages_str = _format_pages(p_start, p_end)

            yield {
                "event": "progress",
                "data": {"phase": "map", "index": idx, "total": total_chunks, "status": "start", "pages": pages_str},
            }

            messages = build_map_messages(
                action_id=action_id,
                chunk_text=chunk["text"],
                source=source_filename,
                page_start=p_start,
                page_end=p_end,
                chunk_index=idx,
                chunk_total=total_chunks,
                params=params,
                max_summary_tokens=MAP_SUMMARY_MAX_TOKENS,
            )

            chunk_status = "completed"
            chunk_text = ""
            call_gen = self._stream_single_call(
                messages=messages,
                model_name=model_name,
                decrypted_key=decrypted_key,
                base_url=base_url,
                api_key_id=api_key_id,
                api_key_alias=api_key_alias,
                api_key_billing=api_key_billing,
                provider=provider,
                scenario=scenario,
                phase="map",
                index=idx,
                is_disconnected=check_disconnect,
                emit_delta=False,
            )
            try:
                async for item in call_gen:
                    if item["kind"] == "aborted":
                        chunk_status = "aborted"
                        total_calls += 1
                        total_input_tokens += int(item.get("input_tokens", 0))
                        total_output_tokens += int(item.get("output_tokens", 0))
                        any_estimated = True
                    elif item["kind"] == "error":
                        chunk_status = "failed"
                        total_calls += 1
                        total_input_tokens += int(item.get("input_tokens", 0))
                        total_output_tokens += int(item.get("output_tokens", 0))
                        any_estimated = True
                        yield {"event": "error", "data": {"error": item["error"]}}
                    elif item["kind"] == "result":
                        total_calls += 1
                        total_input_tokens += int(item["input_tokens"])
                        total_output_tokens += int(item["output_tokens"])
                        any_estimated = any_estimated or bool(item["is_estimated"])
                        chunk_text = item["text"]
            finally:
                try:
                    await asyncio.shield(call_gen.aclose())
                except Exception:
                    pass

            if chunk_status != "completed":
                yield {
                    "event": "summary_result",
                    "data": {
                        "status": chunk_status,
                        "output_text": final_output_text,
                        "map_results": completed_map_results,
                        "usage": _usage_summary(force_estimated=True),
                    },
                }
                return

            completed_map_results.append(
                {
                    "index": idx,
                    "total": total_chunks,
                    "page_start": p_start,
                    "page_end": p_end,
                    "pages": pages_str,
                    "summary": chunk_text,
                }
            )
            yield {
                "event": "progress",
                "data": {"phase": "map", "index": idx, "total": total_chunks, "status": "done", "pages": pages_str},
            }

            # map_only（翻譯）：無 Reduce，每塊完成後依序送出該塊 delta
            if strategy == "map_only":
                delta_segment = f"\n\n{chunk_text}" if final_output_text else chunk_text
                final_output_text += delta_segment
                yield {"event": "delta", "data": {"text": delta_segment}}

        if strategy == "map_only":
            yield {
                "event": "summary_result",
                "data": {
                    "status": "completed",
                    "output_text": final_output_text,
                    "map_results": completed_map_results,
                    "usage": _usage_summary(),
                },
            }
            return

        # === 3. Reduce 階段（必要時執行多層 Group Reduce）===
        reduce_budget = max(int(context_window * 0.6) - PROMPT_OVERHEAD_TOKENS - REDUCE_OUTPUT_MAX_TOKENS, 1000)
        current_items: List[Dict[str, Any]] = list(completed_map_results)
        layer = 1

        while len(current_items) > 1:
            combined_tok, _ = count_text_tokens(
                "\n\n".join(str(it.get("summary", "")) for it in current_items),
                model_name=model_name,
                base_url=base_url,
                llm_service=self.llm_service,
            )
            if combined_tok <= reduce_budget:
                break

            # 分組進行中繼群組 Reduce
            groups: List[List[Dict[str, Any]]] = []
            cur_group: List[Dict[str, Any]] = []
            cur_tok = 0
            for it in current_items:
                it_tok, _ = count_text_tokens(
                    str(it.get("summary", "")),
                    model_name=model_name,
                    base_url=base_url,
                    llm_service=self.llm_service,
                )
                if cur_group and (cur_tok + it_tok) > reduce_budget:
                    groups.append(cur_group)
                    cur_group = [it]
                    cur_tok = it_tok
                else:
                    cur_group.append(it)
                    cur_tok += it_tok
            if cur_group:
                groups.append(cur_group)

            # 防護：若所有單項都超過預算導致每組只有 1 項，強制至少兩兩合併避免無限迴圈
            if len(groups) == len(current_items):
                groups = [current_items[i : i + 2] for i in range(0, len(current_items), 2)]

            next_items: List[Dict[str, Any]] = []
            total_groups = len(groups)
            for g_idx, grp in enumerate(groups, start=1):
                if await check_disconnect():
                    yield {
                        "event": "summary_result",
                        "data": {
                            "status": "aborted",
                            "output_text": "",
                            "map_results": completed_map_results,
                            "usage": _usage_summary(force_estimated=True),
                        },
                    }
                    return

                g_p_start = int(grp[0].get("page_start", 1))
                g_p_end = int(grp[-1].get("page_end", g_p_start))
                g_pages = _format_pages(g_p_start, g_p_end)

                yield {
                    "event": "progress",
                    "data": {
                        "phase": "reduce",
                        "index": g_idx,
                        "total": total_groups,
                        "status": "start",
                        "pages": g_pages,
                    },
                }

                grp_messages = build_reduce_messages(
                    action_id=action_id,
                    chunk_summaries=grp,
                    params=params,
                    layer=layer,
                    is_final=False,
                    max_output_tokens=MAP_SUMMARY_MAX_TOKENS,
                )

                grp_status = "completed"
                grp_text = ""
                call_gen = self._stream_single_call(
                    messages=grp_messages,
                    model_name=model_name,
                    decrypted_key=decrypted_key,
                    base_url=base_url,
                    api_key_id=api_key_id,
                    api_key_alias=api_key_alias,
                    api_key_billing=api_key_billing,
                    provider=provider,
                    scenario=scenario,
                    phase="reduce",
                    index=g_idx,
                    is_disconnected=check_disconnect,
                    emit_delta=False,
                )
                try:
                    async for item in call_gen:
                        if item["kind"] == "aborted":
                            grp_status = "aborted"
                            total_calls += 1
                            total_input_tokens += int(item.get("input_tokens", 0))
                            total_output_tokens += int(item.get("output_tokens", 0))
                            any_estimated = True
                        elif item["kind"] == "error":
                            grp_status = "failed"
                            total_calls += 1
                            total_input_tokens += int(item.get("input_tokens", 0))
                            total_output_tokens += int(item.get("output_tokens", 0))
                            any_estimated = True
                            yield {"event": "error", "data": {"error": item["error"]}}
                        elif item["kind"] == "result":
                            total_calls += 1
                            total_input_tokens += int(item["input_tokens"])
                            total_output_tokens += int(item["output_tokens"])
                            any_estimated = any_estimated or bool(item["is_estimated"])
                            grp_text = item["text"]
                finally:
                    try:
                        await asyncio.shield(call_gen.aclose())
                    except Exception:
                        pass

                if grp_status != "completed":
                    yield {
                        "event": "summary_result",
                        "data": {
                            "status": grp_status,
                            "output_text": "",
                            "map_results": completed_map_results,
                            "usage": _usage_summary(force_estimated=True),
                        },
                    }
                    return

                next_items.append(
                    {
                        "index": g_idx,
                        "total": total_groups,
                        "page_start": g_p_start,
                        "page_end": g_p_end,
                        "pages": g_pages,
                        "summary": grp_text,
                    }
                )
                yield {
                    "event": "progress",
                    "data": {
                        "phase": "reduce",
                        "index": g_idx,
                        "total": total_groups,
                        "status": "done",
                        "pages": g_pages,
                    },
                }

            current_items = next_items
            layer += 1

        # 最終 Reduce（逐字串流 delta）
        if await check_disconnect():
            yield {
                "event": "summary_result",
                "data": {
                    "status": "aborted",
                    "output_text": "",
                    "map_results": completed_map_results,
                    "usage": _usage_summary(force_estimated=True),
                },
            }
            return

        all_p_start = int(chunks[0]["page_start"])
        all_p_end = int(chunks[-1]["page_end"])
        all_pages = _format_pages(all_p_start, all_p_end)

        yield {
            "event": "progress",
            "data": {"phase": "reduce", "index": 1, "total": 1, "status": "start", "pages": all_pages},
        }

        final_messages = build_reduce_messages(
            action_id=action_id,
            chunk_summaries=current_items,
            params=params,
            layer=layer,
            is_final=True,
            max_output_tokens=REDUCE_OUTPUT_MAX_TOKENS,
        )

        final_status = "completed"
        call_gen = self._stream_single_call(
            messages=final_messages,
            model_name=model_name,
            decrypted_key=decrypted_key,
            base_url=base_url,
            api_key_id=api_key_id,
            api_key_alias=api_key_alias,
            api_key_billing=api_key_billing,
            provider=provider,
            scenario=scenario,
            phase="reduce",
            index=1,
            is_disconnected=check_disconnect,
            emit_delta=True,
        )
        try:
            async for item in call_gen:
                if item["kind"] == "delta":
                    final_output_text += item["text"]
                    yield {"event": "delta", "data": {"text": item["text"]}}
                elif item["kind"] == "aborted":
                    final_status = "aborted"
                    total_calls += 1
                    total_input_tokens += int(item.get("input_tokens", 0))
                    total_output_tokens += int(item.get("output_tokens", 0))
                    any_estimated = True
                elif item["kind"] == "error":
                    final_status = "failed"
                    total_calls += 1
                    total_input_tokens += int(item.get("input_tokens", 0))
                    total_output_tokens += int(item.get("output_tokens", 0))
                    any_estimated = True
                    yield {"event": "error", "data": {"error": item["error"]}}
                elif item["kind"] == "result":
                    total_calls += 1
                    total_input_tokens += int(item["input_tokens"])
                    total_output_tokens += int(item["output_tokens"])
                    any_estimated = any_estimated or bool(item["is_estimated"])
                    final_output_text = item["text"]
        finally:
            try:
                await asyncio.shield(call_gen.aclose())
            except Exception:
                pass

        if final_status == "completed":
            yield {
                "event": "progress",
                "data": {"phase": "reduce", "index": 1, "total": 1, "status": "done", "pages": all_pages},
            }

        yield {
            "event": "summary_result",
            "data": {
                "status": final_status,
                "output_text": final_output_text,
                "map_results": completed_map_results,
                "usage": _usage_summary(force_estimated=(final_status != "completed")),
            },
        }
