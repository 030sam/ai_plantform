"""
D-048：換模型重跑、重新生成、編輯訊息、後續上下文選擇（全部 Mock，不呼叫真實 API）

T-48-1 重跑：用另一個模型回答同一個問題，只送「到那個問題為止」的歷史，不送原本的回答；結果掛在同一組
T-48-2 後續上下文：預設用原本那份；按「後續用這份」後改用選的那份；原本那份失敗時自動用成功的重跑
T-48-3 重跑限制：只能最新一輪、最多 4 份、PDF 回覆不能重跑、對話產生中不能重跑；被擋時不呼叫模型、不寫資料
T-48-4 重新生成：舊回答隱藏保留、新回答接手後續上下文、畫面清單不含舊的
T-48-5 編輯訊息：原本那則與之後的訊息全部隱藏保留，只送編輯前的歷史＋新文字；被擋時不隱藏任何訊息
T-48-6 圖片：重跑時原本問題的圖片一起重送，新模型不能看圖就 422
T-48-7 filter_context_rows 單元測試
"""

import datetime
import io
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from httpx import ASGITransport, AsyncClient
from PIL import Image
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.services import active_turns
from app.core.crypto import get_crypto_service
from app.core.database import Base, get_db
from app.main import app
from app.models.api_keys import APIKey
from app.models.conversations import Conversation
from app.models.messages import Message
from app.models.usage_logs import UsageLog
from app.services.answer_groups import filter_context_rows
from app.services.llm import LLMService

FLASH = "gemini-3.5-flash-lite"  # model_registry.json：supports_vision=true
OTHER = "gemini-decision-1"  # model_registry.json：supports_vision=false（D-061：Gemma 4 改為可看圖）


