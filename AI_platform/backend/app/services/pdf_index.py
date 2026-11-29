"""
長文件問答：檢索段落切分、向量索引與檢索（第三階段模組 A，P3-02，D-041）。

- 段落以「本機啟發式 Token 估算」切分（與聊天模型無關，換模型不必重建索引），記錄起訖頁碼。
- 索引存附件 sidecar `<uuid>.index.json`（段落中繼資料＋正規化向量），不新增資料表（D-039）。
- 索引含原文片段，**不得寫入 log 或任何回應**（#22）；log 只記段落數與 sha256 前 8 碼。
- 嵌入計算放 `run_in_threadpool`（#3）；同一附件同時只建一次索引。
- 最高相似度低於門檻時回傳空結果，呼叫端不得呼叫模型、不扣額度（AC-A2）。
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

from fastapi.concurrency import run_in_threadpool

from app.core.config import settings
from app.services.embedding import Embedder, get_embedder
from app.services.pdf_chunker import estimate_text_tokens_cjk_heuristic
from app.services.storage import StorageService

logger = logging.getLogger("app.services.pdf_index")

INDEX_FORMAT_VERSION = 1
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[。！？.!?；;\n])")
_build_locks: Dict[str, asyncio.Lock] = {}


class RetrievalNoMatchError(Exception):
    """找不到與問題相關的段落（API 層回 422 `RETRIEVAL_NO_MATCH`，不呼叫模型）。"""

    code = "RETRIEVAL_NO_MATCH"

    def __init__(self, best_score: Optional[float], min_score: float):
        self.best_score = best_score
        self.min_score = min_score
        self.message = "文件中找不到與問題相關的段落，未呼叫模型、未扣額度。可以換個說法，或改用「摘要」。"
        super().__init__(self.message)


def _tok(text: str) -> int:
    return estimate_text_tokens_cjk_heuristic(text) if text else 0


def _hard_split(text: str, max_tokens: int) -> List[str]:
    """單句仍超過上限時，依字元數硬切（CJK 約 1 字 1 Token，英文約 3 字 1 Token，取保守值）。"""
    out: List[str] = []
    buf = ""
    for ch in text:
        if buf and _tok(buf + ch) > max_tokens:
            out.append(buf)
            buf = ""
        buf += ch
    if buf:
        out.append(buf)
    return out


def _split_units(page_text: str, max_tokens: int) -> List[str]:
    """把頁面文字拆成「段落→句子→硬切」的單位，每個單位不超過 max_tokens。"""
    units: List[str] = []
    for para in re.split(r"\n\s*\n", page_text):
        para = para.strip()
        if not para:
            continue
        if _tok(para) <= max_tokens:
            units.append(para)
            continue
        for sent in _SENTENCE_SPLIT_RE.split(para):
            sent = sent.strip()
            if not sent:
                continue
            if _tok(sent) <= max_tokens:
                units.append(sent)
            else:
                units.extend(s for s in _hard_split(sent, max_tokens) if s.strip())
    return units


def split_passages(
    pages: Sequence[Dict[str, Any]],
    target_tokens: int,
    overlap_tokens: int,
) -> List[Dict[str, Any]]:
    """
    切出檢索段落：[{i, page_start, page_end, core, text, tokens}]。
    `core` 為本段新內容；`text` 為加上前段重疊尾巴後送去嵌入的文字。
    """
    target = max(int(target_tokens), 50)
    overlap = max(0, min(int(overlap_tokens), target // 2))

    units: List[Tuple[int, str]] = []
    for page in pages:
        n = int(page.get("n", 1))
        txt = (page.get("text") or "").strip()
        if txt:
            units.extend((n, u) for u in _split_units(txt, target))

    passages: List[Dict[str, Any]] = []
    cur: List[Tuple[int, str]] = []

    def _flush() -> None:
        if not cur:
            return
        core = "\n".join(t for _, t in cur)
        prefix = ""
        if passages and overlap > 0:
            prev = passages[-1]["core"]
            tail = ""
            for ch in reversed(prev):
                if _tok(ch + tail) > overlap:
                    break
                tail = ch + tail
            prefix = tail.strip()
        text = f"{prefix}\n{core}" if prefix else core
        passages.append({
            "i": len(passages),
            "page_start": min(p for p, _ in cur),
            "page_end": max(p for p, _ in cur),
            "core": core,
            "text": text,
            "tokens": _tok(text),
        })

    for page_n, unit in units:
        if cur and _tok("\n".join([*(t for _, t in cur), unit])) > target - overlap:
            _flush()
            cur = []
        cur.append((page_n, unit))
    _flush()
    return passages


def _index_is_current(index: Optional[Dict[str, Any]], sha256: str, emb: Embedder) -> bool:
    if not index:
        return False
    return (
        index.get("version") == INDEX_FORMAT_VERSION
        and index.get("sha256") == sha256
        and index.get("backend") == emb.backend
        and index.get("model") == emb.model_name
        and index.get("passage_tokens") == int(settings.RETRIEVAL_PASSAGE_TOKENS)
        and index.get("overlap_tokens") == int(settings.RETRIEVAL_PASSAGE_OVERLAP_TOKENS)
        and len(index.get("vectors") or []) == len(index.get("passages") or [])
    )


def _build_index_sync(pages: Sequence[Dict[str, Any]], sha256: str) -> Dict[str, Any]:
    emb = get_embedder()
    passages = split_passages(
        pages,
        target_tokens=int(settings.RETRIEVAL_PASSAGE_TOKENS),
        overlap_tokens=int(settings.RETRIEVAL_PASSAGE_OVERLAP_TOKENS),
    )
    vectors = emb.embed_passages([p["text"] for p in passages]) if passages else []
    return {
        "version": INDEX_FORMAT_VERSION,
        "sha256": sha256,
        "backend": emb.backend,
        "model": emb.model_name,
        "dim": emb.dim,
        "passage_tokens": int(settings.RETRIEVAL_PASSAGE_TOKENS),
        "overlap_tokens": int(settings.RETRIEVAL_PASSAGE_OVERLAP_TOKENS),
        "passages": passages,
        "vectors": [[round(float(x), 6) for x in v] for v in vectors],
    }


async def get_or_build_index(
    pdf_relpath: str,
    sha256: str,
    pages: Sequence[Dict[str, Any]],
    storage: Optional[StorageService] = None,
) -> Dict[str, Any]:
    """讀取現有索引；不存在、版本或模型不符時重建並寫回 sidecar。"""
    storage = storage or StorageService()
    emb = await run_in_threadpool(get_embedder)  # 第一次可能需要載入模型
    lock = _build_locks.setdefault(pdf_relpath, asyncio.Lock())
    async with lock:
        index = await storage.read_index_sidecar(pdf_relpath)
        if _index_is_current(index, sha256, emb):
            return index  # type: ignore[return-value]
        index = await run_in_threadpool(_build_index_sync, list(pages), sha256)
        await storage.write_index_sidecar(pdf_relpath, index)
        logger.info(
            "已建立檢索索引：段落 %d、sha256=%s、模型=%s",
            len(index["passages"]), (sha256 or "")[:8], index["model"],
        )
        return index


@dataclass
class RetrievedPassage:
    page_start: int
    page_end: int
    text: str
    score: float
    passage_ids: List[int]
    tokens: int

    def public(self) -> Dict[str, Any]:
        """可放進 API 回應的欄位（不含原文，#22）。"""
        return {
            "page_start": self.page_start,
            "page_end": self.page_end,
            "score": round(self.score, 4),
            "tokens": self.tokens,
        }


