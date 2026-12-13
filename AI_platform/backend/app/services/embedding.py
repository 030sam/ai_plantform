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

# D-073：提示改成指向 setup.bat 選單（一般使用者不會開命令列打 start.bat 參數）
DOWNLOAD_HINT = (
    "請在專案資料夾執行 setup.bat，選 12「下載 Embedding 模型」（約 470MB，只需一次，之後離線使用）；"
    "或在 AI_platform 資料夾執行 start.bat --download-embedding-model"
)
PACKAGE_HINT = "後端套件沒有裝完整：請執行 setup.bat 選 7「安裝後端套件」，或重新執行 start.bat"
VCREDIST_HINT = (
    "PyTorch 無法載入（通常是這台電腦缺 Microsoft Visual C++ 執行階段）：請執行 setup.bat 選 4「安裝 VC++」，"
    "再選 7 重新安裝後端套件，然後重新啟動 start.bat"
)
REDOWNLOAD_HINT = (
    "模型檔可能不完整或已損毀：請刪除模型資料夾 {name}（預設在 AI_platform\\models\\embedding 底下），"
    "再執行 setup.bat 選 12 重新下載，然後重新啟動 start.bat"
)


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


def _torch_installed() -> bool:
    return importlib.util.find_spec("torch") is not None


# D-073：模型權重檔的檔名（sentence-transformers 存檔會放在模型資料夾或第一層子資料夾）
_WEIGHT_PATTERNS = ("*.safetensors", "pytorch_model.bin")


def _model_files_present(path: Path) -> bool:
    return path.is_dir() and (path / "config.json").exists()


def _model_weights_present(path: Path) -> bool:
    """D-073：只有 config.json、沒有權重檔（例如複製到一半）時，載入一定失敗，事先當成「模型不完整」。"""
    if not path.is_dir():
        return False
    try:
        folders = [path] + [p for p in path.iterdir() if p.is_dir()]
        return any(any(folder.glob(pattern)) for folder in folders for pattern in _WEIGHT_PATTERNS)
    except OSError:
        return False


def _model_signature(path: Path) -> str:
    """模型資料夾的簡單指紋（config.json 的修改時間）；重新下載後指紋改變，就會再試著載入。"""
    try:
        return str((path / "config.json").stat().st_mtime_ns)
    except OSError:
        return ""


# D-073：上次載入失敗的原因（同一份模型檔不重複嘗試；狀態查詢也能事先告訴使用者）
_load_failure: Optional[Dict[str, Any]] = None


def _status(model: str, *, ready: bool, reason: Optional[str], hint: Optional[str]) -> Dict[str, Any]:
    return {"backend": "local", "model": model, "ready": ready, "reason": reason, "hint": hint}


def embedding_status() -> Dict[str, Any]:
    """
    不載入模型的就緒檢查（供 /api/health、/api/pdf-actions、launcher --check 與前端提示）。
    reason：package_missing（套件沒裝）、model_missing（模型沒下載）、model_incomplete（只有設定檔、沒有權重檔）、
    load_failed（之前載入失敗，例如缺 VC++ 或模型損毀；hint 說明怎麼修）。
    """
    backend = (settings.EMBEDDING_BACKEND or "local").lower()
    model = settings.EMBEDDING_MODEL
    if backend == "fake":
        return {"backend": "fake", "model": "fake-hash-embedder", "ready": True, "reason": None, "hint": None}
    path = model_local_path(model)
    if not _package_installed() or not _torch_installed():
        return _status(model, ready=False, reason="package_missing", hint=PACKAGE_HINT)
    if not _model_files_present(path):
        return _status(model, ready=False, reason="model_missing", hint=DOWNLOAD_HINT)
    if not _model_weights_present(path):
        return _status(model, ready=False, reason="model_incomplete", hint=REDOWNLOAD_HINT.format(name=path.name))
    failure = _load_failure
    if failure and failure.get("key") == _cache_key() and failure.get("signature") == _model_signature(path):
        return _status(model, ready=False, reason="load_failed", hint=failure.get("hint"))
    return _status(model, ready=True, reason=None, hint=None)


