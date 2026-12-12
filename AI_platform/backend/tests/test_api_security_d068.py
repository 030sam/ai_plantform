"""
D-068：第三次安全檢查的修正（只用 Mock，不連外）

T-68-01 其他網站觸發的讀取（GET）也會擋：/api/thinking-models/check 帶 Sec-Fetch-Site: cross-site
        或不是本機介面的 Origin 時回 403，後端不會去查模型資訊（不連使用者指定的網址、不帶金鑰）；
        本機介面（same-origin）、網址列直接開（none）、沒有這些標頭的請求（命令列、啟動器、測試）照常
T-68-02 圖片附件、金鑰清單等其他 /api/ 讀取一樣擋跨站；/api/health 不擋；/docs 不受影響
T-68-03 is_cross_site_request 的判斷規則（寫入沿用 D-067，讀取只看 /api/）
T-68-04 requirements.txt 的安全下限（python-multipart、torch、pillow）
"""

import io
import re
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from starlette.datastructures import Headers

from app.core.config import settings
from app.core.database import Base, get_db
from app.core.security import is_cross_site_request
from app.main import app
from app.models.conversations import Conversation
from app.services.thinking_support import ThinkingSupport

BASE = "http://127.0.0.1:8000"
EVIL = "http://evil.example"
BACKEND_DIR = Path(__file__).resolve().parents[1]


def _png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (16, 12), (30, 120, 200)).save(buf, format="PNG")
    return buf.getvalue()


async def _setup(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(settings, "STORAGE_DIR", str(tmp_path / "storage"))
    db_file = tmp_path / "api_security_d068.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file.as_posix()}", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_maker = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async def override_get_db():
        async with session_maker() as s:
            yield s

    app.dependency_overrides[get_db] = override_get_db
    return engine, session_maker


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url=BASE)


# ---------------------------------------------------------------------------
# T-68-01 跨站讀取不能觸發思考能力查詢（後端對外連線＋自架金鑰）
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_cross_site_get_cannot_trigger_thinking_probe_t68_01(tmp_path, monkeypatch):
    engine, _session_maker = await _setup(tmp_path, monkeypatch)
    calls = []

    async def fake_resolve(model_name, base_url=None, api_key=None):
        calls.append((model_name, base_url))
        return ThinkingSupport(False, True, "unknown", True)

    monkeypatch.setattr("app.api.thinking_models.resolve_thinking_support", fake_resolve)
    url = "/api/thinking-models/check"
    params = {"model": "gemma-4", "base_url": "http://attacker.example:1234/v1"}
    try:
        async with _client() as client:
            # 其他網站用 <img src> / fetch(no-cors) 觸發：瀏覽器會帶 Sec-Fetch-Site: cross-site
            r = await client.get(url, params=params, headers={"Sec-Fetch-Site": "cross-site"})
            assert r.status_code == 403
            assert r.json()["detail"]["error"]["code"] == "CROSS_SITE_BLOCKED"
            # 舊瀏覽器沒有 Sec-Fetch-Site，但 cors 模式會帶 Origin
            r = await client.get(url, params=params, headers={"Origin": EVIL})
            assert r.status_code == 403
            r = await client.get(url, params=params, headers={"Origin": "null"})
            assert r.status_code == 403
            assert calls == []  # 一次都沒有去查

            # 本機介面自己送的、網址列直接開的、命令列的都照常
            r = await client.get(
                url, params=params, headers={"Sec-Fetch-Site": "same-origin", "Origin": "http://127.0.0.1:5173"}
            )
            assert r.status_code == 200
            r = await client.get(url, params=params, headers={"Sec-Fetch-Site": "none"})
            assert r.status_code == 200
            r = await client.get(url, params=params)
            assert r.status_code == 200
            assert len(calls) == 3
    finally:
        app.dependency_overrides.pop(get_db, None)
        await engine.dispose()


