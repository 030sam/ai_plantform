"""
D-073：缺少外部相依時，事先檢查並說清楚怎麼修（不呼叫任何模型、不下載、不連正式資料庫）。

T-73-01 Embedding 模型沒下載 → model_missing，提示指向 setup.bat 選 12
T-73-02 只有 config.json、沒有權重檔 → model_incomplete（事先擋下，不等載入失敗）
T-73-03 PyTorch 沒裝 → package_missing，提示指向 setup.bat 選 7
T-73-04 載入時 PyTorch DLL 失敗（缺 VC++）→ load_failed＋VC++ 提示；狀態記住失敗；重新下載後會再試
T-73-05 其他載入失敗 → 提示刪除模型資料夾重新下載（不含絕對路徑）
T-73-06 GET /api/pdf-actions 的問答功能帶 retrieval_status，前端輸入問題前就能提示
T-73-07 MySQL 錯誤辨識：2003／1045／1049／1146 有說明，其他錯誤（例如 1213）不攔
T-73-08 資料庫連不上時 API 回 503 DATABASE_UNAVAILABLE（不是看不懂的 500）
T-73-09 GET /api/system/status：資料庫正常／連不上
T-73-10 自架模型伺服器連不到時，錯誤說明指向 LM Studio／伺服器有沒有開
T-73-11 Tesseract 提示指向 setup.bat 選 11
T-73-12 啟動器會用資料庫檢查結果提示；check_embedding 會檢查權重檔
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import pymysql
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.exc import OperationalError

from app.api.chat import classify_chat_error
from app.core.config import settings
from app.core.database import get_db
from app.main import app
from app.services import embedding as embedding_mod
from app.services import ocr as ocr_mod
from app.services.embedding import EmbeddingUnavailableError, embedding_status, get_embedder, model_local_path
from app.services.system_status import describe_db_error

TESTS_DIR = Path(__file__).resolve().parent
SCRIPTS_DIR = TESTS_DIR.parent.parent / "scripts"


def _mysql_error(code: int, text: str = "error") -> OperationalError:
    return OperationalError("SELECT 1", {}, pymysql.err.OperationalError(code, text))


@pytest.fixture
def local_embedding(monkeypatch, tmp_path):
    """改用 local 後端、模型資料夾指向暫存目錄；套件一律當作已安裝（測試不 import PyTorch）。"""
    monkeypatch.setattr(settings, "EMBEDDING_BACKEND", "local")
    monkeypatch.setattr(settings, "EMBEDDING_DIR", str(tmp_path / "emb"))
    monkeypatch.setattr(embedding_mod, "_package_installed", lambda: True)
    monkeypatch.setattr(embedding_mod, "_torch_installed", lambda: True)
    embedding_mod.reset_embedder_cache()
    yield model_local_path()
    embedding_mod.reset_embedder_cache()


def _write_model(path: Path, *, weights: bool = True) -> None:
    path.mkdir(parents=True, exist_ok=True)
    (path / "config.json").write_text("{}", encoding="utf-8")
    if weights:
        (path / "model.safetensors").write_bytes(b"x")


# ---------------------------------------------------------------------------
# Embedding
# ---------------------------------------------------------------------------
def test_t73_01_model_missing_points_to_setup_menu(local_embedding):
    st = embedding_status()
    assert st["ready"] is False
    assert st["reason"] == "model_missing"
    assert "setup.bat" in st["hint"] and "12" in st["hint"]
    with pytest.raises(EmbeddingUnavailableError) as exc_info:
        get_embedder()
    assert exc_info.value.reason == "model_missing"
    assert "setup.bat" in exc_info.value.hint


def test_t73_02_config_without_weights_is_incomplete(local_embedding):
    _write_model(local_embedding, weights=False)
    st = embedding_status()
    assert st["reason"] == "model_incomplete"
    assert local_embedding.name in st["hint"]
    assert str(local_embedding.parent) not in st["hint"]  # 不回傳本機絕對路徑

    # 權重放在第一層子資料夾（舊版 sentence-transformers 的存法）也算完整
    sub = local_embedding / "0_Transformer"
    sub.mkdir()
    (sub / "pytorch_model.bin").write_bytes(b"x")
    assert embedding_status()["ready"] is True


def test_t73_03_torch_missing_is_package_missing(local_embedding, monkeypatch):
    _write_model(local_embedding)
    monkeypatch.setattr(embedding_mod, "_torch_installed", lambda: False)
    st = embedding_status()
    assert st["reason"] == "package_missing"
    assert "選 7" in st["hint"]


def test_t73_04_dll_failure_gives_vcredist_hint_and_is_remembered(local_embedding, monkeypatch):
    _write_model(local_embedding)
    calls = {"n": 0}

    def boom(*args, **kwargs):
        calls["n"] += 1
        raise OSError('[WinError 126] 找不到指定的模組。 Error loading "torch\\lib\\c10.dll" or one of its dependencies.')

    monkeypatch.setattr(embedding_mod, "LocalSentenceTransformerEmbedder", boom)
    assert embedding_status()["ready"] is True  # 還沒試過載入

    with pytest.raises(EmbeddingUnavailableError) as exc_info:
        get_embedder()
    assert exc_info.value.reason == "load_failed"
    assert "VC++" in exc_info.value.hint and "選 4" in exc_info.value.hint

    # 狀態記住失敗：前端事先就能顯示，且同一份模型檔不會每次重試
    st = embedding_status()
    assert st["ready"] is False and st["reason"] == "load_failed"
    with pytest.raises(EmbeddingUnavailableError):
        get_embedder()
    assert calls["n"] == 1

    # 重新下載（config.json 改變）後會再試一次
    cfg = local_embedding / "config.json"
    later = time.time() + 5
    os.utime(cfg, (later, later))
    assert embedding_status()["ready"] is True
    with pytest.raises(EmbeddingUnavailableError):
        get_embedder()
    assert calls["n"] == 2


def test_t73_05_other_load_failure_suggests_redownload(local_embedding, monkeypatch):
    _write_model(local_embedding)

    def boom(*args, **kwargs):
        raise RuntimeError("Error while deserializing header: HeaderTooLarge")

    monkeypatch.setattr(embedding_mod, "LocalSentenceTransformerEmbedder", boom)
    with pytest.raises(EmbeddingUnavailableError) as exc_info:
        get_embedder()
    hint = exc_info.value.hint
    assert "VC++" not in hint
    assert "選 12" in hint and local_embedding.name in hint
    assert str(local_embedding.parent) not in hint


@pytest.mark.asyncio
async def test_t73_06_pdf_actions_include_retrieval_status(local_embedding):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
        actions = (await client.get("/api/pdf-actions")).json()["actions"]
    qa = next(a for a in actions if a["id"] == "qa")
    assert qa["retrieval_status"]["ready"] is False
    assert qa["retrieval_status"]["reason"] == "model_missing"
    assert "setup.bat" in qa["retrieval_status"]["hint"]
    assert all("retrieval_status" not in a for a in actions if a["id"] != "qa")

    _write_model(local_embedding)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
        actions = (await client.get("/api/pdf-actions")).json()["actions"]
    qa = next(a for a in actions if a["id"] == "qa")
    assert qa["retrieval_status"]["ready"] is True
    assert qa["retrieval_status"]["hint"] is None


# ---------------------------------------------------------------------------
# MySQL
# ---------------------------------------------------------------------------
def test_t73_07_describe_db_errors():
    assert describe_db_error(_mysql_error(2003, "Can't connect to MySQL server on '127.0.0.1'"))["reason"] == "not_running"
    assert describe_db_error(_mysql_error(1045, "Access denied"))["reason"] == "auth_failed"
    assert describe_db_error(_mysql_error(1049, "Unknown database"))["reason"] == "db_missing"
    info = describe_db_error(_mysql_error(1146, "Table doesn't exist"))
    assert info["reason"] == "schema_missing" and "選 9" in info["hint"]
    assert describe_db_error(ConnectionRefusedError(10061, "refused"))["reason"] == "not_running"
    # 不是「資料庫沒準備好」的錯誤不攔，交給原本的處理
    assert describe_db_error(_mysql_error(1213, "Deadlock found")) is None
    assert describe_db_error(ValueError("x")) is None


class _BrokenSession:
    def __init__(self, exc: Exception):
        self._exc = exc

    async def execute(self, *args, **kwargs):
        raise self._exc

    async def get(self, *args, **kwargs):
        raise self._exc

    async def close(self):
        pass


def _override_db(exc: Exception):
    async def _gen():
        yield _BrokenSession(exc)

    app.dependency_overrides[get_db] = _gen


@pytest.mark.asyncio
async def test_t73_08_db_down_returns_503_with_hint():
    _override_db(_mysql_error(2003, "Can't connect to MySQL server on '127.0.0.1' ([WinError 10061])"))
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            resp = await client.get("/api/conversations")
        assert resp.status_code == 503
        err = resp.json()["detail"]["error"]
        assert err["code"] == "DATABASE_UNAVAILABLE"
        assert err["details"]["reason"] == "not_running"
        assert "services.msc" in err["message"]
        assert "10061" not in err["message"]  # 不回傳原始錯誤字串
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.mark.asyncio
async def test_t73_08b_other_db_errors_are_not_swallowed():
    _override_db(_mysql_error(1213, "Deadlock found"))
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            with pytest.raises(OperationalError):
                await client.get("/api/conversations")
    finally:
        app.dependency_overrides.pop(get_db, None)


class _OkSession:
    async def execute(self, *args, **kwargs):
        return None

    async def close(self):
        pass


@pytest.mark.asyncio
async def test_t73_09_system_status(monkeypatch):
    monkeypatch.setattr(ocr_mod, "resolve_tesseract_cmd", lambda: None)
    ocr_mod.reset_tesseract_status_cache()

    async def _ok():
        yield _OkSession()

    app.dependency_overrides[get_db] = _ok
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            data = (await client.get("/api/system/status")).json()
        assert data["database"]["ready"] is True
        assert data["embedding"]["ready"] is True  # conftest 用 fake embedder
        assert data["tesseract"]["ready"] is False
        assert "setup.bat" in data["tesseract"]["hint"]

        _override_db(_mysql_error(1045, "Access denied for user 'ai_platform'@'localhost'"))
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            resp = await client.get("/api/system/status")
        assert resp.status_code == 200
        db = resp.json()["database"]
        assert db["ready"] is False and db["reason"] == "auth_failed"
        assert "選 5" in db["hint"]

        # 其他網站不能讀（D-068）
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            resp = await client.get("/api/system/status", headers={"Sec-Fetch-Site": "cross-site"})
        assert resp.status_code == 403
    finally:
        app.dependency_overrides.pop(get_db, None)
        ocr_mod.reset_tesseract_status_cache()


# ---------------------------------------------------------------------------
# 自架模型、Tesseract、啟動器
# ---------------------------------------------------------------------------
def test_t73_10_self_hosted_network_error_message():
    err = Exception("Connection error: Failed to establish a new connection")
    cloud = classify_chat_error(err, model_name="gpt-4o-mini", api_key_alias="k")
    assert cloud["code"] == "NETWORK_ERROR"
    assert "LM Studio" not in cloud["message"]
    local = classify_chat_error(
        err, model_name="gemma-4-e2b-it", api_key_alias="k", base_url="http://127.0.0.1:1235/v1"
    )
    assert local["code"] == "NETWORK_ERROR"
    assert "LM Studio" in local["message"] and "Start Server" in local["message"]
    assert "127.0.0.1:1235" not in local["message"]


def test_t73_11_tesseract_hint_points_to_setup_menu(monkeypatch):
    monkeypatch.setattr(ocr_mod, "resolve_tesseract_cmd", lambda: None)
    st = ocr_mod.tesseract_status(refresh=True)
    assert st["reason"] == "not_installed"
    assert "setup.bat 選 11" in st["hint"]
    assert "ocr-setup-windows.md" in st["hint"]
    ocr_mod.reset_tesseract_status_cache()


def test_t73_12_launcher_and_check_embedding(monkeypatch, tmp_path):
    launcher_src = (SCRIPTS_DIR / "launcher.py").read_text(encoding="utf-8")
    assert "if ret_db != 0:" in launcher_src
    assert "setup.bat 選 C" in launcher_src

    monkeypatch.syspath_prepend(str(SCRIPTS_DIR))
    sys.modules.pop("check_embedding", None)
    import check_embedding  # noqa: PLC0415

    folder = tmp_path / "m"
    assert check_embedding.model_weights_present(folder) is False
    folder.mkdir()
    (folder / "config.json").write_text("{}", encoding="utf-8")
    assert check_embedding.model_weights_present(folder) is False
    (folder / "model.safetensors").write_bytes(b"x")
    assert check_embedding.model_weights_present(folder) is True