def _cache_key() -> str:
    backend = (settings.EMBEDDING_BACKEND or "local").lower()
    return f"{backend}|{settings.EMBEDDING_MODEL}|{settings.EMBEDDING_DIR}"


def _is_missing_runtime_error(exc: BaseException) -> bool:
    """
    D-073：PyTorch 的 DLL 載不起來（Windows 缺 VC++ 執行階段）時，import 會丟 OSError（WinError 126／1114）
    或 ImportError「DLL load failed」。這類錯誤重新下載模型沒有用，要裝 VC++。
    """
    seen = set()
    cur: Optional[BaseException] = exc
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        text = str(cur).lower()
        if isinstance(cur, OSError) and ("dll" in text or "winerror 126" in text or "winerror 1114" in text):
            return True
        if isinstance(cur, ImportError) and "dll load failed" in text:
            return True
        cur = cur.__cause__ or cur.__context__
    return False


def get_embedder() -> Embedder:
    """
    回傳目前設定的 Embedder（同步函式，第一次呼叫可能需要數秒載入模型，呼叫端放進 threadpool）。
    未就緒時拋出 EmbeddingUnavailableError，不嘗試下載。
    """
    global _cached, _cached_key, _load_failure
    backend = (settings.EMBEDDING_BACKEND or "local").lower()
    key = _cache_key()
    with _lock:
        if _cached is not None and _cached_key == key:
            return _cached
        if backend == "fake":
            _cached, _cached_key = FakeEmbedder(), key
            return _cached
        status = embedding_status()
        if not status["ready"]:
            reason = status["reason"]
            if reason == "package_missing":
                message = "這台電腦還沒裝好本機 Embedding 套件（sentence-transformers／PyTorch），長文件問答暫時無法使用"
            elif reason == "model_incomplete":
                message = f"Embedding 模型 {settings.EMBEDDING_MODEL} 的檔案不完整，長文件問答暫時無法使用"
            elif reason == "load_failed":
                message = f"Embedding 模型 {settings.EMBEDDING_MODEL} 載入失敗，長文件問答暫時無法使用"
            else:
                message = f"這台電腦還沒下載 Embedding 模型 {settings.EMBEDDING_MODEL}，長文件問答暫時無法使用"
            raise EmbeddingUnavailableError(message, reason=reason, hint=status["hint"] or DOWNLOAD_HINT)
        path = model_local_path(settings.EMBEDDING_MODEL)
        try:
            emb = LocalSentenceTransformerEmbedder(
                settings.EMBEDDING_MODEL,
                path,
                float(settings.RETRIEVAL_MIN_SCORE),
            )
        except Exception as exc:  # 缺 VC++（PyTorch DLL）、模型檔損毀或版本不相容
            missing_runtime = _is_missing_runtime_error(exc)
            hint = VCREDIST_HINT if missing_runtime else REDOWNLOAD_HINT.format(name=path.name)
            logger.warning(
                "載入 Embedding 模型失敗（%s）：%s", "缺執行階段" if missing_runtime else "模型檔", type(exc).__name__
            )
            _load_failure = {"key": key, "signature": _model_signature(path), "hint": hint}
            raise EmbeddingUnavailableError(
                f"Embedding 模型 {settings.EMBEDDING_MODEL} 載入失敗，長文件問答暫時無法使用",
                reason="load_failed",
                hint=hint,
            )
        _load_failure = None
        logger.info("已載入 Embedding 模型 %s（維度 %d）", settings.EMBEDDING_MODEL, emb.dim)
        _cached, _cached_key = emb, key
        return _cached


def reset_embedder_cache() -> None:
    """測試或切換模型時清除快取（含上次載入失敗的紀錄）。"""
    global _cached, _cached_key, _load_failure
    with _lock:
        _cached, _cached_key = None, None
        _load_failure = None
