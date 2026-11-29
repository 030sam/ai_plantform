"""
PDF Token 預估（CJK 感知）、智慧切塊與預估確認摘要服務 (P2-06)

依 12-phase2-design.md §4 與 13-phase2-quick-actions.md §5：
- Token 計數優先使用 litellm.token_counter；不可用或失敗時使用字元類別啟發式（絕不使用 len//4）：
  - CJK 字元：1.0 token/char
  - 拉丁字母／數字：0.3 token/char
  - 空白／標點：0.25 token/char
  - 使用啟發式時，input_high 乘以 1.2 緩衝係數
- 切塊優先於頁界／段落界切分，記錄 page_start / page_end；map_only（翻譯）重疊強制為 0
- estimate_digest 為無狀態 SHA-256，納入 attachment sha256、api_key_id、model、action_id、params、切塊參數與預估總量
- P3-02：問答（qa）文件超過 doc_token_limit 時改為本地 Embedding 檢索相關段落，
  只把檢索段落當成 direct 單次呼叫的輸入；檢索簽章納入 estimate_digest（#23）
"""

import hashlib
import json
import math
import re
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.api_keys import APIKey
from app.models.attachments import Attachment
from app.models.rate_limit_profiles import RateLimitProfile
from app.models.usage_logs import UsageLog
from app.services.limit_reference import LimitReferenceService
from app.services.llm import LLMService
from app.services.pdf_actions import get_action_definition, validate_action_params
from app.services.quota import get_taipei_month_start_utc
from app.services.usage import compute_request_cost, describe_tier_impact, resolve_model_pricing

DEFAULT_CHUNK_TARGET_TOKENS = 3500
DEFAULT_CHUNK_OVERLAP_TOKENS = 200
PROMPT_OVERHEAD_TOKENS = 300
MAP_SUMMARY_MAX_TOKENS = 400
REDUCE_OUTPUT_MAX_TOKENS = 1500
ESTIMATE_DIGEST_VERSION = "p2-v1"

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[。！？.!?\n])")


class ActionDocTooLongError(Exception):
    """direct 型態功能遇到超過長度限制的文件"""

    def __init__(self, action_id: str, doc_tokens: int, limit_tokens: int):
        self.action_id = action_id
        self.doc_tokens = doc_tokens
        self.limit_tokens = limit_tokens
        super().__init__(
            f"文件過長（約 {doc_tokens:,} tokens），功能「{action_id}」目前僅支援 {limit_tokens:,} tokens 內的文件"
        )


def _is_cjk_char(ch: str) -> bool:
    code = ord(ch)
    return (
        0x3040 <= code <= 0x30FF  # 日文假名
        or 0x3400 <= code <= 0x4DBF  # CJK Ext A
        or 0x4E00 <= code <= 0x9FFF  # CJK 基本區
        or 0xAC00 <= code <= 0xD7AF  # 韓文音節
        or 0xF900 <= code <= 0xFAFF  # CJK 相容漢字
        or 0x20000 <= code <= 0x2EBEF  # CJK Ext B-F
    )


def estimate_text_tokens_cjk_heuristic(text: str) -> int:
    """
    依設計文件 §4 的字元類別權重進行 CJK 感知 Token 估算（絕不使用 len//4）。
    """
    if not text:
        return 0
    score = 0.0
    for ch in text:
        if _is_cjk_char(ch):
            score += 1.0
        elif ch.isalnum() and ord(ch) < 0x3000:
            score += 0.3
        else:
            score += 0.25
    return max(int(math.ceil(score)), 1)


def count_text_tokens(
    text: str,
    model_name: str,
    base_url: Optional[str] = None,
    llm_service: Optional[LLMService] = None,
) -> Tuple[int, bool]:
    """
    計算文字 Token 數並回傳 (token_count, used_heuristic)。
    優先使用本機離線 litellm.token_counter；不可用時退回 CJK 啟發式公式。
    """
    if not text:
        return 0, False

    svc = llm_service or LLMService()
    target_model = svc.get_model_info(model_name, base_url=base_url)["litellm_model"]
    try:
        import litellm

        tok = int(litellm.token_counter(model=target_model, text=text))
        if tok > 0:
            return tok, False
    except Exception as exc:
        from app.services.llm import warn_token_counter_failure

        warn_token_counter_failure(exc)

    return estimate_text_tokens_cjk_heuristic(text), True


