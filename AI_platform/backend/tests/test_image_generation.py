"""
第三階段模組 E：圖片生成（只接自架 OpenAI 相容生圖伺服器）與圖片庫（D-049）

T-E-01 端點組成、回應解析（b64_json、data URL 前綴、只回網址）、雲端網址判斷
T-E-02 Live 請求格式（httpx.MockTransport，不連外）：欄位、金鑰標頭、HTTP 錯誤、回應過大
T-E-03 Mock 端到端：寫入提示詞與回覆、附件 source=generated＋prompt、實檔可讀、usage_logs 一筆、圖片庫列出
T-E-04 檢查不通過（空白／過長提示詞、尺寸、雲端網址或金鑰、沒有網址、對話忙碌）：不寫訊息、不呼叫、不記用量
T-E-05 上游失敗：不重試、回覆記 failed 與錯誤、usage_logs 記 failed、不留檔
T-E-06 伺服器回傳的不是圖片：IMAGE_GEN_BAD_RESPONSE、不留檔
T-E-07 前端中止（斷線）：取消請求、回覆記 aborted、usage_logs 記 aborted
T-E-08 刪除對話一併刪除生成的圖片（PO 同意，D-045 第 6 點）
T-E-09 生圖的訊息不能重跑、重新生成、編輯
T-E-10 圖片庫依來源與對話篩選，還沒送出的暫存圖片不列入
"""

import asyncio
import base64
import datetime
import io
import json
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from PIL import Image
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from starlette.requests import Request

from app.core.config import settings
from app.services import active_turns
from app.core.crypto import get_crypto_service
from app.core.database import Base, get_db
from app.main import app
from app.models.api_keys import APIKey
from app.models.attachments import Attachment
from app.models.conversations import Conversation
from app.models.messages import Message
from app.models.usage_logs import UsageLog
from app.services.fake_provider import FakeProviderError
from app.services.image_generation import (
    ImageGenBadResponse,
    ImageGenUpstreamError,
    decode_image_payload,
    images_endpoint,
    is_cloud_base_url,
    request_openai_compatible_image,
)
from app.services.llm import LLMService

MODEL = "sd-turbo"
BASE_URL = "http://127.0.0.1:7860/v1"


def _png_bytes(w=32, h=32) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (10, 20, 30)).save(buf, format="PNG")
    return buf.getvalue()


