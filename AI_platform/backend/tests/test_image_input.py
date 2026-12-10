"""
第三階段第二批模組 D：圖片輸入（P3-20 ~ P3-22，D-045 / D-046）

T-P3-30 圖片上傳驗證（副檔名、Content-Type、檔頭、大小、像素、壞檔、去重、不留檔）
T-P3-31 圖片原檔端點與 PDF 端點分流
T-P3-32 看圖能力查詢與自架模型勾選
T-P3-33 送出時只傳本次圖片，歷史圖片換成文字佔位，DB 不存 Base64
T-P3-34 張數上限、跨對話附件、模型不支援看圖：422 且不建訊息、不呼叫模型
T-P3-35 超過長邊上限自動縮小；log 不含 Base64
T-P3-36 Mock 端到端：FakeProvider 收到圖片
"""

import base64
import datetime
import io
import json
import logging
from pathlib import Path
from unittest.mock import patch

import pytest
from httpx import ASGITransport, AsyncClient
from PIL import Image
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.core.crypto import get_crypto_service
from app.core.database import Base, get_db
from app.main import app
from app.models.api_keys import APIKey
from app.models.attachments import Attachment
from app.models.conversations import Conversation
from app.models.messages import Message
from app.normalizer.message_normalizer import MessageNormalizer
from app.services.llm import LLMService

VISION_MODEL = "gemini-3.5-flash-lite"  # model_registry.json：supports_vision=true
NO_VISION_MODEL = "gemini-decision-1"  # model_registry.json：supports_vision=false（D-061：Gemma 4 改為可看圖）
LOCAL_URL = "http://127.0.0.1:1234/v1"
LOCAL_MODEL = "google/gemma-4-e2b"


def _image_bytes(fmt: str = "PNG", size=(32, 24), color=(10, 120, 200)) -> bytes:
    buf = io.BytesIO()
    mode = "RGBA" if fmt == "PNG" else "RGB"
    Image.new(mode, size, color + ((255,) if mode == "RGBA" else ())).save(buf, format=fmt)
    return buf.getvalue()


async def _setup(tmp_path: Path, monkeypatch):
    storage_root = tmp_path / "storage"
    monkeypatch.setattr(settings, "STORAGE_DIR", str(storage_root))

    db_file = tmp_path / "image_input_test.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file.as_posix()}", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_maker = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async def override_get_db():
        async with session_maker() as s:
            yield s

    app.dependency_overrides[get_db] = override_get_db
    return engine, session_maker, storage_root


async def _seed_conv_and_key(session_maker, title: str = "圖片測試"):
    async with session_maker() as db:
        key = APIKey(
            alias=f"Gemini-{title}",
            provider="gemini",
            encrypted_key=get_crypto_service().encrypt("AIzaImageInputKey123456"),
            key_last4="3456",
            billing_mode="free",
        )
        conv = Conversation(title=title)
        db.add_all([key, conv])
        await db.commit()
        await db.refresh(key)
        await db.refresh(conv)
        return conv.id, key.id


async def _upload(client, conv_id, name, data, content_type):
    return await client.post(
        f"/api/conversations/{conv_id}/attachments",
        files={"file": (name, data, content_type)},
    )


def _uploaded_files(storage_root: Path, conv_id: int):
    d = storage_root / "uploads" / str(conv_id)
    return sorted(p.name for p in d.iterdir()) if d.exists() else []


