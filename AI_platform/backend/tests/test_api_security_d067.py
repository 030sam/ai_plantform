"""
D-067：API 回應安全檢查的修正（只用 Mock，不連外）

T-67-01 其他網站送來的寫入請求（Origin 不是本機介面）回 403 CROSS_SITE_BLOCKED，請求不會執行；
        本機介面（CORS_ORIGINS、後端自己的埠；D-069 起不再接受本機其他埠）與沒有 Origin 的請求（命令列、測試）照常；
        讀取（GET）不擋；Origin 為 null、或沒有 Origin 但 Sec-Fetch-Site: cross-site 的寫入也擋
T-67-02 跨站的檔案上傳（multipart）同樣被擋，不寫入附件
T-67-03 422 驗證錯誤不回傳使用者送來的原始值：新增金鑰漏填別名、金鑰太長、改金鑰太短時，回應都不含明文金鑰
T-67-04 回應帶安全標頭（nosniff、X-Frame-Options、Referrer-Policy、CORP），/api/ 預設 no-store；
        圖片附件原本的 Cache-Control 不被覆寫；403 回應也有安全標頭
T-67-05 CSV 防公式注入多擋 Tab／換行開頭與全形 ＝ ＋ － ＠
T-67-06 超長的模型名稱、網址回 422（不再撞到資料庫欄位上限變 500）
"""

import io
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from PIL import Image
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.core.database import Base, get_db
from app.core.security import is_allowed_origin, sanitize_validation_errors
from app.main import app
from app.models.api_keys import APIKey
from app.models.attachments import Attachment
from app.models.conversations import Conversation
from app.services.usage_analytics import _csv_safe

SECRET = "sk-ant-api03-D067SecretValue0123456789abcdef"
BASE = "http://127.0.0.1:8000"


def _png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (16, 12), (200, 30, 30)).save(buf, format="PNG")
    return buf.getvalue()


async def _setup(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(settings, "STORAGE_DIR", str(tmp_path / "storage"))
    db_file = tmp_path / "api_security_d067.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file.as_posix()}", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_maker = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async def override_get_db():
        async with session_maker() as s:
            yield s

    app.dependency_overrides[get_db] = override_get_db
    return engine, session_maker


async def _count(session_maker, model) -> int:
    async with session_maker() as db:
        return int((await db.execute(select(func.count()).select_from(model))).scalar() or 0)


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url=BASE)


# ---------------------------------------------------------------------------
# T-67-01 跨站寫入請求
# ---------------------------------------------------------------------------
def test_is_allowed_origin_rules_t67_01a():
    allowed = ["http://127.0.0.1:5173", "http://localhost:5173"]
    trusted = ["127.0.0.1", "localhost"]
    assert is_allowed_origin(None, allowed, trusted) is True
    assert is_allowed_origin("http://127.0.0.1:5173", allowed, trusted) is True
    assert is_allowed_origin("http://LOCALHOST:5173/", allowed, trusted) is True
    # D-069：本機其他埠（其他本機網頁程式）不再放行；後端自己的埠（/docs）仍可以
    assert is_allowed_origin("http://localhost:3000", allowed, trusted) is False
    assert is_allowed_origin("http://127.0.0.1:8000", allowed, trusted, backend_port=8000) is True
    assert is_allowed_origin("http://evil.example", allowed, trusted) is False
    assert is_allowed_origin("http://127.0.0.1.evil.example", allowed, trusted) is False
    assert is_allowed_origin("null", allowed, trusted) is False
    assert is_allowed_origin("", allowed, trusted) is False
    assert is_allowed_origin("file://", allowed, trusted) is False
    # 設定成 * 不代表任何來源都可以
    assert is_allowed_origin("http://evil.example", ["*"], ["*"]) is False