async def _setup(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(settings, "STORAGE_DIR", str(tmp_path / "storage"))
    db_file = tmp_path / "message_actions_test.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file.as_posix()}", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_maker = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async def override_get_db():
        async with session_maker() as s:
            yield s

    app.dependency_overrides[get_db] = override_get_db
    return engine, session_maker


async def _seed(session_maker, turns, title="重跑測試"):
    """turns：[(user_text, [(assistant_text, model, status, metadata)])]，回傳 conv_id、key_id、訊息 id 清單。"""
    now = datetime.datetime.now(datetime.timezone.utc)
    async with session_maker() as db:
        key = APIKey(
            alias=f"Gemini-{title}",
            provider="gemini",
            encrypted_key=get_crypto_service().encrypt("AIzaRerunTestKey1234567"),
            key_last4="4567",
            billing_mode="free",
        )
        conv = Conversation(title=title)
        db.add_all([key, conv])
        await db.commit()
        await db.refresh(key)
        await db.refresh(conv)
        ids = []
        for user_text, answers in turns:
            u = Message(conversation_id=conv.id, role="user", status="completed",
                        content_blocks=[{"type": "text", "text": user_text}], model=FLASH, created_at=now)
            db.add(u)
            await db.flush()
            ids.append(u.id)
            for text, model, status, meta in answers:
                a = Message(conversation_id=conv.id, role="assistant", status=status,
                            content_blocks=[{"type": "text", "text": text}], model=model,
                            metadata_=meta, created_at=now)
                db.add(a)
                await db.flush()
                ids.append(a.id)
        await db.commit()
        return conv.id, key.id, ids


def _spy():
    calls = []

    async def spy_stream_chat(self, model_name, messages, decrypted_api_key, base_url=None, scenario="normal", **kwargs):
        calls.append({"model": model_name, "messages": messages})
        yield {"choices": [{"delta": {"content": f"{model_name}的新回答"}}], "usage": None}
        yield {"choices": [], "usage": {"prompt_tokens": 50, "completion_tokens": 5}}

    return calls, spy_stream_chat


def _sent_text(call) -> str:
    return "\n".join(m["content"] if isinstance(m["content"], str) else json.dumps(m["content"], ensure_ascii=False)
                     for m in call["messages"])


async def _post(session_maker, spy, url, body):
    with patch("app.api.chat.AsyncSessionLocal", side_effect=session_maker), \
         patch.object(LLMService, "stream_chat", new=spy):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            return await client.post(url, json=body)


async def _get_messages(conv_id):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
        r = await client.get(f"/api/conversations/{conv_id}/messages")
        assert r.status_code == 200
        return r.json()


async def _rows(session_maker, conv_id):
    async with session_maker() as db:
        return (await db.execute(
            select(Message).where(Message.conversation_id == conv_id).order_by(Message.id)
        )).scalars().all()


@pytest.mark.asyncio
async def test_rerun_with_other_model_tp48_1(tmp_path, monkeypatch):
    engine, sm = await _setup(tmp_path, monkeypatch)
    try:
        conv_id, key_id, ids = await _seed(sm, [
            ("先前的問題", [("先前的回答", FLASH, "completed", None)]),
            ("問題一", [("回答一", FLASH, "completed", None)]),
        ])
        a1 = ids[3]
        calls, spy = _spy()
        r = await _post(sm, spy, f"/api/conversations/{conv_id}/messages/{a1}/rerun",
                        {"model": OTHER, "api_key_id": key_id})
        assert r.status_code == 200, r.text
        assert "event: meta" in r.text and f"{OTHER}的新回答" in r.text

        assert len(calls) == 1 and calls[0]["model"] == OTHER
        sent = calls[0]["messages"]
        assert sent[-1] == {"role": "user", "content": "問題一"}
        text = _sent_text(calls[0])
        assert "先前的回答" in text  # 更早的歷史照送
        assert "回答一" not in text  # 原本的回答不送，比較才公平

        rows = await _rows(sm, conv_id)
        new = rows[-1]
        assert new.role == "assistant" and new.model == OTHER and new.status == "completed"
        assert new.metadata_ == {"rerun_of": a1}
        assert new.content_blocks == [{"type": "text", "text": f"{OTHER}的新回答"}]
        assert len(rows) == 5  # 沒有新增使用者訊息

        meta_evt = next(line for line in r.text.splitlines() if line.startswith("data: ") and "assistant_message_id" in line)
        meta = json.loads(meta_evt[len("data: "):])
        assert meta == {"user_message_id": ids[2], "assistant_message_id": new.id}

        async with sm() as db:
            logs = (await db.execute(select(UsageLog))).scalars().all()
            assert [l.model for l in logs] == [OTHER]

        listed = await _get_messages(conv_id)
        assert [m["id"] for m in listed] == [m.id for m in rows]
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_context_answer_selection_tp48_2(tmp_path, monkeypatch):
    engine, sm = await _setup(tmp_path, monkeypatch)
    try:
        conv_id, key_id, ids = await _seed(sm, [("問題一", [("原本的回答", FLASH, "completed", None)])])
        a1 = ids[1]
        async with sm() as db:
            db.add(Message(conversation_id=conv_id, role="assistant", status="completed",
                           content_blocks=[{"type": "text", "text": "重跑的回答"}], model=OTHER,
                           metadata_={"rerun_of": a1}, created_at=datetime.datetime.now(datetime.timezone.utc)))
            await db.commit()
        rerun_id = (await _rows(sm, conv_id))[-1].id

        # 1. 預設：後續只接原本那份
        calls, spy = _spy()
        r = await _post(sm, spy, f"/api/conversations/{conv_id}/chat",
                        {"content_blocks": [{"type": "text", "text": "問題二"}], "api_key_id": key_id, "model": FLASH})
        assert r.status_code == 200, r.text
        text = _sent_text(calls[0])
        assert "原本的回答" in text and "重跑的回答" not in text

        # 2. 選重跑那份當後續上下文（同一輪：先把剛剛的第二輪隱藏，避免干擾）
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            r2 = await client.post(f"/api/conversations/{conv_id}/messages/{rerun_id}/use-as-context")
            assert r2.status_code == 200, r2.text
            assert r2.json() == {"root_id": a1, "context_answer_id": rerun_id}
        calls, spy = _spy()
        r = await _post(sm, spy, f"/api/conversations/{conv_id}/chat",
                        {"content_blocks": [{"type": "text", "text": "問題三"}], "api_key_id": key_id, "model": FLASH})
        assert r.status_code == 200, r.text
        text = _sent_text(calls[0])
        assert "重跑的回答" in text and "原本的回答" not in text
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_failed_original_falls_back_to_rerun_and_failed_not_selectable_tp48_2(tmp_path, monkeypatch):
    engine, sm = await _setup(tmp_path, monkeypatch)
    try:
        conv_id, key_id, ids = await _seed(sm, [("問題一", [("", FLASH, "failed", None)])])
        a1 = ids[1]
        async with sm() as db:
            db.add(Message(conversation_id=conv_id, role="assistant", status="completed",
                           content_blocks=[{"type": "text", "text": "重跑成功"}], model=OTHER,
                           metadata_={"rerun_of": a1}, created_at=datetime.datetime.now(datetime.timezone.utc)))
            await db.commit()
        calls, spy = _spy()
        r = await _post(sm, spy, f"/api/conversations/{conv_id}/chat",
                        {"content_blocks": [{"type": "text", "text": "問題二"}], "api_key_id": key_id, "model": FLASH})
        assert r.status_code == 200, r.text
        assert "重跑成功" in _sent_text(calls[0])

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            r2 = await client.post(f"/api/conversations/{conv_id}/messages/{a1}/use-as-context")
            assert r2.status_code == 422
            assert r2.json()["detail"]["error"]["code"] == "ANSWER_NOT_USABLE"
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_rerun_guards_do_not_call_model_tp48_3(tmp_path, monkeypatch):
    engine, sm = await _setup(tmp_path, monkeypatch)
    try:
        conv_id, key_id, ids = await _seed(sm, [
            ("問題一", [("回答一", FLASH, "completed", None)]),
            ("問題二", [("回答二", FLASH, "completed", None)]),
        ])
        a1, a2 = ids[1], ids[3]
        calls, spy = _spy()

        # 不是最新一輪
        r = await _post(sm, spy, f"/api/conversations/{conv_id}/messages/{a1}/rerun", {"model": OTHER, "api_key_id": key_id})
        assert r.status_code == 409 and r.json()["detail"]["error"]["code"] == "RERUN_NOT_LATEST"
        # 不是回覆
        r = await _post(sm, spy, f"/api/conversations/{conv_id}/messages/{ids[2]}/rerun", {"model": OTHER, "api_key_id": key_id})
        assert r.status_code == 404
        # 金鑰不存在
        r = await _post(sm, spy, f"/api/conversations/{conv_id}/messages/{a2}/rerun", {"model": OTHER, "api_key_id": 99999})
        assert r.status_code == 409 and r.json()["detail"]["error"]["code"] == "KEY_UNUSABLE"

        # 同一個模型也可以重跑；加到 4 份後擋下（失敗的不算）
        for _ in range(3):
            r = await _post(sm, spy, f"/api/conversations/{conv_id}/messages/{a2}/rerun", {"model": FLASH, "api_key_id": key_id})
            assert r.status_code == 200, r.text
        assert len(calls) == 3 and all(c["model"] == FLASH for c in calls)
        r = await _post(sm, spy, f"/api/conversations/{conv_id}/messages/{a2}/rerun", {"model": OTHER, "api_key_id": key_id})
        assert r.status_code == 409 and r.json()["detail"]["error"]["code"] == "RERUN_LIMIT"
        assert len(calls) == 3
        assert len(await _rows(sm, conv_id)) == 7

        # 對話還在產生回覆（D-055：看記憶體登記，不看資料庫 status）
        last = (await _rows(sm, conv_id))[-1]
        active_turns.mark_streaming(conv_id, last.id)
        r = await _post(sm, spy, f"/api/conversations/{conv_id}/messages/{a2}/regenerate", {"api_key_id": key_id})
        assert r.status_code == 409 and r.json()["detail"]["error"]["code"] == "CONVERSATION_BUSY"
        assert len(calls) == 3
        active_turns.mark_finished(last.id)
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_pdf_answer_cannot_rerun_or_edit_tp48_3(tmp_path, monkeypatch):
    engine, sm = await _setup(tmp_path, monkeypatch)
    try:
        now = datetime.datetime.now(datetime.timezone.utc)
        conv_id, key_id, _ = await _seed(sm, [])
        async with sm() as db:
            u = Message(conversation_id=conv_id, role="user", status="completed", model=FLASH, created_at=now,
                        content_blocks=[{"type": "file", "attachment_id": 1, "mime_type": "application/pdf", "filename": "a.pdf"},
                                        {"type": "text", "text": "摘要"}])
            db.add(u)
            await db.flush()
            a = Message(conversation_id=conv_id, role="assistant", status="completed", model=FLASH, created_at=now,
                        content_blocks=[{"type": "text", "text": "PDF 摘要"}], metadata_={"action_id": "summary"})
            db.add(a)
            await db.commit()
            uid, aid = u.id, a.id
        calls, spy = _spy()
        r = await _post(sm, spy, f"/api/conversations/{conv_id}/messages/{aid}/rerun", {"model": OTHER, "api_key_id": key_id})
        assert r.status_code == 422 and r.json()["detail"]["error"]["code"] == "RERUN_NOT_SUPPORTED"
        r = await _post(sm, spy, f"/api/conversations/{conv_id}/messages/{uid}/edit",
                        {"text": "改", "model": FLASH, "api_key_id": key_id})
        assert r.status_code == 422 and r.json()["detail"]["error"]["code"] == "EDIT_NOT_SUPPORTED"
        assert calls == []
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_regenerate_hides_old_answer_tp48_4(tmp_path, monkeypatch):
    engine, sm = await _setup(tmp_path, monkeypatch)
    try:
        conv_id, key_id, ids = await _seed(sm, [("問題一", [("舊的回答", OTHER, "completed", {"quick_replies": {"items": []}})])])
        a1 = ids[1]
        calls, spy = _spy()
        r = await _post(sm, spy, f"/api/conversations/{conv_id}/messages/{a1}/regenerate", {"api_key_id": key_id})
        assert r.status_code == 200, r.text
        assert calls[0]["model"] == OTHER  # 用原本那份的模型
        assert "舊的回答" not in _sent_text(calls[0])

        rows = await _rows(sm, conv_id)
        old, new = rows[1], rows[2]
        assert old.metadata_["hidden"]["action"] == "regenerate"
        assert old.metadata_["hidden"]["by_message_id"] == new.id
        assert old.metadata_["context_answer_id"] == new.id
        assert old.content_blocks == [{"type": "text", "text": "舊的回答"}]  # 保留在資料庫
        assert new.metadata_ == {"rerun_of": a1} and new.model == OTHER

        listed = await _get_messages(conv_id)
        assert [m["id"] for m in listed] == [ids[0], new.id]

        # 重新生成後的這份可以再重跑（仍算同一組），後續對話接新的這份
        r = await _post(sm, spy, f"/api/conversations/{conv_id}/messages/{new.id}/rerun", {"model": FLASH, "api_key_id": key_id})
        assert r.status_code == 200, r.text
        assert (await _rows(sm, conv_id))[-1].metadata_ == {"rerun_of": a1}
        listed = await _get_messages(conv_id)
        assert [(m["id"], m["is_context_answer"]) for m in listed[1:]] == [(new.id, True), (listed[-1]["id"], False)]
        assert listed[0]["is_context_answer"] is None
        calls.clear()
        r = await _post(sm, spy, f"/api/conversations/{conv_id}/chat",
                        {"content_blocks": [{"type": "text", "text": "問題二"}], "api_key_id": key_id, "model": FLASH})
        assert r.status_code == 200, r.text
        text = _sent_text(calls[0])
        assert f"{OTHER}的新回答" in text and "舊的回答" not in text and f"{FLASH}的新回答" not in text
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_edit_hides_following_messages_tp48_5(tmp_path, monkeypatch):
    engine, sm = await _setup(tmp_path, monkeypatch)
    try:
        conv_id, key_id, ids = await _seed(sm, [
            ("問題一", [("回答一", FLASH, "completed", None)]),
            ("問題二", [("回答二", FLASH, "completed", None), ("回答二重跑", OTHER, "completed", None)]),
            ("問題三", [("回答三", FLASH, "completed", None)]),
        ])
        q2 = ids[2]
        calls, spy = _spy()

        # 被擋（金鑰不存在）時不隱藏任何訊息
        r = await _post(sm, spy, f"/api/conversations/{conv_id}/messages/{q2}/edit",
                        {"text": "改過的問題二", "model": FLASH, "api_key_id": 99999})
        assert r.status_code == 409
        assert not any((m.metadata_ or {}).get("hidden") for m in await _rows(sm, conv_id))
        # 空白
        r = await _post(sm, spy, f"/api/conversations/{conv_id}/messages/{q2}/edit",
                        {"text": "   ", "model": FLASH, "api_key_id": key_id})
        assert r.status_code == 422 and r.json()["detail"]["error"]["code"] == "EDIT_EMPTY"
        assert calls == []

        r = await _post(sm, spy, f"/api/conversations/{conv_id}/messages/{q2}/edit",
                        {"text": "改過的問題二", "model": FLASH, "api_key_id": key_id})
        assert r.status_code == 200, r.text
        sent = calls[0]["messages"]
        assert sent[-1] == {"role": "user", "content": "改過的問題二"}
        text = _sent_text(calls[0])
        assert "回答一" in text
        for gone in ("問題二\n", "回答二", "問題三", "回答三"):
            assert gone not in text

        rows = await _rows(sm, conv_id)
        hidden = [m for m in rows if (m.metadata_ or {}).get("hidden")]
        assert [m.id for m in hidden] == ids[2:]
        assert all(m.metadata_["hidden"]["action"] == "edit" for m in hidden)
        new_user, new_asst = rows[-2], rows[-1]
        assert new_user.role == "user" and new_user.metadata_ == {"edited_from": q2}
        assert new_user.content_blocks == [{"type": "text", "text": "改過的問題二"}]
        assert hidden[0].content_blocks == [{"type": "text", "text": "問題二"}]  # 原文保留在資料庫
        assert new_asst.status == "completed" and new_asst.model == FLASH

        listed = await _get_messages(conv_id)
        assert [m["id"] for m in listed] == [ids[0], ids[1], new_user.id, new_asst.id]
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


def _image_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (32, 24), (10, 120, 200)).save(buf, format="PNG")
    return buf.getvalue()


