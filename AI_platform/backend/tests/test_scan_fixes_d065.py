"""
D-065：2026-12-10 第二次全系統檢查的修正（只用 Mock，不連外）

T-65-01 模型清單搜尋（/api/models/discover）只把金鑰送到它允許的網址：
        雲端金鑰（Gemini）不送到自架網址；沒綁網址的自架金鑰照常送；綁了別的網址的金鑰不送
T-65-02 一般對話送出後更新對話的 updated_at（左側清單排序）；標題先去掉前後空白
T-65-03 文字全是空白又沒有附件時回 422 EMPTY_MESSAGE，不建訊息、不呼叫模型
T-65-04 去重拿到的舊圖片（已屬於之前的訊息）再送一次時，不改寫它原本的 message_id
T-65-05 換模型再跑也會更新對話的 updated_at
T-65-06 建立對話的標題太長時截到 128 字、只有空白時用預設標題
T-65-07 金鑰改名撞到其他金鑰的別名回 409（不再 500）
T-65-08 模式名稱空白回 400、預設金鑰不存在回 404；單價設定接受超過 64 字的模型名稱
"""

import datetime
import io
import json
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from PIL import Image
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.api.models import DiscoverModelsRequest, _key_allowed_for_url, discover_custom_models
from app.core.config import settings
from app.core.crypto import get_crypto_service
from app.core.database import Base, get_db
from app.main import app
from app.models.api_keys import APIKey
from app.models.attachments import Attachment
from app.models.conversations import Conversation
from app.models.messages import Message
from app.services.llm import LLMService
from app.services.stream_finalizer import wait_running_finalizers

MODEL = "gemini-3.5-flash-lite"  # model_registry.json：supports_vision=true
OLD_TIME = datetime.datetime(2020, 1, 1, 0, 0, 0)