@pytest.mark.asyncio
async def test_cross_site_write_blocked_t67_01(tmp_path, monkeypatch):
    engine, session_maker = await _setup(tmp_path, monkeypatch)
    try:
        async with _client() as client:
            r = await client.post("/api/conversations", json={"title": "x"}, headers={"Origin": "http://evil.example"})
            assert r.status_code == 403
            assert r.json()["detail"]["error"]["code"] == "CROSS_SITE_BLOCKED"
            assert await _count(session_maker, Conversation) == 0

            r = await client.post("/api/conversations", json={"title": "x"}, headers={"Origin": "null"})
            assert r.status_code == 403

            r = await client.post(
                "/api/conversations", json={"title": "x"}, headers={"Sec-Fetch-Site": "cross-site"}
            )
            assert r.status_code == 403

            # 不帶 Content-Type 的請求本文也會被當成 JSON 解析：跨站送來的照樣擋
            r = await client.post(
                "/api/conversations", content=b'{"title":"x"}', headers={"Origin": "https://evil.example"}
            )
            assert r.status_code == 403
            assert await _count(session_maker, Conversation) == 0

            r = await client.post(
                "/api/conversations", json={"title": "ok1"}, headers={"Origin": "http://127.0.0.1:5173"}
            )
            assert r.status_code == 201
            r = await client.post(
                "/api/conversations", json={"title": "ok2"}, headers={"Origin": "http://localhost:5173", "Sec-Fetch-Site": "same-origin"}
            )
            assert r.status_code == 201
            r = await client.post("/api/conversations", json={"title": "ok3"})
            assert r.status_code == 201
            assert await _count(session_maker, Conversation) == 3

            # 讀取不擋（瀏覽器本來就不讓其他網站讀回應，CORS 只開給本機介面）
            r = await client.get("/api/health", headers={"Origin": "http://evil.example"})
            assert r.status_code == 200
            assert "access-control-allow-origin" not in r.headers

            # 刪除、修改一樣受保護
            conv_id = (await client.get("/api/conversations")).json()[0]["id"]
            r = await client.delete(f"/api/conversations/{conv_id}", headers={"Origin": "http://evil.example"})
            assert r.status_code == 403
            r = await client.patch(
                f"/api/conversations/{conv_id}", json={"title": "改"}, headers={"Origin": "http://evil.example"}
            )
            assert r.status_code == 403
            assert await _count(session_maker, Conversation) == 3
    finally:
        app.dependency_overrides.pop(get_db, None)
        await engine.dispose()


# ---------------------------------------------------------------------------
# T-67-02 跨站上傳
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_cross_site_upload_blocked_t67_02(tmp_path, monkeypatch):
    engine, session_maker = await _setup(tmp_path, monkeypatch)
    try:
        async with session_maker() as db:
            conv = Conversation(title="上傳")
            db.add(conv)
            await db.commit()
            await db.refresh(conv)
            conv_id = conv.id
        async with _client() as client:
            r = await client.post(
                f"/api/conversations/{conv_id}/attachments",
                files={"file": ("a.png", _png(), "image/png")},
                headers={"Origin": "http://evil.example"},
            )
            assert r.status_code == 403
            assert await _count(session_maker, Attachment) == 0

            r = await client.post(
                f"/api/conversations/{conv_id}/attachments",
                files={"file": ("a.png", _png(), "image/png")},
                headers={"Origin": "http://127.0.0.1:5173"},
            )
            assert r.status_code == 201
            assert await _count(session_maker, Attachment) == 1
    finally:
        app.dependency_overrides.pop(get_db, None)
        await engine.dispose()


# ---------------------------------------------------------------------------
# T-67-03 422 不回傳原始值
# ---------------------------------------------------------------------------
def test_sanitize_validation_errors_drops_input_t67_03a():
    errors = [
        {"type": "missing", "loc": ("body", "alias"), "msg": "Field required", "input": {"api_key": SECRET}},
        {"type": "string_too_long", "loc": ("body", "api_key"), "msg": "too long", "input": SECRET,
         "ctx": {"max_length": 4096}, "url": "https://errors.pydantic.dev/x"},
    ]
    cleaned = sanitize_validation_errors(errors)
    assert cleaned[0] == {"type": "missing", "loc": ("body", "alias"), "msg": "Field required"}
    assert cleaned[1] == {"type": "string_too_long", "loc": ("body", "api_key"), "msg": "too long", "ctx": {"max_length": 4096}}
    assert SECRET not in str(cleaned)


@pytest.mark.asyncio
async def test_validation_error_never_echoes_key_t67_03(tmp_path, monkeypatch):
    engine, session_maker = await _setup(tmp_path, monkeypatch)
    try:
        async with _client() as client:
            # 漏填別名：pydantic 預設會把整包請求（含金鑰）放進 input
            r = await client.post("/api/keys", json={"provider": "anthropic", "api_key": SECRET})
            assert r.status_code == 422
            assert SECRET not in r.text
            detail = r.json()["detail"]
            assert isinstance(detail, list) and detail
            assert all("input" not in e for e in detail)
            assert any(e["loc"][-1] == "alias" for e in detail)

            # 供應商填錯：同樣不帶出金鑰
            r = await client.post("/api/keys", json={"alias": "K", "provider": "bad", "api_key": SECRET})
            assert r.status_code == 422
            assert SECRET not in r.text

            # 金鑰超過 4096 字
            long_key = "sk-" + "A" * 5000
            r = await client.post("/api/keys", json={"alias": "K", "provider": "anthropic", "api_key": long_key})
            assert r.status_code == 422
            assert "A" * 100 not in r.text

            # 改金鑰時太短（最少 8 字）
            r = await client.patch("/api/keys/1", json={"api_key": "abc1234"})
            assert r.status_code == 422
            assert "abc1234" not in r.text

            # 請求本文不是 JSON
            r = await client.post(
                "/api/keys", content=b'{"api_key": "' + SECRET.encode() + b'", ', headers={"Content-Type": "application/json"}
            )
            assert r.status_code == 422
            assert SECRET not in r.text
            assert await _count(session_maker, APIKey) == 0
    finally:
        app.dependency_overrides.pop(get_db, None)
        await engine.dispose()