async def _setup(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(settings, "STORAGE_DIR", str(tmp_path / "storage"))
    db_file = tmp_path / "image_gen_test.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file.as_posix()}", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_maker = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async def override_get_db():
        async with session_maker() as s:
            yield s

    app.dependency_overrides[get_db] = override_get_db
    return engine, session_maker


async def _new_conv(session_maker, title="新對話") -> int:
    async with session_maker() as db:
        conv = Conversation(title=title)
        db.add(conv)
        await db.commit()
        await db.refresh(conv)
        return conv.id


async def _gemini_key(session_maker) -> int:
    async with session_maker() as db:
        key = APIKey(
            alias="Gemini-生圖測試",
            provider="gemini",
            encrypted_key=get_crypto_service().encrypt("AIzaImageGenKey123456"),
            key_last4="3456",
            billing_mode="free",
        )
        db.add(key)
        await db.commit()
        await db.refresh(key)
        return key.id


def _gen_url(conv_id):
    return f"/api/conversations/{conv_id}/images/generate"


def _body(**kw):
    body = {"prompt": "一隻在月光下的白色小貓", "model": MODEL, "base_url": BASE_URL, "size": "256x256"}
    body.update(kw)
    return body


async def _rows(session_maker, model):
    async with session_maker() as db:
        return (await db.execute(select(model).order_by(model.id))).scalars().all()


def _storage_files(tmp_path: Path):
    root = tmp_path / "storage" / "uploads"
    if not root.exists():
        return []
    return [p for p in root.rglob("*") if p.is_file()]


def test_endpoint_and_payload_parsing_te_01():
    assert images_endpoint("http://127.0.0.1:7860/v1") == "http://127.0.0.1:7860/v1/images/generations"
    assert images_endpoint("http://127.0.0.1:7860/v1/") == "http://127.0.0.1:7860/v1/images/generations"
    assert images_endpoint("http://127.0.0.1:7860") == "http://127.0.0.1:7860/v1/images/generations"
    assert images_endpoint("http://192.168.1.5:8080/api/v1") == "http://192.168.1.5:8080/api/v1/images/generations"

    png = _png_bytes()
    b64 = base64.b64encode(png).decode("ascii")
    assert decode_image_payload({"data": [{"b64_json": b64}]}) == png
    assert decode_image_payload({"data": [{"b64_json": "data:image/png;base64," + b64}]}) == png
    with pytest.raises(ImageGenBadResponse, match="網址"):
        decode_image_payload({"data": [{"url": "http://example.invalid/a.png"}]})
    with pytest.raises(ImageGenBadResponse):
        decode_image_payload({"data": []})
    with pytest.raises(ImageGenBadResponse):
        decode_image_payload("not a dict")

    assert is_cloud_base_url("https://generativelanguage.googleapis.com/v1beta")
    assert is_cloud_base_url("https://api.anthropic.com")
    assert not is_cloud_base_url(BASE_URL)


@pytest.mark.asyncio
async def test_live_request_format_with_mock_transport_te_02(monkeypatch):
    png = _png_bytes()
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"created": 1, "data": [{"b64_json": base64.b64encode(png).decode()}]})

    raw = await request_openai_compatible_image(
        BASE_URL, MODEL, "貓", "512x512", "local-no-key", 5, transport=httpx.MockTransport(handler)
    )
    assert raw == png
    req = seen[0]
    assert str(req.url) == "http://127.0.0.1:7860/v1/images/generations"
    assert json.loads(req.content) == {
        "model": MODEL, "prompt": "貓", "n": 1, "size": "512x512", "response_format": "b64_json"
    }
    assert "authorization" not in req.headers  # 沒有金鑰就不送

    # 有金鑰時只放在這次請求的標頭（#1）
    await request_openai_compatible_image(
        BASE_URL, MODEL, "貓", "512x512", "sk-local-secret-1234", 5, transport=httpx.MockTransport(handler)
    )
    assert seen[1].headers["authorization"] == "Bearer sk-local-secret-1234"

    # HTTP 錯誤 → ImageGenUpstreamError（帶狀態碼給錯誤分類）
    def failing(request):
        return httpx.Response(503, text="model is loading")

    with pytest.raises(ImageGenUpstreamError) as exc_info:
        await request_openai_compatible_image(BASE_URL, MODEL, "貓", "512x512", "", 5, transport=httpx.MockTransport(failing))
    assert exc_info.value.status_code == 503 and "model is loading" in str(exc_info.value)

    # 回應超過上限 → 不再讀下去
    monkeypatch.setattr(settings, "MAX_IMAGE_MB", 1)

    def huge(request):
        return httpx.Response(200, content=b"x" * (3 * 1024 * 1024))

    with pytest.raises(ImageGenBadResponse, match="上限"):
        await request_openai_compatible_image(BASE_URL, MODEL, "貓", "512x512", "", 5, transport=httpx.MockTransport(huge))