# ---------------------------------------------------------------------------
# T-68-02 其他 /api/ 讀取一樣擋；健康檢查與 /docs 不擋
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_cross_site_reads_blocked_except_health_t68_02(tmp_path, monkeypatch):
    engine, session_maker = await _setup(tmp_path, monkeypatch)
    try:
        async with session_maker() as db:
            conv = Conversation(title="讀取")
            db.add(conv)
            await db.commit()
            await db.refresh(conv)
            conv_id = conv.id
        async with _client() as client:
            r = await client.post(
                f"/api/conversations/{conv_id}/attachments",
                files={"file": ("a.png", _png(), "image/png")},
                headers={"Origin": "http://127.0.0.1:5173"},
            )
            assert r.status_code == 201
            att_id = r.json()["id"]

            cross = {"Sec-Fetch-Site": "cross-site"}
            for path in (
                f"/api/attachments/{att_id}/content",
                "/api/keys",
                "/api/conversations",
                f"/api/conversations/{conv_id}/messages",
                "/api/dashboard/usage/export",
            ):
                r = await client.get(path, headers=cross)
                assert r.status_code == 403, path
                assert r.headers.get("x-content-type-options") == "nosniff"

            # 同一個附件，本機介面讀得到
            r = await client.get(f"/api/attachments/{att_id}/content", headers={"Sec-Fetch-Site": "same-origin"})
            assert r.status_code == 200
            assert r.content[:8] == b"\x89PNG\r\n\x1a\n"

            # 健康檢查任何來源都能讀（沒有資料、沒有副作用）
            r = await client.get("/api/health", headers=cross)
            assert r.status_code == 200
            r = await client.get("/api/health", headers={"Origin": EVIL})
            assert r.status_code == 200
            # 不在 /api/ 底下的路徑不受影響：回一般的 404，不是 403（D-070 起 /docs、/openapi.json 預設關閉）
            r = await client.get("/not-an-api-path", headers=cross)
            assert r.status_code == 404
    finally:
        app.dependency_overrides.pop(get_db, None)
        await engine.dispose()


# ---------------------------------------------------------------------------
# T-68-03 判斷規則
# ---------------------------------------------------------------------------
def test_is_cross_site_request_rules_t68_03():
    def h(**kw):
        return Headers({k.replace("_", "-"): v for k, v in kw.items()})

    # 讀取：/api/ 底下才看
    assert is_cross_site_request("GET", "/api/keys", h(sec_fetch_site="cross-site")) is True
    assert is_cross_site_request("HEAD", "/api/keys", h(sec_fetch_site="Cross-Site")) is True
    assert is_cross_site_request("GET", "/api/keys", h(origin=EVIL)) is True
    assert is_cross_site_request("GET", "/api/keys", h(sec_fetch_site="same-origin")) is False
    assert is_cross_site_request("GET", "/api/keys", h(sec_fetch_site="none")) is False
    assert is_cross_site_request("GET", "/api/keys", h()) is False
    assert is_cross_site_request("GET", "/api/keys", h(origin="http://localhost:5173")) is False
    assert is_cross_site_request("GET", "/api/health", h(sec_fetch_site="cross-site")) is False
    assert is_cross_site_request("GET", "/api/health/", h(origin=EVIL)) is False
    assert is_cross_site_request("GET", "/docs", h(sec_fetch_site="cross-site")) is False
    assert is_cross_site_request("GET", "/openapi.json", h(origin=EVIL)) is False
    # 寫入：沿用 D-067（不分路徑）
    assert is_cross_site_request("POST", "/api/health", h(origin=EVIL)) is True
    assert is_cross_site_request("POST", "/anything", h(sec_fetch_site="cross-site")) is True
    assert is_cross_site_request("POST", "/api/keys", h(origin="http://127.0.0.1:5173")) is False
    assert is_cross_site_request("POST", "/api/keys", h()) is False


# ---------------------------------------------------------------------------
# T-68-04 相依套件安全下限
# ---------------------------------------------------------------------------
def _min_version(text: str, package: str) -> tuple:
    m = re.search(rf"^{re.escape(package)}(?:\[[^\]]*\])?\s*>=\s*([0-9][0-9.]*)", text, re.MULTILINE | re.IGNORECASE)
    assert m, f"requirements.txt 找不到 {package} 的下限"
    return tuple(int(x) for x in m.group(1).split("."))


def test_requirements_security_minimums_t68_04():
    text = (BACKEND_DIR / "requirements.txt").read_text(encoding="ascii")
    assert _min_version(text, "python-multipart") >= (0, 0, 22)
    assert _min_version(text, "torch") >= (2, 6, 0)
    assert _min_version(text, "pillow") >= (12, 1, 1)
