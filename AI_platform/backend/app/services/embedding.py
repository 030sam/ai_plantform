"""
本地 Embedding 服務（第三階段模組 A，P3-01，D-039 / D-041）。

- `local`：以 sentence-transformers 在本機產生向量。模型只從 `EMBEDDING_DIR/<模型資料夾>` 離線載入，
  **執行時絕不自動下載**（#26）；下載一律由 PO 執行 `start.bat --download-embedding-model`。
- `fake`：測試用的雜湊向量（字元二元組），不載入任何模型、不需要 PyTorch（#26）。
- sentence-transformers / PyTorch 只在第一次真正需要時才 import，避免拖慢後端啟動與測試。
- 模型載入與推論都是 CPU 密集工作，呼叫端必須放進 `run_in_threadpool`（#3）。
"""
from __future__ import annotations

import hashlib
import importlib.util
import logging
import math
import os
import re
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Protocol, Sequence

from app.core.config import settings

logger = logging.getLogger("app.services.embedding")

DOWNLOAD_HINT = "請在 AI_platform 目錄執行 start.bat --download-embedding-model 下載一次（之後離線使用）"


class EmbeddingUnavailableError(Exception):
    """Embedding 模型或套件尚未就緒（API 層回 422 `EMBEDDING_NOT_READY`）。"""

    code = "EMBEDDING_NOT_READY"

    def __init__(self, message: str, *, reason: str, hint: str = DOWNLOAD_HINT):
        super().__init__(message)
        self.message = message
        self.reason = reason
        self.hint = hint


class Embedder(Protocol):
    backend: str
    model_name: str
    dim: int
    min_score: float

    def embed_passages(self, texts: Sequence[str]) -> List[List[float]]: ...

    def embed_query(self, text: str) -> List[float]: ...


def model_folder_name(model_name: str) -> str:
    """`intfloat/multilingual-e5-small` → `intfloat__multilingual-e5-small`（只留安全字元）。"""
    return re.sub(r"[^A-Za-z0-9._-]+", "__", model_name.strip()).strip("_") or "model"


def model_local_path(model_name: Optional[str] = None) -> Path:
    return settings.embedding_path / model_folder_name(model_name or settings.EMBEDDING_MODEL)


def _normalize(vec: Sequence[float]) -> List[float]:
    norm = math.sqrt(sum(float(x) * float(x) for x in vec))
    if norm <= 0:
        return [0.0 for _ in vec]
    return [float(x) / norm for x in vec]


def _is_e5(model_name: str) -> bool:
    return "e5" in model_name.lower()


# ---------------------------------------------------------------------------
# 測試用 FakeEmbedder
# ---------------------------------------------------------------------------
class FakeEmbedder:
    """
    依「字元二元組（英文以單字）」雜湊到固定維度並正規化的向量。
    不具語意，只有字面重疊程度；足以驗證索引、排序、門檻與流程（#26）。
    """

    backend = "fake"

    def __init__(self, dim: int = 1024, min_score: float = 0.15):
        self.model_name = "fake-hash-embedder"
        self.dim = dim
        self.min_score = min_score

    def _tokens(self, text: str) -> List[str]:
        text = (text or "").lower()
        words = re.findall(r"[a-z0-9]+", text)
        cjk = [ch for ch in text if "㐀" <= ch <= "鿿" or "぀" <= ch <= "ヿ"]
        bigrams = [cjk[i] + cjk[i + 1] for i in range(len(cjk) - 1)]
        return words + bigrams + cjk

    def _embed(self, text: str) -> List[float]:
        vec = [0.0] * self.dim
        for tok in self._tokens(text):
            h = int(hashlib.sha256(tok.encode("utf-8")).hexdigest()[:8], 16)
            vec[h % self.dim] += 1.0
        return _normalize(vec)

    def embed_passages(self, texts: Sequence[str]) -> List[List[float]]:
        return [self._embed(t) for t in texts]

    def embed_query(self, text: str) -> List[float]:
        return self._embed(text)