@pytest.mark.asyncio
async def test_image_upload_validation_tp3_30(tmp_path, monkeypatch):
    engine, session_maker, storage_root = await _setup(tmp_path, monkeypatch)
    try:
        conv_id, _ = await _seed_conv_and_key(session_maker)
        png = _image_bytes("PNG")
        jpg = _image_bytes("JPEG")
        webp = _image_bytes("WEBP")

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            # 1) 三種格式都可以上傳，回傳寬高，不回傳伺服器路徑
            for name, data, ctype in (("a.png", png, "image/png"), ("b.jpg", jpg, "image/jpeg"), ("c.webp", webp, "image/webp")):
                r = await _upload(client, conv_id, name, data, ctype)
                assert r.status_code == 201, r.text
                body = r.json()
                assert body["attachment_type"] == "image"
                assert body["image"] == {"width": 32, "height": 24}
                assert body["analysis"] is None
                assert "storage_relpath" not in body and "uploads/" not in r.text

            # 2) 同一張圖重傳 → 去重（200），不多存一份檔案
            before = _uploaded_files(storage_root, conv_id)
            r_dup = await _upload(client, conv_id, "a-copy.png", png, "image/png")
            assert r_dup.status_code == 200 and r_dup.json()["deduplicated"] is True
            assert _uploaded_files(storage_root, conv_id) == before

            # 3) Content-Type 與副檔名不符
            r_ct = await _upload(client, conv_id, "x.png", png, "image/jpeg")
            assert r_ct.status_code == 415
            assert r_ct.json()["detail"]["error"]["code"] == "ATTACHMENT_TYPE_UNSUPPORTED"

            # 4) 檔頭與副檔名不符（png 內容取名 .jpg）
            r_mis = await _upload(client, conv_id, "fake.jpg", png, "image/jpeg")
            assert r_mis.status_code == 415

            # 5) 改副檔名的執行檔、空檔
            r_exe = await _upload(client, conv_id, "evil.png", b"MZ\x90\x00" + b"\x00" * 64, "image/png")
            assert r_exe.status_code == 415
            r_empty = await _upload(client, conv_id, "empty.png", b"", "image/png")
            assert r_empty.status_code == 415

            # 6) 檔頭正確但內容損毀 → 422 IMAGE_UNREADABLE
            r_bad = await _upload(client, conv_id, "broken.png", b"\x89PNG\r\n\x1a\n" + b"0" * 200, "image/png")
            assert r_bad.status_code == 422
            assert r_bad.json()["detail"]["error"]["code"] == "IMAGE_UNREADABLE"

            # 7) 像素數超過上限 → 422 IMAGE_TOO_MANY_PIXELS
            monkeypatch.setattr(settings, "MAX_IMAGE_PIXELS", 100)
            r_px = await _upload(client, conv_id, "wide.png", _image_bytes("PNG", size=(20, 20), color=(1, 2, 3)), "image/png")
            assert r_px.status_code == 422
            assert r_px.json()["detail"]["error"]["code"] == "IMAGE_TOO_MANY_PIXELS"
            monkeypatch.setattr(settings, "MAX_IMAGE_PIXELS", 40_000_000)

            # 8) 超過大小上限（邊讀邊檢查）→ 413
            monkeypatch.setattr(settings, "MAX_IMAGE_MB", 1)
            big = b"\x89PNG\r\n\x1a\n" + b"0" * (1024 * 1024 + 10)
            r_big = await _upload(client, conv_id, "big.png", big, "image/png")
            assert r_big.status_code == 413
            assert r_big.json()["detail"]["error"]["code"] == "ATTACHMENT_TOO_LARGE"

            # 9) 不支援的格式
            r_gif = await _upload(client, conv_id, "a.gif", b"GIF89a" + b"\x00" * 20, "image/gif")
            assert r_gif.status_code == 415

        # 失敗的上傳不留下任何檔案（只剩三張成功的圖）
        assert len(_uploaded_files(storage_root, conv_id)) == 3
        assert not any(n.startswith(".tmp_") for n in _uploaded_files(storage_root, conv_id))
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_image_content_endpoint_and_pdf_routes_tp3_31(tmp_path, monkeypatch):
    engine, session_maker, storage_root = await _setup(tmp_path, monkeypatch)
    try:
        conv_id, key_id = await _seed_conv_and_key(session_maker)
        png = _image_bytes("PNG")
        async with session_maker() as db:
            pdf_att = Attachment(
                conversation_id=conv_id,
                attachment_type="pdf",
                original_filename="doc.pdf",
                mime_type="application/pdf",
                file_size_bytes=10,
                storage_relpath=f"uploads/{conv_id}/deadbeef.pdf",
            )
            db.add(pdf_att)
            await db.commit()
            await db.refresh(pdf_att)
            pdf_id = pdf_att.id

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            img_id = (await _upload(client, conv_id, "shot.png", png, "image/png")).json()["id"]

            r = await client.get(f"/api/attachments/{img_id}/content")
            assert r.status_code == 200
            assert r.headers["content-type"].startswith("image/png")
            assert r.content == png

            # PDF 原文不經此端點外流
            r_pdf = await client.get(f"/api/attachments/{pdf_id}/content")
            assert r_pdf.status_code == 404

            # 圖片不能走 PDF 預估
            r_est = await client.post(
                f"/api/attachments/{img_id}/estimate",
                json={"api_key_id": key_id, "model": VISION_MODEL, "action_id": "summary"},
            )
            assert r_est.status_code == 422
            assert r_est.json()["detail"]["error"]["code"] == "ATTACHMENT_NOT_PDF"

            # 列表會帶寬高
            items = (await client.get(f"/api/conversations/{conv_id}/attachments")).json()
            img_item = next(i for i in items if i["id"] == img_id)
            assert img_item["image"] == {"width": 32, "height": 24}

            # 刪除後實檔一併移除
            assert (await client.delete(f"/api/attachments/{img_id}")).status_code == 204
            assert _uploaded_files(storage_root, conv_id) == []
            assert (await client.get(f"/api/attachments/{img_id}/content")).status_code == 404
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_vision_check_and_self_hosted_flag_tp3_32(tmp_path, monkeypatch):
    engine, session_maker, storage_root = await _setup(tmp_path, monkeypatch)
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            r1 = (await client.get("/api/vision-models/check", params={"model": VISION_MODEL})).json()
            assert r1["supports_vision"] is True and r1["source"] == "registry" and r1["custom_endpoint"] is False

            r2 = (await client.get("/api/vision-models/check", params={"model": NO_VISION_MODEL})).json()
            assert r2["supports_vision"] is False and r2["source"] == "registry"

            # 自架模型：預設不支援
            r3 = (await client.get("/api/vision-models/check", params={"model": LOCAL_MODEL, "base_url": LOCAL_URL})).json()
            assert r3 == {"model": LOCAL_MODEL, "supports_vision": False, "source": "user", "custom_endpoint": True}

            # 勾選後支援；設定存在 STORAGE_DIR/settings
            r4 = await client.put(
                "/api/vision-models",
                json={"model": LOCAL_MODEL, "base_url": LOCAL_URL, "supports_vision": True},
            )
            assert r4.status_code == 200 and r4.json()["supports_vision"] is True
            assert (storage_root / "settings" / "vision_models.json").exists()
            r5 = (await client.get("/api/vision-models/check", params={"model": LOCAL_MODEL, "base_url": LOCAL_URL})).json()
            assert r5["supports_vision"] is True

            # 取消勾選
            await client.put("/api/vision-models", json={"model": LOCAL_MODEL, "base_url": LOCAL_URL, "supports_vision": False})
            r6 = (await client.get("/api/vision-models/check", params={"model": LOCAL_MODEL, "base_url": LOCAL_URL})).json()
            assert r6["supports_vision"] is False

            # 雲端模型不開放手動設定
            r7 = await client.put("/api/vision-models", json={"model": NO_VISION_MODEL, "supports_vision": True})
            assert r7.status_code == 422
            assert r7.json()["detail"]["error"]["code"] == "VISION_FLAG_CLOUD_MODEL"
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