# ---------------------------------------------------------------------------
# T-67-04 安全標頭
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_security_headers_t67_04(tmp_path, monkeypatch):
    engine, session_maker = await _setup(tmp_path, monkeypatch)
    try:
        async with session_maker() as db:
            conv = Conversation(title="標頭")
            db.add(conv)
            await db.commit()
            await db.refresh(conv)
            conv_id = conv.id
        async with _client() as client:
            r = await client.get("/api/health")
            assert r.status_code == 200
            assert r.headers["x-content-type-options"] == "nosniff"
            assert r.headers["x-frame-options"] == "DENY"
            assert r.headers["referrer-policy"] == "no-referrer"
            assert r.headers["cross-origin-resource-policy"] == "same-origin"
            assert r.headers["cache-control"] == "no-store"

            blocked = await client.post("/api/conversations", json={}, headers={"Origin": "http://evil.example"})
            assert blocked.status_code == 403
            assert blocked.headers["x-content-type-options"] == "nosniff"

            up = await client.post(
                f"/api/conversations/{conv_id}/attachments", files={"file": ("a.png", _png(), "image/png")}
            )
            assert up.status_code == 201
            att_id = up.json()["id"]
            img = await client.get(f"/api/attachments/{att_id}/content")
            assert img.status_code == 200
            assert img.headers["cache-control"] == "private, max-age=3600"  # 原本的設定不被覆寫
            assert img.headers["x-content-type-options"] == "nosniff"
            assert img.headers["cross-origin-resource-policy"] == "same-origin"
    finally:
        app.dependency_overrides.pop(get_db, None)
        await engine.dispose()


# ---------------------------------------------------------------------------
# T-67-05 CSV 公式注入
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "value",
    ["=1+1", "+1", "-1", "@SUM(A1)", "\t=1", "\r=1", "\n=1", "＝SUM(A1:A2)", "＋1", "－1", "＠A1"],
)
def test_csv_safe_prefixes_t67_05(value):
    assert _csv_safe(value) == "'" + value


def test_csv_safe_keeps_normal_values_t67_05b():
    assert _csv_safe("我的金鑰") == "我的金鑰"
    assert _csv_safe("gemini-3.5-flash") == "gemini-3.5-flash"
    assert _csv_safe("****1234") == "****1234"
    assert _csv_safe(-1.5) == -1.5
    assert _csv_safe(None) is None


# ---------------------------------------------------------------------------
# T-67-06 超長欄位
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_overlong_fields_return_422_t67_06(tmp_path, monkeypatch):
    engine, session_maker = await _setup(tmp_path, monkeypatch)
    try:
        async with session_maker() as db:
            conv = Conversation(title="長度")
            db.add(conv)
            await db.commit()
            await db.refresh(conv)
            conv_id = conv.id
        async with _client() as client:
            r = await client.post(
                f"/api/conversations/{conv_id}/chat",
                json={"content_blocks": [{"type": "text", "text": "hi"}], "model": "m" * 300},
            )
            assert r.status_code == 422
            r = await client.post(
                f"/api/conversations/{conv_id}/chat",
                json={
                    "content_blocks": [{"type": "text", "text": "hi"}],
                    "model": "gemini-3.5-flash-lite",
                    "base_url": "http://127.0.0.1:1234/" + "v" * 3000,
                },
            )
            assert r.status_code == 422
            r = await client.post("/api/models/discover", json={"base_url": "http://127.0.0.1/" + "x" * 3000})
            assert r.status_code == 422
            r = await client.get(
                "/api/thinking-models/check",
                params={"model": "gemini-3.5-flash-lite", "base_url": "http://127.0.0.1/" + "x" * 3000},
            )
            assert r.status_code == 422
    finally:
        app.dependency_overrides.pop(get_db, None)
        await engine.dispose()
