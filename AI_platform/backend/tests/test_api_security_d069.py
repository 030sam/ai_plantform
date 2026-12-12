"""
D-069：本機其他網頁程式（localhost 的其他埠）不能操作或讀取這個平台（只用 Mock，不連外）

T-69-01 is_allowed_origin：只接受 CORS_ORIGINS 與後端自己的埠；localhost／127.0.0.1 的其他埠一律不接受
T-69-02 Origin 是本機其他埠、或瀏覽器標示 Sec-Fetch-Site: same-site 的請求，不論讀寫都回 403，請求不會執行；
        本機介面（5173）與後端自己的埠（/docs）照常
T-69-03 前端 Vite 開發伺服器關閉 CORS（server.cors: false），不再替本機其他網頁加允許讀取的標頭
"""

import re
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.core.database import Base, get_db
from app.core.security import is_allowed_origin
from app.main import app
from app.models.conversations import Conversation

BASE = "http://127.0.0.1:8000"
FRONTEND_DIR = Path(__file__).resolve().parents[2] / "frontend"


async def _setup(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(settings, "STORAGE_DIR", str(tmp_path / "storage"))
    db_file = tmp_path / "api_security_d069.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file.as_posix()}", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_maker = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async def override_get_db():
        async with session_maker() as s:
            yield s

    app.dependency_overrides[get_db] = override_get_db
    return engine, session_maker


async def _count(session_maker) -> int:
    async with session_maker() as db:
        return int((await db.execute(select(func.count()).select_from(Conversation))).scalar() or 0)


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url=BASE)


# ---------------------------------------------------------------------------
# T-69-01 Origin 規則
# ---------------------------------------------------------------------------
def test_only_frontend_and_backend_port_allowed_t69_01():
    allowed = ["http://127.0.0.1:5173", "http://localhost:5173"]
    trusted = ["127.0.0.1", "localhost"]
    assert is_allowed_origin("http://127.0.0.1:5173", allowed, trusted, backend_port=8000) is True
    assert is_allowed_origin("http://localhost:5173", allowed, trusted, backend_port=8000) is True
    # 後端自己的埠（/docs 頁面）
    assert is_allowed_origin("http://127.0.0.1:8000", allowed, trusted, backend_port=8000) is True
    assert is_allowed_origin("http://localhost:8000/", allowed, trusted, backend_port=8000) is True
    # 本機其他網頁程式
    for origin in (
        "http://localhost:3000",
        "http://127.0.0.1:8080",
        "http://localhost:5174",
        "http://127.0.0.1",
        "https://localhost",
        "http://evil.localhost:5173",
    ):
        assert is_allowed_origin(origin, allowed, trusted, backend_port=8000) is False, origin
    # 後端改用其他埠時跟著改
    assert is_allowed_origin("http://127.0.0.1:9000", allowed, trusted, backend_port=9000) is True
    assert is_allowed_origin("http://127.0.0.1:8000", allowed, trusted, backend_port=9000) is False


# ---------------------------------------------------------------------------
# T-69-02 本機其他埠送來的讀寫都擋
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_other_local_pages_blocked_t69_02(tmp_path, monkeypatch):
    engine, session_maker = await _setup(tmp_path, monkeypatch)
    other = "http://localhost:3000"
    try:
        async with _client() as client:
            # 寫入：Origin 是本機其他埠
            r = await client.post("/api/conversations", json={"title": "x"}, headers={"Origin": other})
            assert r.status_code == 403
            assert r.json()["detail"]["error"]["code"] == "CROSS_SITE_BLOCKED"
            # 寫入：沒有 Origin 但瀏覽器標示 same-site（同主機名稱的其他埠）
            r = await client.post("/api/conversations", json={"title": "x"}, headers={"Sec-Fetch-Site": "same-site"})
            assert r.status_code == 403
            assert await _count(session_maker) == 0

            # 本機介面照常
            r = await client.post(
                "/api/conversations",
                json={"title": "ok"},
                headers={"Origin": "http://127.0.0.1:5173", "Sec-Fetch-Site": "same-origin"},
            )
            assert r.status_code == 201
            r = await client.post(
                "/api/conversations",
                json={"title": "docs"},
                headers={"Origin": f"http://127.0.0.1:{int(settings.PORT)}", "Sec-Fetch-Site": "same-origin"},
            )
            assert r.status_code == 201
            assert await _count(session_maker) == 2
            conv_id = (await client.get("/api/conversations")).json()[0]["id"]

            # 讀取：對話內容、清單、金鑰都不能被本機其他網頁讀出
            for path in ("/api/conversations", f"/api/conversations/{conv_id}/messages", "/api/keys"):
                r = await client.get(path, headers={"Origin": other, "Sec-Fetch-Site": "same-site"})
                assert r.status_code == 403, path
                r = await client.get(path, headers={"Sec-Fetch-Site": "same-site"})
                assert r.status_code == 403, path
                r = await client.get(path, headers={"Origin": other})
                assert r.status_code == 403, path
                r = await client.get(path, headers={"Origin": "http://localhost:5173", "Sec-Fetch-Site": "same-origin"})
                assert r.status_code == 200, path
            # 健康檢查不受影響
            r = await client.get("/api/health", headers={"Origin": other, "Sec-Fetch-Site": "same-site"})
            assert r.status_code == 200
    finally:
        app.dependency_overrides.pop(get_db, None)
        await engine.dispose()


# ---------------------------------------------------------------------------
# T-69-03 Vite 開發伺服器不開 CORS
# ---------------------------------------------------------------------------
def test_vite_dev_server_cors_disabled_t69_03():
    text = (FRONTEND_DIR / "vite.config.ts").read_text(encoding="utf-8")
    server_block = text[text.index("server:"):]
    assert re.search(r"^\s*cors:\s*false\s*,?\s*$", server_block, re.MULTILINE), "vite.config.ts 的 server.cors 應為 false"