@pytest.mark.asyncio
async def test_mock_end_to_end_te_03(tmp_path, monkeypatch):
    engine, session_maker = await _setup(tmp_path, monkeypatch)
    try:
        conv_id = await _new_conv(session_maker)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            r = await client.post(_gen_url(conv_id), json=_body())
            assert r.status_code == 200, r.text
            body = r.json()
            assert body["width"] == 256 and body["height"] == 256 and body["mime_type"] == "image/png"
            assert body["filename"].startswith("生成圖片-") and body["filename"].endswith(".png")

            msgs = (await client.get(f"/api/conversations/{conv_id}/messages")).json()
            assert [m["role"] for m in msgs] == ["user", "assistant"]
            user, asst = msgs
            assert user["content_blocks"] == [{"type": "text", "text": "一隻在月光下的白色小貓"}]
            assert user["metadata"]["image_generation"]["size"] == "256x256"
            assert asst["status"] == "completed" and asst["model"] == MODEL
            # 回覆只存附件編號與檔名（#7）
            assert asst["content_blocks"] == [
                {"type": "image", "attachment_id": body["attachment_id"], "mime_type": "image/png", "filename": body["filename"]}
            ]
            assert asst["metadata"]["image_generation"] == {"size": "256x256", "width": 256, "height": 256}
            assert "b64" not in json.dumps(asst["metadata"])

            # 原圖可以從既有的端點讀到
            content = await client.get(f"/api/attachments/{body['attachment_id']}/content")
            assert content.status_code == 200 and content.content.startswith(b"\x89PNG")

            # 圖片庫列出這張，含提示詞與對話名稱（新對話自動以提示詞命名）
            gallery = (await client.get("/api/images")).json()
            assert gallery["total"] == 1
            item = gallery["items"][0]
            assert item["attachment_id"] == body["attachment_id"] and item["source"] == "generated"
            assert item["prompt"] == "一隻在月光下的白色小貓"
            assert item["conversation_title"] == "一隻在月光下的白色小貓"

        atts = await _rows(session_maker, Attachment)
        assert len(atts) == 1
        att = atts[0]
        assert att.source == "generated" and att.prompt == "一隻在月光下的白色小貓"
        assert att.message_id == body["assistant_message_id"] and att.attachment_type == "image"
        assert att.storage_relpath.startswith(f"uploads/{conv_id}/") and "生成" not in att.storage_relpath
        assert len(_storage_files(tmp_path)) == 1

        usage = await _rows(session_maker, UsageLog)
        assert len(usage) == 1
        assert usage[0].status == "success" and usage[0].model == MODEL and usage[0].api_key_id is None
        assert usage[0].is_estimated is True and usage[0].output_tokens == 0
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_validation_rejects_without_side_effects_te_04(tmp_path, monkeypatch):
    engine, session_maker = await _setup(tmp_path, monkeypatch)
    try:
        conv_id = await _new_conv(session_maker)
        key_id = await _gemini_key(session_maker)
        calls = []

        async def spy(self, **kwargs):
            calls.append(kwargs)
            return _png_bytes()

        with patch.object(LLMService, "generate_image", new=spy):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                cases = [
                    (_body(prompt="   "), 422, "IMAGE_PROMPT_EMPTY"),
                    (_body(prompt="貓" * (settings.IMAGE_GEN_MAX_PROMPT_CHARS + 1)), 422, "IMAGE_PROMPT_TOO_LONG"),
                    (_body(size="999x999"), 422, "IMAGE_SIZE_INVALID"),
                    (_body(base_url="https://generativelanguage.googleapis.com/v1beta"), 422, "IMAGE_GEN_SELF_HOSTED_ONLY"),
                    ({**_body(base_url=None), "api_key_id": key_id}, 422, "IMAGE_GEN_SELF_HOSTED_ONLY"),
                    (_body(base_url=None), 409, "KEY_UNUSABLE"),
                ]
                for payload, status, code in cases:
                    r = await client.post(_gen_url(conv_id), json=payload)
                    assert r.status_code == status, (payload, r.text)
                    assert r.json()["detail"]["error"]["code"] == code

                assert (await client.post(_gen_url(99999), json=_body())).status_code == 404

                # 對話還在產生回覆 → 409（D-055：看記憶體登記）
                async with session_maker() as db:
                    busy_row = Message(conversation_id=conv_id, role="assistant", status="streaming", content_blocks=[])
                    db.add(busy_row)
                    await db.commit()
                    busy_row_id = busy_row.id
                active_turns.mark_streaming(conv_id, busy_row_id)
                r_busy = await client.post(_gen_url(conv_id), json=_body())
                assert r_busy.status_code == 409 and r_busy.json()["detail"]["error"]["code"] == "CONVERSATION_BUSY"

        assert calls == []
        assert len(await _rows(session_maker, Message)) == 1  # 只有手動放的那則
        assert await _rows(session_maker, UsageLog) == []
        assert await _rows(session_maker, Attachment) == []
        assert "AIzaImageGenKey123456" not in r_busy.text
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_upstream_failure_not_retried_te_05(tmp_path, monkeypatch):
    engine, session_maker = await _setup(tmp_path, monkeypatch)
    try:
        conv_id = await _new_conv(session_maker)
        calls = []

        async def failing(self, **kwargs):
            calls.append(kwargs)
            raise FakeProviderError("Resource has been exhausted", status_code=429, error_code="RATE_LIMITED", retry_after=15)

        with patch.object(LLMService, "generate_image", new=failing):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                r = await client.post(_gen_url(conv_id), json=_body())
                msgs = (await client.get(f"/api/conversations/{conv_id}/messages")).json()
        assert r.status_code == 429
        err = r.json()["detail"]["error"]
        assert err["code"] == "RATE_LIMITED" and err["retry_after_seconds"] == 15
        assert err["details"]["assistant_message_id"] == msgs[1]["id"]
        assert len(calls) == 1  # 不重試

        assert msgs[1]["status"] == "failed" and msgs[1]["content_blocks"] == []
        assert msgs[1]["metadata"]["error"]["code"] == "RATE_LIMITED"

        usage = await _rows(session_maker, UsageLog)
        assert len(usage) == 1 and usage[0].status == "failed" and usage[0].http_status == 429
        assert await _rows(session_maker, Attachment) == []
        assert _storage_files(tmp_path) == []
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_bad_image_response_te_06(tmp_path, monkeypatch):
    engine, session_maker = await _setup(tmp_path, monkeypatch)
    try:
        conv_id = await _new_conv(session_maker)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            r = await client.post(_gen_url(conv_id), json=_body(scenario="bad_image"))
            msgs = (await client.get(f"/api/conversations/{conv_id}/messages")).json()
        assert r.status_code == 502
        assert r.json()["detail"]["error"]["code"] == "IMAGE_GEN_BAD_RESPONSE"
        assert msgs[1]["status"] == "failed"
        assert await _rows(session_maker, Attachment) == []
        assert _storage_files(tmp_path) == []  # 暫存檔也清掉
        usage = await _rows(session_maker, UsageLog)
        assert usage[0].status == "failed" and usage[0].error_code == "IMAGE_GEN_BAD_RESPONSE"
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_client_abort_cancels_request_te_07(tmp_path, monkeypatch):
    engine, session_maker = await _setup(tmp_path, monkeypatch)
    try:
        conv_id = await _new_conv(session_maker)
        state = {"cancelled": False}

        async def hanging(self, **kwargs):
            try:
                await asyncio.sleep(30)
            except asyncio.CancelledError:
                state["cancelled"] = True
                raise
            return _png_bytes()

        checks = {"n": 0}

        async def fake_is_disconnected(self):
            checks["n"] += 1
            return checks["n"] >= 2

        with patch.object(LLMService, "generate_image", new=hanging), \
             patch.object(Request, "is_disconnected", new=fake_is_disconnected):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                r = await asyncio.wait_for(client.post(_gen_url(conv_id), json=_body()), timeout=5)
        assert r.status_code == 499
        assert state["cancelled"] is True

        msgs = await _rows(session_maker, Message)
        assert msgs[-1].role == "assistant" and msgs[-1].status == "aborted"
        usage = await _rows(session_maker, UsageLog)
        assert len(usage) == 1 and usage[0].status == "aborted" and usage[0].http_status == 499
        assert await _rows(session_maker, Attachment) == []
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_delete_conversation_removes_generated_images_te_08(tmp_path, monkeypatch):
    engine, session_maker = await _setup(tmp_path, monkeypatch)
    try:
        conv_id = await _new_conv(session_maker)
        keep_conv = await _new_conv(session_maker, title="保留的對話")
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            assert (await client.post(_gen_url(conv_id), json=_body())).status_code == 200
            assert (await client.post(_gen_url(keep_conv), json=_body(prompt="山"))).status_code == 200
            assert len(_storage_files(tmp_path)) == 2

            assert (await client.delete(f"/api/conversations/{conv_id}")).status_code == 204
            gallery = (await client.get("/api/images")).json()
        assert gallery["total"] == 1 and gallery["items"][0]["conversation_id"] == keep_conv
        atts = await _rows(session_maker, Attachment)
        assert [a.conversation_id for a in atts] == [keep_conv]
        files = _storage_files(tmp_path)
        assert len(files) == 1 and f"uploads/{keep_conv}/" in files[0].as_posix()
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_image_generation_messages_cannot_rerun_or_edit_te_09(tmp_path, monkeypatch):
    engine, session_maker = await _setup(tmp_path, monkeypatch)
    try:
        conv_id = await _new_conv(session_maker)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            body = (await client.post(_gen_url(conv_id), json=_body())).json()
            base = f"/api/conversations/{conv_id}/messages"
            run_body = {"model": MODEL, "base_url": BASE_URL}
            r_rerun = await client.post(f"{base}/{body['assistant_message_id']}/rerun", json=run_body)
            r_regen = await client.post(f"{base}/{body['assistant_message_id']}/regenerate", json=run_body)
            r_edit = await client.post(f"{base}/{body['user_message_id']}/edit", json={"text": "改成狗", **run_body})
        assert r_rerun.status_code == 422 and r_rerun.json()["detail"]["error"]["code"] == "RERUN_NOT_SUPPORTED"
        assert r_regen.status_code == 422 and r_regen.json()["detail"]["error"]["code"] == "RERUN_NOT_SUPPORTED"
        assert r_edit.status_code == 422 and r_edit.json()["detail"]["error"]["code"] == "EDIT_NOT_SUPPORTED"
        assert len(await _rows(session_maker, Message)) == 2
        assert len(await _rows(session_maker, UsageLog)) == 1
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_gallery_filters_te_10(tmp_path, monkeypatch):
    engine, session_maker = await _setup(tmp_path, monkeypatch)
    try:
        conv_a = await _new_conv(session_maker, title="A")
        conv_b = await _new_conv(session_maker, title="B")
        now = datetime.datetime.now(datetime.timezone.utc)
        async with session_maker() as db:
            sent = Message(conversation_id=conv_b, role="user", status="completed", content_blocks=[], created_at=now)
            db.add(sent)
            await db.flush()
            # 已送出的上傳圖片、還沒送出的暫存圖片（message_id 為空）
            db.add_all([
                Attachment(conversation_id=conv_b, message_id=sent.id, attachment_type="image", original_filename="截圖.png",
                           mime_type="image/png", file_size_bytes=10, storage_relpath=f"uploads/{conv_b}/a.png"),
                Attachment(conversation_id=conv_b, message_id=None, attachment_type="image", original_filename="草稿.png",
                           mime_type="image/png", file_size_bytes=10, storage_relpath=f"uploads/{conv_b}/b.png"),
                Attachment(conversation_id=conv_b, message_id=sent.id, attachment_type="pdf", original_filename="文件.pdf",
                           mime_type="application/pdf", file_size_bytes=10, storage_relpath=f"uploads/{conv_b}/c.pdf"),
            ])
            await db.commit()

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            assert (await client.post(_gen_url(conv_a), json=_body(prompt="海"))).status_code == 200
            assert (await client.post(_gen_url(conv_b), json=_body(prompt="森林"))).status_code == 200

            gen = (await client.get("/api/images")).json()
            assert gen["total"] == 2 and [i["prompt"] for i in gen["items"]] == ["森林", "海"]  # 新的在前

            uploads = (await client.get("/api/images", params={"source": "upload"})).json()
            assert [i["filename"] for i in uploads["items"]] == ["截圖.png"]
            assert uploads["items"][0]["prompt"] is None

            all_b = (await client.get("/api/images", params={"source": "all", "conversation_id": conv_b})).json()
            assert all_b["total"] == 2 and {i["source"] for i in all_b["items"]} == {"generated", "upload"}

            paged = (await client.get("/api/images", params={"limit": 1, "offset": 1})).json()
            assert paged["total"] == 2 and [i["prompt"] for i in paged["items"]] == ["海"]

            assert (await client.get("/api/images", params={"source": "bad"})).status_code == 422
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()