def _spy():
    calls = []

    async def spy_stream_chat(self, model_name, messages, decrypted_api_key, base_url=None, scenario="normal", **kwargs):
        calls.append({"model": model_name, "messages": messages, "base_url": base_url})
        yield {"choices": [{"delta": {"content": "看到了"}}], "usage": None}
        yield {"choices": [], "usage": {"prompt_tokens": 80, "completion_tokens": 3}}

    return calls, spy_stream_chat


@pytest.mark.asyncio
async def test_chat_sends_only_current_images_tp3_33(tmp_path, monkeypatch):
    engine, session_maker, storage_root = await _setup(tmp_path, monkeypatch)
    try:
        conv_id, key_id = await _seed_conv_and_key(session_maker)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            old_id = (await _upload(client, conv_id, "舊截圖.png", _image_bytes("PNG", color=(1, 1, 1)), "image/png")).json()["id"]
            new_id = (await _upload(client, conv_id, "新截圖.jpg", _image_bytes("JPEG", color=(9, 9, 9)), "image/jpeg")).json()["id"]

        now = datetime.datetime.now(datetime.timezone.utc)
        async with session_maker() as db:
            db.add_all([
                Message(
                    conversation_id=conv_id,
                    role="user",
                    status="completed",
                    content_blocks=[
                        {"type": "text", "text": "第一張圖是什麼？"},
                        {"type": "image", "attachment_id": old_id, "mime_type": "image/png", "filename": "舊截圖.png"},
                    ],
                    model=VISION_MODEL,
                    created_at=now,
                ),
                Message(
                    conversation_id=conv_id,
                    role="assistant",
                    status="completed",
                    content_blocks=[{"type": "text", "text": "是一張黑色圖片。"}],
                    model=VISION_MODEL,
                    created_at=now,
                ),
            ])
            await db.commit()

        calls, spy = _spy()
        with patch("app.api.chat.AsyncSessionLocal", side_effect=session_maker), \
             patch.object(LLMService, "stream_chat", new=spy):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                resp = await client.post(
                    f"/api/conversations/{conv_id}/chat",
                    json={
                        "content_blocks": [
                            {"type": "text", "text": "那這張呢？"},
                            # 前端送錯的檔名與 mime 會被資料庫的值覆寫
                            {"type": "image", "attachment_id": new_id, "mime_type": "image/png", "filename": "亂填.png"},
                        ],
                        "api_key_id": key_id,
                        "model": VISION_MODEL,
                    },
                )
                assert resp.status_code == 200, resp.text
                assert "看到了" in resp.text

        assert len(calls) == 1
        sent = calls[0]["messages"]
        last = sent[-1]
        assert last["role"] == "user"
        assert isinstance(last["content"], list)
        texts = [p["text"] for p in last["content"] if p["type"] == "text"]
        images = [p for p in last["content"] if p["type"] == "image_url"]
        assert len(images) == 1
        assert images[0]["image_url"]["url"].startswith("data:image/jpeg;base64,")
        assert "那這張呢？" in texts[0] and "〔圖片：新截圖.jpg〕" in texts[0]

        # 歷史圖片只剩文字佔位，不重送
        history_text = "\n".join(m["content"] for m in sent[:-1] if isinstance(m["content"], str))
        assert "〔圖片：舊截圖.png〕" in history_text
        assert sum(1 for m in sent if isinstance(m["content"], list)) == 1

        async with session_maker() as db:
            user_msgs = (await db.execute(
                select(Message).where(Message.conversation_id == conv_id, Message.role == "user").order_by(Message.id)
            )).scalars().all()
            stored = user_msgs[-1].content_blocks
            img_block = next(b for b in stored if b["type"] == "image")
            assert img_block == {"type": "image", "attachment_id": new_id, "mime_type": "image/jpeg", "filename": "新截圖.jpg"}
            assert "base64" not in str(stored)
            att = await db.get(Attachment, new_id)
            assert att.message_id == user_msgs[-1].id
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_chat_rejects_invalid_images_without_calling_model_tp3_34(tmp_path, monkeypatch):
    engine, session_maker, storage_root = await _setup(tmp_path, monkeypatch)
    try:
        conv_id, key_id = await _seed_conv_and_key(session_maker, "甲")
        other_conv_id, _ = await _seed_conv_and_key(session_maker, "乙")
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            ids = []
            for i in range(5):
                r = await _upload(client, conv_id, f"p{i}.png", _image_bytes("PNG", color=(i, i, i)), "image/png")
                ids.append(r.json()["id"])
            other_id = (await _upload(client, other_conv_id, "other.png", _image_bytes("PNG", color=(77, 7, 7)), "image/png")).json()["id"]

        def img(i):
            return {"type": "image", "attachment_id": i}

        cases = [
            ({"content_blocks": [{"type": "text", "text": "五張"}] + [img(i) for i in ids], "api_key_id": key_id, "model": VISION_MODEL}, "TOO_MANY_IMAGES"),
            ({"content_blocks": [img(other_id)], "api_key_id": key_id, "model": VISION_MODEL}, "IMAGE_ATTACHMENT_INVALID"),
            ({"content_blocks": [img(999999)], "api_key_id": key_id, "model": VISION_MODEL}, "IMAGE_ATTACHMENT_INVALID"),
            ({"content_blocks": [img(ids[0]), img(ids[0])], "api_key_id": key_id, "model": VISION_MODEL}, "IMAGE_ATTACHMENT_INVALID"),
            ({"content_blocks": [img(ids[0])], "api_key_id": key_id, "model": NO_VISION_MODEL}, "MODEL_NO_VISION"),
            # 自架模型沒勾「支援看圖」
            ({"content_blocks": [img(ids[0])], "base_url": LOCAL_URL, "model": LOCAL_MODEL}, "MODEL_NO_VISION"),
        ]

        calls, spy = _spy()
        with patch("app.api.chat.AsyncSessionLocal", side_effect=session_maker), \
             patch.object(LLMService, "stream_chat", new=spy):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                for body, code in cases:
                    r = await client.post(f"/api/conversations/{conv_id}/chat", json=body)
                    assert r.status_code == 422, (code, r.text)
                    assert r.json()["detail"]["error"]["code"] == code

                # 勾選後，自架模型就可以送圖
                await client.put("/api/vision-models", json={"model": LOCAL_MODEL, "base_url": LOCAL_URL, "supports_vision": True})
                r_ok = await client.post(
                    f"/api/conversations/{conv_id}/chat",
                    json={"content_blocks": [img(ids[0])], "base_url": LOCAL_URL, "model": LOCAL_MODEL},
                )
                assert r_ok.status_code == 200, r_ok.text

        # 被拒絕的請求都沒有呼叫模型、沒有建立訊息；只有最後一次成功
        assert len(calls) == 1
        async with session_maker() as db:
            msgs = (await db.execute(select(Message).where(Message.conversation_id == conv_id))).scalars().all()
            assert len(msgs) == 2  # 成功那次的 user + assistant
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_large_image_downscaled_and_not_logged_tp3_35(tmp_path, monkeypatch, caplog):
    engine, session_maker, storage_root = await _setup(tmp_path, monkeypatch)
    try:
        conv_id, key_id = await _seed_conv_and_key(session_maker)
        monkeypatch.setattr(settings, "IMAGE_SEND_MAX_EDGE_PX", 200)
        big = _image_bytes("JPEG", size=(900, 300), color=(200, 50, 50))
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            img_id = (await _upload(client, conv_id, "big.jpg", big, "image/jpeg")).json()["id"]

        calls, spy = _spy()
        caplog.set_level(logging.DEBUG)
        with patch("app.api.chat.AsyncSessionLocal", side_effect=session_maker), \
             patch.object(LLMService, "stream_chat", new=spy):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                r = await client.post(
                    f"/api/conversations/{conv_id}/chat",
                    json={"content_blocks": [{"type": "text", "text": "縮圖"}, {"type": "image", "attachment_id": img_id}], "api_key_id": key_id, "model": VISION_MODEL},
                )
                assert r.status_code == 200, r.text

        url = next(p for p in calls[0]["messages"][-1]["content"] if p["type"] == "image_url")["image_url"]["url"]
        header, b64 = url.split(",", 1)
        with Image.open(io.BytesIO(base64.b64decode(b64))) as sent_img:
            assert max(sent_img.size) == 200
            assert sent_img.size == (200, 67)
        # 原檔不變
        stored = next((storage_root / "uploads" / str(conv_id)).glob("*.jpg"))
        with Image.open(stored) as orig:
            assert orig.size == (900, 300)
        # 本專案 log 不含圖片資料（LiteLLM 等第三方的 DEBUG log 不在此檢查範圍）
        app_logs = "\n".join(rec.getMessage() for rec in caplog.records if rec.name.startswith("app"))
        assert "base64" not in app_logs and b64[:40] not in app_logs
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_mock_end_to_end_fake_provider_receives_image_tp3_36(tmp_path, monkeypatch):
    engine, session_maker, storage_root = await _setup(tmp_path, monkeypatch)
    try:
        conv_id, key_id = await _seed_conv_and_key(session_maker)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            img_id = (await _upload(client, conv_id, "a.png", _image_bytes("PNG"), "image/png")).json()["id"]

        with patch("app.api.chat.AsyncSessionLocal", side_effect=session_maker):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                r = await client.post(
                    f"/api/conversations/{conv_id}/chat",
                    json={"content_blocks": [{"type": "text", "text": "描述"}, {"type": "image", "attachment_id": img_id}], "api_key_id": key_id, "model": VISION_MODEL},
                )
                assert r.status_code == 200, r.text
                # FakeProvider 以 4 字一段串流，先把 delta 事件串回完整回答
                full = "".join(
                    json.loads(line[len("data: "):]).get("text", "")
                    for block in r.text.split("\n\n")
                    if block.startswith("event: delta")
                    for line in block.splitlines()
                    if line.startswith("data: ")
                )
                assert full.startswith("[IMAGES_1]")
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


def test_normalizer_image_placeholder_tp3_36():
    out = MessageNormalizer.normalize([
        {
            "role": "user",
            "status": "completed",
            "content": [
                {"type": "text", "text": "看圖"},
                {"type": "image", "attachment_id": 3, "filename": "a\n〔b〕.png"},
                {"type": "image", "attachment_id": 4},
            ],
        }
    ])
    assert out == [{"role": "user", "content": "看圖\n〔圖片：a b.png〕\n〔圖片：image_4〕"}]