def _dot(a: Sequence[float], b: Sequence[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


def _search_sync(index: Dict[str, Any], question: str, top_k: int, max_tokens: int) -> Tuple[List[RetrievedPassage], Optional[float], float]:
    emb = get_embedder()
    passages: List[Dict[str, Any]] = index.get("passages") or []
    vectors: List[List[float]] = index.get("vectors") or []
    min_score = float(emb.min_score)
    if not passages:
        return [], None, min_score

    q = emb.embed_query(question)
    scored = sorted(
        ((float(_dot(q, v)), i) for i, v in enumerate(vectors)),
        key=lambda x: (-x[0], x[1]),
    )
    best = scored[0][0] if scored else None

    picked: List[Tuple[float, int]] = []
    used_tokens = 0
    for score, i in scored:
        if len(picked) >= top_k or score < min_score:
            break
        tok = int(passages[i].get("tokens") or 0)
        if picked and used_tokens + tok > max_tokens:
            continue
        picked.append((score, i))
        used_tokens += tok
    if not picked:
        return [], best, min_score

    # 依原文順序排列並合併相鄰段落（後段只接新內容，避免重疊重複）
    picked.sort(key=lambda x: x[1])
    merged: List[RetrievedPassage] = []
    for score, i in picked:
        p = passages[i]
        if merged and merged[-1].passage_ids[-1] == i - 1:
            m = merged[-1]
            m.text = f"{m.text}\n{p['core']}"
            m.page_end = max(m.page_end, int(p["page_end"]))
            m.score = max(m.score, score)
            m.passage_ids.append(i)
            m.tokens = _tok(m.text)
        else:
            merged.append(RetrievedPassage(
                page_start=int(p["page_start"]),
                page_end=int(p["page_end"]),
                text=p["text"],
                score=score,
                passage_ids=[i],
                tokens=_tok(p["text"]),
            ))
    return merged, best, min_score


async def retrieve(
    pdf_relpath: str,
    sha256: str,
    pages: Sequence[Dict[str, Any]],
    question: str,
    top_k: Optional[int] = None,
    max_tokens: Optional[int] = None,
    storage: Optional[StorageService] = None,
) -> Dict[str, Any]:
    """
    建立（或讀取）索引後檢索問題相關段落。
    回傳 {"passages": [RetrievedPassage...], "signature": str, "model": str, "index_passages": int}；
    找不到相關段落時拋出 RetrievalNoMatchError。
    """
    index = await get_or_build_index(pdf_relpath, sha256, pages, storage=storage)
    k = int(top_k if top_k is not None else settings.RETRIEVAL_TOP_K)
    budget = int(max_tokens if max_tokens is not None else settings.RETRIEVAL_MAX_TOKENS)
    found, best, min_score = await run_in_threadpool(_search_sync, index, question, max(k, 1), max(budget, 100))
    if not found:
        raise RetrievalNoMatchError(best, min_score)

    # 檢索結果簽章（納入 estimate_digest，#23）：模型＋段落編號＋分數
    sig_payload = {
        "model": index.get("model"),
        "backend": index.get("backend"),
        "ids": [p.passage_ids for p in found],
        "scores": [round(p.score, 4) for p in found],
    }
    signature = hashlib.sha256(
        json.dumps(sig_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return {
        "passages": found,
        "signature": f"sha256:{signature}",
        "model": index.get("model"),
        "index_passages": len(index.get("passages") or []),
    }


def render_passages_for_estimate(passages: Sequence[RetrievedPassage]) -> str:
    """估算 Token 用的純文字（與提示詞實際送出的段落內容一致，不含標籤）。"""
    return "\n\n".join(p.text for p in passages)