@pytest.mark.asyncio
async def test_rerun_resends_question_images_tp48_6(tmp_path, monkeypatch):
    engine, sm = await _setup(tmp_path, monkeypatch)
    try:
        conv_id, key_id, _ = await _seed(sm, [])
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            up = await client.post(f"/api/conversations/{conv_id}/attachments",
                                   files={"file": ("圖.png", _image_bytes(), "image/png")})
            assert up.status_code in (200, 201), up.text
            att_id = up.json()["id"]
        calls, spy = _spy()
        r = await _post(sm, spy, f"/api/conversations/{conv_id}/chat", {
            "content_blocks": [{"type": "text", "text": "這是什麼？"}, {"type": "image", "attachment_id": att_id}],
            "api_key_id": key_id, "model": FLASH,
        })
        assert r.status_code == 200, r.text
        answer_id = (await _rows(sm, conv_id))[-1].id

        # 換成不能看圖的模型：422，不呼叫模型
        r = await _post(sm, spy, f"/api/conversations/{conv_id}/messages/{answer_id}/rerun", {"model": OTHER, "api_key_id": key_id})
        assert r.status_code == 422 and r.json()["detail"]["error"]["code"] == "MODEL_NO_VISION"
        assert len(calls) == 1

        # 同一個可看圖的模型：圖片一起重送
        r = await _post(sm, spy, f"/api/conversations/{conv_id}/messages/{answer_id}/rerun", {"model": FLASH, "api_key_id": key_id})
        assert r.status_code == 200, r.text
        last = calls[-1]["messages"][-1]
        assert isinstance(last["content"], list)
        assert any(p["type"] == "image_url" for p in last["content"])
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