# ---------------------------------------------------------------------------
# 本機 sentence-transformers
# ---------------------------------------------------------------------------
class LocalSentenceTransformerEmbedder:
    backend = "local"

    def __init__(self, model_name: str, model_path: Path, min_score: float):
        # 離線模式：即使設定錯誤也不會在執行時連網下載（#26）
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
        os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
        from sentence_transformers import SentenceTransformer  # 延遲 import（含 PyTorch）

        self.model_name = model_name
        self.min_score = min_score
        self._model = SentenceTransformer(str(model_path), device="cpu", local_files_only=True)
        dim = self._model.get_sentence_embedding_dimension()
        self.dim = int(dim) if dim else 0
        self._e5 = _is_e5(model_name)

    def _encode(self, texts: Sequence[str]) -> List[List[float]]:
        if not texts:
            return []
        arr = self._model.encode(
            list(texts),
            batch_size=16,
            normalize_embeddings=True,
            show_progress_bar=False,
            convert_to_numpy=True,
        )
        return [[float(x) for x in row] for row in arr]

    def embed_passages(self, texts: Sequence[str]) -> List[List[float]]:
        prefix = "passage: " if self._e5 else ""
        return self._encode([prefix + t for t in texts])

    def embed_query(self, text: str) -> List[float]:
        prefix = "query: " if self._e5 else ""
        return self._encode([prefix + text])[0]


# ---------------------------------------------------------------------------
# 取得 Embedder（延遲載入、只載一次）
# ---------------------------------------------------------------------------
_lock = threading.Lock()
_cached: Optional[Embedder] = None
_cached_key: Optional[str] = None


def _package_installed() -> bool:
    return importlib.util.find_spec("sentence_transformers") is not None


def _model_files_present(path: Path) -> bool:
    return path.is_dir() and (path / "config.json").exists()


def embedding_status() -> Dict[str, Any]:
    """不載入模型的就緒檢查（供 /api/health、launcher --check 與前端提示）。"""
    backend = (settings.EMBEDDING_BACKEND or "local").lower()
    model = settings.EMBEDDING_MODEL
    if backend == "fake":
        return {"backend": "fake", "model": "fake-hash-embedder", "ready": True, "reason": None, "hint": None}
    path = model_local_path(model)
    if not _package_installed():
        return {
            "backend": "local", "model": model, "ready": False, "reason": "package_missing",
            "hint": "尚未安裝 sentence-transformers；請重新執行 start.bat 讓啟動器依 requirements.txt 安裝",
        }
    if not _model_files_present(path):
        return {"backend": "local", "model": model, "ready": False, "reason": "model_missing", "hint": DOWNLOAD_HINT}
    return {"backend": "local", "model": model, "ready": True, "reason": None, "hint": None}


def get_embedder() -> Embedder:
    """
    回傳目前設定的 Embedder（同步函式，第一次呼叫可能需要數秒載入模型，呼叫端放進 threadpool）。
    未就緒時拋出 EmbeddingUnavailableError，不嘗試下載。
    """
    global _cached, _cached_key
    backend = (settings.EMBEDDING_BACKEND or "local").lower()
    key = f"{backend}|{settings.EMBEDDING_MODEL}|{settings.EMBEDDING_DIR}"
    with _lock:
        if _cached is not None and _cached_key == key:
            return _cached
        if backend == "fake":
            _cached, _cached_key = FakeEmbedder(), key
            return _cached
        status = embedding_status()
        if not status["ready"]:
            if status["reason"] == "package_missing":
                raise EmbeddingUnavailableError(
                    "尚未安裝本地 Embedding 套件（sentence-transformers），長文件問答暫時無法使用",
                    reason="package_missing",
                    hint=status["hint"],
                )
            raise EmbeddingUnavailableError(
                f"尚未下載 Embedding 模型 {settings.EMBEDDING_MODEL}，長文件問答暫時無法使用",
                reason="model_missing",
            )
        try:
            emb = LocalSentenceTransformerEmbedder(
                settings.EMBEDDING_MODEL,
                model_local_path(settings.EMBEDDING_MODEL),
                float(settings.RETRIEVAL_MIN_SCORE),
            )
        except Exception as exc:  # 模型檔損毀或版本不相容
            logger.warning("載入 Embedding 模型失敗：%s", type(exc).__name__)
            raise EmbeddingUnavailableError(
                "Embedding 模型載入失敗，請重新下載模型", reason="load_failed"
            )
        logger.info("已載入 Embedding 模型 %s（維度 %d）", settings.EMBEDDING_MODEL, emb.dim)
        _cached, _cached_key = emb, key
        return _cached


def reset_embedder_cache() -> None:
    """測試或切換模型時清除快取。"""
    global _cached, _cached_key
    with _lock:
        _cached, _cached_key = None, None