def _image_bytes(size=(32, 24)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGBA", size, (10, 120, 200, 255)).save(buf, format="PNG")
    return buf.getvalue()


def _naive(dt: datetime.datetime) -> datetime.datetime:
    return dt.replace(tzinfo=None) if dt.tzinfo is not None else dt


async def _setup(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(settings, "STORAGE_DIR", str(tmp_path / "storage"))
    db_file = tmp_path / "scan_fixes_d065.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file.as_posix()}", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_maker = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async def override_get_db():
        async with session_maker() as s:
            yield s

    app.dependency_overrides[get_db] = override_get_db
    return engine, session_maker


async def _seed(session_maker, *, title: str = "新對話", provider: str = "gemini", base_url=None, alias="Gemini-D065"):
    async with session_maker() as db:
        key = APIKey(
            alias=alias,
            provider=provider,
            encrypted_key=get_crypto_service().encrypt("AIzaD065TestKey1234567"),
            key_last4="4567",
            base_url=base_url,
            billing_mode="free",
        )
        conv = Conversation(title=title)
        db.add_all([key, conv])
        await db.commit()
        await db.refresh(key)
        await db.refresh(conv)
        return conv.id, key.id


async def _rows(session_maker, conv_id) -> List[Message]:
    async with session_maker() as db:
        return list(
            (await db.execute(select(Message).where(Message.conversation_id == conv_id).order_by(Message.id))).scalars().all()
        )


async def _set_conv_time(session_maker, conv_id, when=OLD_TIME):
    async with session_maker() as db:
        conv = await db.get(Conversation, conv_id)
        conv.updated_at = when
        await db.commit()


async def _conv(session_maker, conv_id) -> Conversation:
    async with session_maker() as db:
        return await db.get(Conversation, conv_id)


def _events(raw_text: str) -> List[Dict[str, Any]]:
    out = []
    for block in raw_text.replace("\r\n", "\n").split("\n\n"):
        name, data = "message", []
        for line in block.splitlines():
            if line.startswith("event:"):
                name = line[6:].strip()
            elif line.startswith("data:"):
                data.append(line[5:].strip())
        if data:
            out.append({"event": name, "data": json.loads("\n".join(data))})
    return out


async def _spy_stream(self, model_name, messages, decrypted_api_key, base_url=None, scenario="normal", **kwargs):
    _spy_stream.calls.append(messages)
    yield {"choices": [{"delta": {"content": "好的"}}], "usage": {"prompt_tokens": 3, "completion_tokens": 1}}


_spy_stream.calls = []


# ---------------------------------------------------------------------------
# T-65-01
# ---------------------------------------------------------------------------
def test_key_allowed_for_url_t65_01_unit():
    cloud = APIKey(alias="g", provider="gemini", key_last4="0000", base_url=None)
    custom = APIKey(alias="c", provider="custom", key_last4="0000", base_url=None)
    bound = APIKey(alias="b", provider="openai", key_last4="0000", base_url="http://10.0.0.5:8080/v1")
    tavily = APIKey(alias="t", provider="tavily", key_last4="0000", base_url=None)
    url = "http://127.0.0.1:1234/v1"
    assert _key_allowed_for_url(cloud, url) is False
    assert _key_allowed_for_url(tavily, url) is False
    assert _key_allowed_for_url(custom, url) is True
    assert _key_allowed_for_url(bound, url) is False
    assert _key_allowed_for_url(bound, "http://10.0.0.5:8080/v1/") is True


@pytest.mark.parametrize(
    "provider,base_url,expect_auth",
    [
        ("gemini", None, False),  # 雲端金鑰不能送到自架網址（原本會送出去）
        ("custom", None, True),  # 沒綁網址的自架金鑰：照常送
        ("openai", "http://10.0.0.5:8080/v1", False),  # 綁了別的網址：不送
    ],
)
async def test_discover_sends_key_only_to_allowed_url_t65_01(tmp_path, monkeypatch, provider, base_url, expect_auth):
    engine, session_maker = await _setup(tmp_path, monkeypatch)
    monkeypatch.setattr(settings, "LLM_MODE", "live")
    seen_headers: List[Dict[str, str]] = []

    async def fake_get(url, headers=None):
        seen_headers.append(dict(headers or {}))
        req = httpx.Request("GET", url)
        if url.endswith("/v1/models"):
            return httpx.Response(200, json={"data": [{"id": "local-model"}]}, request=req)
        return httpx.Response(404, request=req)

    mock_client = AsyncMock()
    mock_client.__aenter__.return_value = mock_client
    mock_client.__aexit__.return_value = None
    mock_client.get.side_effect = fake_get
    try:
        _conv_id, key_id = await _seed(session_maker, provider=provider, base_url=base_url)
        with patch("app.api.models.AsyncSessionLocal", side_effect=session_maker), \
             patch("app.api.models._make_http_client", return_value=mock_client):
            data = await discover_custom_models(
                DiscoverModelsRequest(base_url="http://127.0.0.1:1234/v1", api_key_id=key_id)
            )
        assert [m.id for m in data.models] == ["local-model"]
        assert seen_headers, "應該有實際查詢"
        has_auth = any("Authorization" in h for h in seen_headers)
        assert has_auth is expect_auth
        # 不管有沒有帶，金鑰內容都不會出現在回應裡
        assert "AIzaD065TestKey1234567" not in data.model_dump_json()
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


# ---------------------------------------------------------------------------
# T-65-02 / T-65-03 / T-65-05
# ---------------------------------------------------------------------------
async def test_chat_updates_conversation_time_and_title_t65_02(tmp_path, monkeypatch):
    engine, session_maker = await _setup(tmp_path, monkeypatch)
    _spy_stream.calls = []
    try:
        conv_id, key_id = await _seed(session_maker)
        with patch("app.api.chat.AsyncSessionLocal", side_effect=session_maker), \
             patch.object(LLMService, "stream_chat", new=_spy_stream):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                body = {"content_blocks": [{"type": "text", "text": "   第一個問題   "}], "api_key_id": key_id, "model": MODEL}
                r1 = await client.post(f"/api/conversations/{conv_id}/chat", json=body)
                assert r1.status_code == 200
                assert _events(r1.text)[-1]["data"]["status"] == "completed"
                await wait_running_finalizers()
                assert (await _conv(session_maker, conv_id)).title == "第一個問題"

                # 第二則訊息不會改標題，但仍要更新對話時間
                await _set_conv_time(session_maker, conv_id)
                body["content_blocks"] = [{"type": "text", "text": "第二個問題"}]
                r2 = await client.post(f"/api/conversations/{conv_id}/chat", json=body)
                assert r2.status_code == 200
                await wait_running_finalizers()
                conv = await _conv(session_maker, conv_id)
                assert conv.title == "第一個問題"
                assert _naive(conv.updated_at) > OLD_TIME
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


async def test_chat_rejects_blank_message_t65_03(tmp_path, monkeypatch):
    engine, session_maker = await _setup(tmp_path, monkeypatch)
    _spy_stream.calls = []
    try:
        conv_id, key_id = await _seed(session_maker)
        with patch("app.api.chat.AsyncSessionLocal", side_effect=session_maker), \
             patch.object(LLMService, "stream_chat", new=_spy_stream):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                for blocks in ([{"type": "text", "text": "   \n "}], [{"type": "text", "text": ""}, {"type": "text", "text": " "}]):
                    r = await client.post(
                        f"/api/conversations/{conv_id}/chat",
                        json={"content_blocks": blocks, "api_key_id": key_id, "model": MODEL},
                    )
                    assert r.status_code == 422
                    assert r.json()["detail"]["error"]["code"] == "EMPTY_MESSAGE"
        assert _spy_stream.calls == []
        assert await _rows(session_maker, conv_id) == []
        assert (await _conv(session_maker, conv_id)).title == "新對話"
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


async def test_rerun_updates_conversation_time_t65_05(tmp_path, monkeypatch):
    engine, session_maker = await _setup(tmp_path, monkeypatch)
    _spy_stream.calls = []
    try:
        conv_id, key_id = await _seed(session_maker, title="重跑測試")
        with patch("app.api.chat.AsyncSessionLocal", side_effect=session_maker), \
             patch.object(LLMService, "stream_chat", new=_spy_stream):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                r1 = await client.post(
                    f"/api/conversations/{conv_id}/chat",
                    json={"content_blocks": [{"type": "text", "text": "問題"}], "api_key_id": key_id, "model": MODEL},
                )
                assert r1.status_code == 200
                await wait_running_finalizers()
                asst_id = next(m.id for m in await _rows(session_maker, conv_id) if m.role == "assistant")

                await _set_conv_time(session_maker, conv_id)
                r2 = await client.post(
                    f"/api/conversations/{conv_id}/messages/{asst_id}/rerun",
                    json={"model": MODEL, "api_key_id": key_id},
                )
                assert r2.status_code == 200, r2.text
                await wait_running_finalizers()
                assert _naive((await _conv(session_maker, conv_id)).updated_at) > OLD_TIME
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


# ---------------------------------------------------------------------------
# T-65-04
# ---------------------------------------------------------------------------
async def test_dedup_image_keeps_original_message_t65_04(tmp_path, monkeypatch):
    engine, session_maker = await _setup(tmp_path, monkeypatch)
    _spy_stream.calls = []
    try:
        conv_id, key_id = await _seed(session_maker, title="附圖去重")
        png = _image_bytes()
        with patch("app.api.chat.AsyncSessionLocal", side_effect=session_maker), \
             patch.object(LLMService, "stream_chat", new=_spy_stream):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                up1 = await client.post(
                    f"/api/conversations/{conv_id}/attachments", files={"file": ("a.png", png, "image/png")}
                )
                assert up1.status_code == 201
                img_id = up1.json()["id"]
                body = {
                    "content_blocks": [{"type": "text", "text": "看圖一"}, {"type": "image", "attachment_id": img_id}],
                    "api_key_id": key_id,
                    "model": MODEL,
                }
                assert (await client.post(f"/api/conversations/{conv_id}/chat", json=body)).status_code == 200
                await wait_running_finalizers()
                first_user_id = next(m.id for m in await _rows(session_maker, conv_id) if m.role == "user")

                # 同一張圖再加一次：後端去重回傳同一個附件（deduplicated=true）
                up2 = await client.post(
                    f"/api/conversations/{conv_id}/attachments", files={"file": ("a-copy.png", png, "image/png")}
                )
                assert up2.status_code == 200
                assert up2.json()["id"] == img_id and up2.json()["deduplicated"] is True

                body["content_blocks"][0]["text"] = "再看一次"
                assert (await client.post(f"/api/conversations/{conv_id}/chat", json=body)).status_code == 200
                await wait_running_finalizers()

        async with session_maker() as db:
            att = await db.get(Attachment, img_id)
            assert att is not None
            assert att.message_id == first_user_id  # 仍屬於第一次送出的訊息
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


# ---------------------------------------------------------------------------
# T-65-06 ~ T-65-08
# ---------------------------------------------------------------------------
async def test_input_validation_t65_06_to_08(tmp_path, monkeypatch):
    engine, session_maker = await _setup(tmp_path, monkeypatch)
    try:
        _conv_id, key_id = await _seed(session_maker, alias="金鑰甲")
        async with session_maker() as db:
            other = APIKey(
                alias="金鑰乙",
                provider="anthropic",
                encrypted_key=get_crypto_service().encrypt("sk-ant-d065-other-key-0000"),
                key_last4="0000",
                billing_mode="free",
            )
            db.add(other)
            await db.commit()
            await db.refresh(other)
            other_id = other.id

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            # T-65-06 對話標題
            r = await client.post("/api/conversations", json={"title": "長" * 300})
            assert r.status_code == 201
            assert len(r.json()["title"]) == 128
            r = await client.post("/api/conversations", json={"title": "   "})
            assert r.status_code == 201
            assert r.json()["title"] == "新對話"

            # T-65-07 金鑰改名撞名
            r = await client.patch(f"/api/keys/{other_id}", json={"alias": "金鑰甲"})
            assert r.status_code == 409
            r = await client.patch(f"/api/keys/{key_id}", json={"alias": "金鑰甲"})  # 改成自己原本的名字可以
            assert r.status_code == 200

            # T-65-08 模式與單價
            r = await client.post("/api/modes", json={"name": "   "})
            assert r.status_code == 400
            r = await client.post("/api/modes", json={"name": "我的模式", "default_api_key_id": 999999})
            assert r.status_code == 404
            r = await client.post("/api/modes", json={"name": "我的模式", "default_api_key_id": key_id})
            assert r.status_code == 201
            mode_id = r.json()["id"]
            r = await client.patch(f"/api/modes/{mode_id}", json={"default_api_key_id": 999999})
            assert r.status_code == 404
            r = await client.post("/api/modes", json={"name": "名" * 65})
            assert r.status_code == 422

            long_model = "lmstudio-community/" + "x" * 80 + "/model-Q4_K_M.gguf"
            assert len(long_model) > 64
            r = await client.put(
                f"/api/pricing/{long_model}",
                json={"provider": "custom", "input_price_per_m": 0, "output_price_per_m": 0},
            )
            assert r.status_code == 200, r.text
            assert r.json()["model"] == long_model
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()