def _m(id_, role, status="completed", text="x", meta=None):
    return SimpleNamespace(id=id_, role=role, status=status, content_blocks=[{"type": "text", "text": text}], metadata_=meta)


def test_filter_context_rows_tp48_7():
    rows = [
        _m(1, "user"),
        _m(2, "assistant", meta={"context_answer_id": 4}),
        _m(3, "assistant", meta={"rerun_of": 2}),
        _m(4, "assistant", meta={"rerun_of": 2}),
        _m(5, "user"),
        _m(6, "assistant", status="failed", text=""),
        _m(7, "assistant", meta={"rerun_of": 6}),
        _m(8, "user", meta={"hidden": {"action": "edit"}}),
    ]
    assert [m.id for m in filter_context_rows(rows)] == [1, 4, 5, 7]

    # 選的那份失敗或被隱藏 → 改用組長
    rows2 = [
        _m(1, "user"),
        _m(2, "assistant", meta={"context_answer_id": 3}),
        _m(3, "assistant", status="failed", text="", meta={"rerun_of": 2}),
    ]
    assert [m.id for m in filter_context_rows(rows2)] == [1, 2]

    # 組長被重新生成取代（隱藏）→ 用它記錄的 context_answer_id
    rows3 = [
        _m(1, "user"),
        _m(2, "assistant", meta={"hidden": {"action": "regenerate"}, "context_answer_id": 4}),
        _m(3, "assistant", meta={"rerun_of": 2}),
        _m(4, "assistant", meta={"rerun_of": 2}),
    ]
    assert [m.id for m in filter_context_rows(rows3)] == [1, 4]