def _take_tail_for_overlap(text: str, overlap_tokens: int, model_name: str, base_url: Optional[str] = None) -> str:
    """從文字尾端擷取約 overlap_tokens 數量的文字作為下一塊前導重疊。"""
    if overlap_tokens <= 0 or not text:
        return ""
    total_tok, _ = count_text_tokens(text, model_name, base_url=base_url)
    if total_tok <= overlap_tokens:
        return text

    # 依比例估計起點並逐步微調
    approx_chars = max(int(len(text) * (overlap_tokens / max(total_tok, 1))), 1)
    candidate = text[-approx_chars:]
    cand_tok, _ = count_text_tokens(candidate, model_name, base_url=base_url)
    while cand_tok > overlap_tokens and len(candidate) > 1:
        trim = max(len(candidate) // 5, 1)
        candidate = candidate[trim:]
        cand_tok, _ = count_text_tokens(candidate, model_name, base_url=base_url)
    return candidate.lstrip()


def _split_oversized_paragraph(
    para_text: str,
    max_tokens: int,
    model_name: str,
    base_url: Optional[str] = None,
) -> List[str]:
    """將超過 max_tokens 的單一段落於句號／換行處再切分；若單句仍超限則依字元切分。"""
    sentences = [s for s in _SENTENCE_SPLIT_RE.split(para_text) if s]
    if not sentences:
        sentences = [para_text]

    pieces: List[str] = []
    current = ""
    for sent in sentences:
        sent_tok, _ = count_text_tokens(sent, model_name, base_url=base_url)
        if sent_tok > max_tokens:
            if current:
                pieces.append(current)
                current = ""
            # 依比例切片確保每段 <= max_tokens
            step = max(int(len(sent) * (max_tokens / max(sent_tok, 1)) * 0.85), 1)
            idx = 0
            while idx < len(sent):
                end = min(idx + step, len(sent))
                sub = sent[idx:end]
                while len(sub) > 1 and count_text_tokens(sub, model_name, base_url=base_url)[0] > max_tokens:
                    end = idx + max(len(sub) // 2, 1)
                    sub = sent[idx:end]
                pieces.append(sub)
                idx = end
            continue

        candidate = f"{current}{sent}" if current else sent
        cand_tok, _ = count_text_tokens(candidate, model_name, base_url=base_url)
        if cand_tok <= max_tokens:
            current = candidate
        else:
            if current:
                pieces.append(current)
            current = sent

    if current:
        pieces.append(current)
    return pieces


def chunk_pages(
    pages: List[Dict[str, Any]],
    model_name: str,
    target_tokens: int = DEFAULT_CHUNK_TARGET_TOKENS,
    overlap_tokens: int = DEFAULT_CHUNK_OVERLAP_TOKENS,
    base_url: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    依頁界與段落界切分文件為多塊，並維持「所有原文字元都至少出現在一個塊；除重疊外不重複」不變式。
    """
    safe_target = max(int(target_tokens), 50)
    safe_overlap = max(0, min(int(overlap_tokens), safe_target // 2))

    # 1. 拆出所有 (page_n, piece_text)
    pieces: List[Tuple[int, str]] = []
    for page in pages:
        page_n = int(page.get("n", 1))
        page_text = (page.get("text") or "").strip()
        if not page_text:
            continue
        paragraphs = [p.strip() for p in re.split(r"\n\s*\n", page_text) if p.strip()]
        for para in paragraphs:
            p_tok, _ = count_text_tokens(para, model_name, base_url=base_url)
            if p_tok <= safe_target:
                pieces.append((page_n, para))
            else:
                for sub in _split_oversized_paragraph(para, safe_target, model_name, base_url=base_url):
                    if sub:
                        pieces.append((page_n, sub))

    if not pieces:
        return []

    # 2. 累加組塊，控制核心預算留空間給 overlap
    chunks: List[Dict[str, Any]] = []
    cur_pieces: List[Tuple[int, str]] = []
    prev_core_text = ""

    def _flush_chunk() -> None:
        nonlocal prev_core_text
        if not cur_pieces:
            return
        core_text = "\n\n".join(txt for _, txt in cur_pieces)
        page_start = min(pg for pg, _ in cur_pieces)
        page_end = max(pg for pg, _ in cur_pieces)
        overlap_prefix = ""
        if chunks and safe_overlap > 0 and prev_core_text:
            overlap_prefix = _take_tail_for_overlap(prev_core_text, safe_overlap, model_name, base_url=base_url)
        full_text = f"{overlap_prefix}\n{core_text}" if overlap_prefix else core_text
        tok_count, _ = count_text_tokens(full_text, model_name, base_url=base_url)
        chunks.append(
            {
                "index": len(chunks) + 1,
                "page_start": page_start,
                "page_end": page_end,
                "core_text": core_text,
                "text": full_text,
                "tokens": tok_count,
            }
        )
        prev_core_text = core_text

    for page_n, piece_text in pieces:
        if not cur_pieces:
            cur_pieces.append((page_n, piece_text))
            continue

        core_budget = safe_target - (safe_overlap if chunks else 0)
        core_budget = max(core_budget, safe_target // 2)
        candidate_core = "\n\n".join([*(txt for _, txt in cur_pieces), piece_text])
        cand_tok, _ = count_text_tokens(candidate_core, model_name, base_url=base_url)
        if cand_tok <= core_budget:
            cur_pieces.append((page_n, piece_text))
        else:
            _flush_chunk()
            cur_pieces = [(page_n, piece_text)]

    _flush_chunk()
    return chunks


def extract_front_text(
    pages: List[Dict[str, Any]],
    model_name: str,
    max_tokens: int,
    base_url: Optional[str] = None,
) -> Tuple[str, int, int]:
    """依序截取文件前段頁面／段落，不超過 max_tokens（供 classify 使用）。"""
    if not pages:
        return "", 1, 1
    chunks = chunk_pages(pages, model_name=model_name, target_tokens=max_tokens, overlap_tokens=0, base_url=base_url)
    if not chunks:
        return "", 1, 1
    first = chunks[0]
    return first["text"], int(first["page_start"]), int(first["page_end"])


def _estimate_reduce_layers(
    num_chunks: int,
    context_window: int,
    prompt_overhead: int = PROMPT_OVERHEAD_TOKENS,
    summary_tokens: int = MAP_SUMMARY_MAX_TOKENS,
    reduce_output_tokens: int = REDUCE_OUTPUT_MAX_TOKENS,
) -> Tuple[int, int]:
    """
    計算多層 Reduce 所需呼叫次數與層數 (設計文件 §4)。
    回傳：(total_reduce_calls, layer_count)
    """
    if num_chunks <= 1:
        return 0, 0
    budget = max(int(context_window * 0.6) - prompt_overhead - reduce_output_tokens, 1000)
    per_group = max(budget // max(summary_tokens, 1), 2)

    cur = num_chunks
    total_calls = 0
    layers = 0
    while cur * summary_tokens > budget:
        groups = math.ceil(cur / per_group)
        total_calls += groups
        layers += 1
        cur = groups
    # 最終一次 Reduce
    total_calls += 1
    layers += 1
    return total_calls, layers


def _split_per_call(
    chunks: List[Dict[str, Any]],
    output_low: int,
    output_high: int,
    used_heuristic: bool,
) -> Tuple[List[Tuple[int, int]], List[Tuple[int, int]]]:
    """D-034：map_only 逐塊呼叫的 (輸入, 輸出) 拆分；輸出依各塊 Token 比例分配。"""
    factor = 1.2 if used_heuristic else 1.0
    total = sum(int(c["tokens"]) for c in chunks) or 1
    low: List[Tuple[int, int]] = []
    high: List[Tuple[int, int]] = []
    for c in chunks:
        tok = int(c["tokens"])
        share = tok / total
        low.append((tok + PROMPT_OVERHEAD_TOKENS, int(output_low * share)))
        high.append((int(math.ceil((tok + PROMPT_OVERHEAD_TOKENS) * factor)), int(math.ceil(output_high * share))))
    return low, high


def compute_estimate_digest(
    attachment_sha256: str,
    api_key_id: Optional[int],
    model: str,
    action_id: str,
    normalized_params: Dict[str, Any],
    chunk_target_tokens: int,
    chunk_overlap_tokens: int,
    strategy: str,
    chunk_count: int,
    input_low: int,
    input_high: int,
    output_low: int,
    output_high: int,
    extra: Optional[Dict[str, Any]] = None,
) -> str:
    """產生無狀態 SHA-256 estimate_digest（含 action_id 與 params；extra 為 None 時與第二階段相同）。"""
    payload = {
        "v": ESTIMATE_DIGEST_VERSION,
        "sha256": attachment_sha256,
        "api_key_id": api_key_id,
        "model": model,
        "action_id": action_id,
        "params": normalized_params,
        "chunk_target_tokens": int(chunk_target_tokens),
        "chunk_overlap_tokens": int(chunk_overlap_tokens),
        "strategy": strategy,
        "chunk_count": int(chunk_count),
        "input_low": int(input_low),
        "input_high": int(input_high),
        "output_low": int(output_low),
        "output_high": int(output_high),
    }
    if extra is not None:
        payload["extra"] = extra
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    return f"sha256:{digest}"


async def build_pdf_estimate(
    db: AsyncSession,
    attachment: Attachment,
    sidecar_data: Dict[str, Any],
    key_obj: Optional[APIKey],
    model: str,
    action_id: str = "summary",
    raw_params: Optional[Dict[str, Any]] = None,
    chunk_target_tokens: Optional[int] = None,
    chunk_overlap_tokens: Optional[int] = None,
    base_url: Optional[str] = None,
) -> Dict[str, Any]:
    """
    執行切塊、Token 預估、費用估算、限流提示與 digest 計算（絕不呼叫任何 LLM）。
    回傳 {"estimate": <契約 §2.2 回應 dict>, "chunks": [...], "normalized_params": {...}, ...}
    """
    action = get_action_definition(action_id)
    normalized_params = validate_action_params(action_id, raw_params)

    pages: List[Dict[str, Any]] = list(sidecar_data.get("pages") or [])
    full_text = "\n\n".join((p.get("text") or "").strip() for p in pages if (p.get("text") or "").strip())

    llm_svc = LLMService()
    effective_base_url = base_url or (key_obj.base_url if key_obj else None)
    model_info = llm_svc.get_model_info(model, base_url=effective_base_url)
    context_window = int(model_info.get("context_window") or 8000)
    provider = str(model_info.get("provider") or "unknown")

    doc_tokens, used_heuristic = count_text_tokens(
        full_text, model_name=model, base_url=effective_base_url, llm_service=llm_svc
    )

    doc_limit = action.get("doc_token_limit")
    retrieval_info: Optional[Dict[str, Any]] = None
    if doc_limit is not None and doc_tokens > int(doc_limit):
        if not action.get("retrieval_fallback"):
            raise ActionDocTooLongError(action_id=action_id, doc_tokens=doc_tokens, limit_tokens=int(doc_limit))
        # P3-02：長文件問答改用本地檢索（建索引與檢索皆不呼叫 LLM；找不到相關段落時拋出 RetrievalNoMatchError）
        from app.services.pdf_index import render_passages_for_estimate, retrieve  # 延遲 import 避免循環

        retrieval_info = await retrieve(
            attachment.storage_relpath,
            attachment.sha256 or "",
            pages,
            str(normalized_params.get("question") or ""),
        )

    req_target = int(chunk_target_tokens) if chunk_target_tokens is not None else DEFAULT_CHUNK_TARGET_TOKENS
    req_target = max(req_target, 50)

    pattern = action["pattern"]
    if pattern in ("map_only", "direct"):
        effective_overlap = 0
    else:
        default_ov = int(action.get("chunk_overlap_tokens") or DEFAULT_CHUNK_OVERLAP_TOKENS)
        effective_overlap = int(chunk_overlap_tokens) if chunk_overlap_tokens is not None else default_ov
        effective_overlap = max(0, min(effective_overlap, req_target // 2))

    # 切塊與策略判定
    chunks: List[Dict[str, Any]] = []
    if pattern == "direct":
        strategy = "direct"
        front_limit = action.get("front_token_limit")
        if retrieval_info is not None:
            found = retrieval_info["passages"]
            effective_text = render_passages_for_estimate(found)
            p_start = min(p.page_start for p in found)
            p_end = max(p.page_end for p in found)
            eff_doc_tokens, _ = count_text_tokens(
                effective_text, model_name=model, base_url=effective_base_url, llm_service=llm_svc
            )
        elif front_limit is not None:
            effective_text, p_start, p_end = extract_front_text(
                pages, model_name=model, max_tokens=int(front_limit), base_url=effective_base_url
            )
            eff_doc_tokens, _ = count_text_tokens(
                effective_text, model_name=model, base_url=effective_base_url, llm_service=llm_svc
            )
        else:
            effective_text = full_text
            p_start = int(pages[0]["n"]) if pages else 1
            p_end = int(pages[-1]["n"]) if pages else 1
            eff_doc_tokens = doc_tokens

        direct_chunk: Dict[str, Any] = {
            "index": 1,
            "page_start": p_start,
            "page_end": p_end,
            "core_text": effective_text,
            "text": effective_text,
            "tokens": eff_doc_tokens,
        }
        if retrieval_info is not None:
            direct_chunk["retrieved_passages"] = list(retrieval_info["passages"])
            direct_chunk["index_passages"] = int(retrieval_info["index_passages"])
        chunks = [direct_chunk]
        chunk_count = 1
        calls = {"map": 0, "reduce": 0, "total": 1}
        input_low = eff_doc_tokens + PROMPT_OVERHEAD_TOKENS
        input_high = int(math.ceil(input_low * (1.2 if used_heuristic else 1.0)))
        output_low = 150
        output_high = 1000
        calls_low = [(input_low, output_low)]
        calls_high = [(input_high, output_high)]
    else:
        chunks = chunk_pages(
            pages,
            model_name=model,
            target_tokens=req_target,
            overlap_tokens=effective_overlap,
            base_url=effective_base_url,
        )
        if not chunks:
            chunks = [
                {
                    "index": 1,
                    "page_start": 1,
                    "page_end": max(len(pages), 1),
                    "core_text": full_text,
                    "text": full_text,
                    "tokens": doc_tokens,
                }
            ]

        chunk_count = len(chunks)
        if pattern == "map_only":
            strategy = "map_only"
            calls = {"map": chunk_count, "reduce": 0, "total": chunk_count}
            sum_chunk_toks = sum(c["tokens"] for c in chunks)
            input_low = sum_chunk_toks + chunk_count * PROMPT_OVERHEAD_TOKENS
            input_high = int(math.ceil(input_low * (1.2 if used_heuristic else 1.0)))
            # 13-phase2-quick-actions.md §5：翻譯輸出與原文相近，高估取 1.5x D
            output_low = max(int(doc_tokens * 0.8), 100)
            output_high = max(int(math.ceil(doc_tokens * 1.5)), 200)
            calls_low, calls_high = _split_per_call(
                chunks, output_low, output_high, used_heuristic
            )
        elif chunk_count <= 1:
            # map_reduce 功能遇短文件自動降為 direct
            strategy = "direct"
            calls = {"map": 0, "reduce": 0, "total": 1}
            input_low = doc_tokens + PROMPT_OVERHEAD_TOKENS
            input_high = int(math.ceil(input_low * (1.2 if used_heuristic else 1.0)))
            output_low = 300
            output_high = REDUCE_OUTPUT_MAX_TOKENS
            calls_low = [(input_low, output_low)]
            calls_high = [(input_high, output_high)]
        else:
            strategy = "map_reduce"
            reduce_calls, _ = _estimate_reduce_layers(
                num_chunks=chunk_count,
                context_window=context_window,
            )
            calls = {"map": chunk_count, "reduce": reduce_calls, "total": chunk_count + reduce_calls}
            sum_chunk_toks = sum(c["tokens"] for c in chunks)
            map_input = sum_chunk_toks + chunk_count * PROMPT_OVERHEAD_TOKENS
            reduce_in_low = int(PROMPT_OVERHEAD_TOKENS + chunk_count * MAP_SUMMARY_MAX_TOKENS * 0.5)
            reduce_in_high = int(PROMPT_OVERHEAD_TOKENS + chunk_count * MAP_SUMMARY_MAX_TOKENS * 1.0)
            input_low = int(map_input + reduce_in_low)
            input_high = int(math.ceil((map_input + reduce_in_high) * (1.2 if used_heuristic else 1.0)))
            output_low = chunk_count * 150 + 500
            output_high = chunk_count * MAP_SUMMARY_MAX_TOKENS + REDUCE_OUTPUT_MAX_TOKENS
            # D-034：逐呼叫拆分，供階梯價判斷（多層 Reduce 保守視為一次 Reduce 呼叫，容易高估、不會低估）
            factor = 1.2 if used_heuristic else 1.0
            calls_low = [(int(c["tokens"]) + PROMPT_OVERHEAD_TOKENS, 150) for c in chunks]
            calls_low.append((reduce_in_low, 500))
            calls_high = [
                (int(math.ceil((int(c["tokens"]) + PROMPT_OVERHEAD_TOKENS) * factor)), MAP_SUMMARY_MAX_TOKENS)
                for c in chunks
            ]
            calls_high.append((int(math.ceil(reduce_in_high * factor)), REDUCE_OUTPUT_MAX_TOKENS))

    # 費用計算
    billing_mode = (key_obj.billing_mode or "free").lower() if key_obj else "free"
    if billing_mode != "paid":
        cost_info: Dict[str, Any] = {"usd_low": 0.0, "usd_high": 0.0, "reason": None}
    else:
        pricing = await resolve_model_pricing(db, model)
        if pricing is None:
            cost_info = {"usd_low": None, "usd_high": None, "reason": "price_unknown"}
        else:
            in_pm = float(pricing["input_price_per_m"])
            out_pm = float(pricing["output_price_per_m"])
            usd_low = round((input_low / 1_000_000) * in_pm + (output_low / 1_000_000) * out_pm, 6)
            usd_high = round((input_high / 1_000_000) * in_pm + (output_high / 1_000_000) * out_pm, 6)
            cost_info = {"usd_low": usd_low, "usd_high": usd_high, "reason": None}
            # D-034：任一次呼叫的輸入超過階梯門檻時，改用逐呼叫階梯價，並附上與基本價的差額
            tier_high = describe_tier_impact(pricing, calls_high)
            if tier_high is not None:
                tiered_low = round(sum(compute_request_cost(pricing, i, o) for i, o in calls_low), 6)
                tiered_high = round(sum(compute_request_cost(pricing, i, o) for i, o in calls_high), 6)
                tiered_low = max(tiered_low, usd_low)
                tiered_high = max(tiered_high, usd_high)
                cost_info = {
                    "usd_low": tiered_low,
                    "usd_high": tiered_high,
                    "reason": None,
                    "tiered": {
                        "applies": True,
                        "threshold_tokens": tier_high["threshold_tokens"],
                        "tier_calls": tier_high["tier_calls"],
                        "base_usd_low": usd_low,
                        "base_usd_high": usd_high,
                        "extra_usd_low": round(tiered_low - usd_low, 6),
                        "extra_usd_high": round(tiered_high - usd_high, 6),
                        "base_input_price_per_m": tier_high["base_input_price_per_m"],
                        "base_output_price_per_m": tier_high["base_output_price_per_m"],
                        "tier_input_price_per_m": tier_high["tier_input_price_per_m"],
                        "tier_output_price_per_m": tier_high["tier_output_price_per_m"],
                        "source": tier_high["source"],
                    },
                }

    # 確認門檻 (Q27)
    if strategy in ("map_reduce", "map_only"):
        requires_confirmation = True
    else:
        threshold = settings.DIRECT_CONFIRM_TOKEN_THRESHOLD
        requires_confirmation = bool(threshold is not None and input_high >= int(threshold))

    # D-034：套用階梯價時一律要求使用者確認
    if cost_info.get("tiered"):
        requires_confirmation = True

    # 警示代碼
    warnings: List[str] = []
    if cost_info.get("tiered"):
        warnings.append("TIERED_PRICING")
    if strategy in ("map_reduce", "map_only"):
        warnings.append("MAP_REDUCE_OVERHEAD")
    if key_obj is not None and billing_mode == "free":
        warnings.append("FREE_TIER_DATA_POLICY")

    # 軟上限預警 (NEAR_SOFT_LIMIT)
    if key_obj is not None and billing_mode == "paid":
        month_start = get_taipei_month_start_utc()
        stmt = select(
            func.coalesce(func.sum(UsageLog.total_tokens), 0),
            func.coalesce(func.sum(UsageLog.estimated_cost), 0.0),
        ).where(UsageLog.api_key_id == key_obj.id, UsageLog.created_at >= month_start)
        row = (await db.execute(stmt)).first()
        used_tokens = int(row[0]) if row else 0
        used_usd = float(row[1]) if row else 0.0
        proj_tokens = used_tokens + input_high + output_high
        proj_usd = used_usd + (float(cost_info["usd_high"]) if cost_info.get("usd_high") is not None else 0.0)
        soft_tok = key_obj.soft_limit_tokens
        soft_usd = float(key_obj.soft_limit_usd) if key_obj.soft_limit_usd is not None else None
        if (soft_tok is not None and proj_tokens >= soft_tok) or (soft_usd is not None and proj_usd >= soft_usd):
            warnings.append("NEAR_SOFT_LIMIT")

    # 限流參考提示（僅 verified 或使用者自訂給數字，#17）
    rate_limit_hint: Dict[str, Any] = {
        "source": "none",
        "confidence": "unknown",
        "rpm": None,
        "rpd": None,
        "note": "本機估算；以上游回應為準",
    }
    user_profile = None
    if key_obj is not None:
        prof_res = await db.execute(
            select(RateLimitProfile).where(
                RateLimitProfile.api_key_id == key_obj.id,
                RateLimitProfile.model == model,
            )
        )
        user_profile = prof_res.scalars().first()

    if user_profile and (user_profile.rpm is not None or user_profile.rpd is not None):
        rate_limit_hint = {
            "source": "user",
            "confidence": "verified",
            "rpm": user_profile.rpm,
            "rpd": user_profile.rpd,
            "note": "本機估算；以上游回應為準",
        }
    else:
        tier = "free" if billing_mode == "free" else "tier1"
        ref_info = LimitReferenceService().get_model_limit(provider, model, tier=tier)
        if ref_info:
            conf = ref_info.get("confidence", "unknown")
            if conf == "verified":
                rate_limit_hint = {
                    "source": "reference",
                    "confidence": "verified",
                    "rpm": ref_info.get("rpm"),
                    "rpd": ref_info.get("rpd"),
                    "note": "本機估算；以上游回應為準",
                }
            else:
                rate_limit_hint = {
                    "source": "reference",
                    "confidence": conf,
                    "rpm": None,
                    "rpd": None,
                    "note": "本機估算；以上游回應為準",
                }

    digest = compute_estimate_digest(
        attachment_sha256=attachment.sha256 or "",
        api_key_id=key_obj.id if key_obj else None,
        model=model,
        action_id=action_id,
        normalized_params=normalized_params,
        chunk_target_tokens=req_target,
        chunk_overlap_tokens=effective_overlap,
        strategy=strategy,
        chunk_count=chunk_count,
        input_low=input_low,
        input_high=input_high,
        output_low=output_low,
        output_high=output_high,
        extra={"retrieval": retrieval_info["signature"]} if retrieval_info is not None else None,
    )

    estimate_payload = {
        "action_id": action_id,
        "strategy": strategy,
        "chunk_count": chunk_count,
        "calls": calls,
        "tokens": {
            "document": doc_tokens,
            "input_low": input_low,
            "input_high": input_high,
            "output_low": output_low,
            "output_high": output_high,
            "is_estimated": True,
        },
        "cost": cost_info,
        "rate_limit_hint": rate_limit_hint,
        "requires_confirmation": requires_confirmation,
        "warnings": warnings,
        "estimate_digest": digest,
    }
    if retrieval_info is not None:
        # 只放頁碼、分數與 Token 數，不含段落原文（#22）
        estimate_payload["retrieval"] = {
            "used": True,
            "passage_count": len(retrieval_info["passages"]),
            "passages": [p.public() for p in retrieval_info["passages"]],
            "embedding_model": retrieval_info["model"],
            "index_passages": int(retrieval_info["index_passages"]),
            "doc_token_limit": int(doc_limit) if doc_limit is not None else None,
        }

    return {
        "estimate": estimate_payload,
        "chunks": chunks,
        "normalized_params": normalized_params,
        "chunk_target_tokens": req_target,
        "chunk_overlap_tokens": effective_overlap,
        "context_window": context_window,
        "used_heuristic": used_heuristic,
    }
