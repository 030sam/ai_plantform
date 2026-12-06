"""
D-054：生成完（或按停止）後，對話不能一直卡在「還在產生回覆」（CONVERSATION_BUSY）

T-F-01 前端中止／重新整理頁面：Starlette 在客戶端斷線時取消整個串流 task（ASGI 2.3，uvicorn 目前用的版本），
       回覆仍要寫成 aborted（不能停在 streaming）、上游串流要被關閉；之後在同一個對話「重新生成」不會回 409 CONVERSATION_BUSY
T-F-02 正常完成：送出 done 事件的當下，資料庫裡的回覆已經是 completed（前端收到 done 立刻重新載入訊息，不會讀到 streaming）
T-F-03 上游失敗：送出 error 事件的當下，資料庫裡的回覆已經是 failed
"""

import asyncio
import json
from pathlib import Path
from typing import Any, Dict, List, Optional
from unittest.mock import patch

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.core.crypto import get_crypto_service
from app.core.database import Base, get_db
from app.main import app
from app.models.api_keys import APIKey
from app.models.conversations import Conversation
from app.models.messages import Message
from app.services.fake_provider import FakeProviderError
from app.services.llm import LLMService
from app.services.stream_finalizer import wait_running_finalizers

MODEL = "gemini-3.5-flash-lite"


async def _setup(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(settings, "STORAGE_DIR", str(tmp_path / "storage"))
    db_file = tmp_path / "finalize_test.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file.as_posix()}", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_maker = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async def override_get_db():
        async with session_maker() as s:
            yield s

    app.dependency_overrides[get_db] = override_get_db
    async with session_maker() as db:
        key = APIKey(
            alias="Gemini-收尾",
            provider="gemini",
            encrypted_key=get_crypto_service().encrypt("AIzaFinalizeTestKey12345"),
            key_last4="2345",
            billing_mode="free",
        )
        conv = Conversation(title="收尾測試")
        db.add_all([key, conv])
        await db.commit()
        await db.refresh(key)
        await db.refresh(conv)
        return engine, session_maker, conv.id, key.id


async def _assistant_rows(session_maker, conv_id) -> List[Message]:
    async with session_maker() as db:
        return list(
            (
                await db.execute(
                    select(Message)
                    .where(Message.conversation_id == conv_id, Message.role == "assistant")
                    .order_by(Message.id)
                )
            ).scalars().all()
        )


async def _call_asgi(
    path: str,
    payload: Dict[str, Any],
    *,
    disconnect_on: Optional[bytes] = None,
    on_body=None,
) -> List[bytes]:
    """
    直接用 ASGI 呼叫 app（spec_version 2.3，與 uvicorn 0.32～0.34 相同），
    讓 Starlette 自己監聽斷線：收到 disconnect_on 這段內容後模擬瀏覽器中止連線。
    """
    body = json.dumps(payload).encode("utf-8")
    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("utf-8"),
        "query_string": b"",
        "root_path": "",
        "headers": [
            (b"host", b"testserver"),
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode("ascii")),
        ],
        "client": ("127.0.0.1", 50000),
        "server": ("testserver", 80),
        "state": {},
    }
    body_sent = False
    disconnected = asyncio.Event()
    chunks: List[bytes] = []

    async def receive():
        nonlocal body_sent
        if not body_sent:
            body_sent = True
            return {"type": "http.request", "body": body, "more_body": False}
        await disconnected.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        if message["type"] == "http.response.body":
            data = message.get("body") or b""
            if data:
                chunks.append(data)
                if on_body is not None:
                    await on_body(data)
                if disconnect_on is not None and disconnect_on in data:
                    disconnected.set()

    await asyncio.wait_for(app(scope, receive, send), timeout=10)
    return chunks


@pytest.mark.asyncio
async def test_client_abort_marks_aborted_and_frees_conversation_tf_01(tmp_path, monkeypatch):
    engine, session_maker, conv_id, key_id = await _setup(tmp_path, monkeypatch)
    upstream_closed = asyncio.Event()

    async def hanging_stream(self, model_name, messages, decrypted_api_key, base_url=None, scenario="normal", **kwargs):
        try:
            yield {"choices": [{"delta": {"content": "前半段"}}]}
            await asyncio.sleep(30)
            yield {"choices": [{"delta": {"content": "不應出現"}}]}
        finally:
            upstream_closed.set()

    async def never_disconnected(self):
        # 只讓 Starlette 的斷線監聽發現中止（真實環境多半是這條路徑）
        return False

    try:
        with patch("app.api.chat.AsyncSessionLocal", side_effect=session_maker), \
             patch.object(LLMService, "stream_chat", new=hanging_stream), \
             patch("fastapi.Request.is_disconnected", never_disconnected):
            chunks = await _call_asgi(
                f"/api/conversations/{conv_id}/chat",
                {"content_blocks": [{"type": "text", "text": "你好"}], "api_key_id": key_id, "model": MODEL},
                disconnect_on=b"event: delta",
            )
            await asyncio.wait_for(wait_running_finalizers(), timeout=5)

        assert any(b"event: delta" in c for c in chunks)
        assert upstream_closed.is_set()
        rows = await _assistant_rows(session_maker, conv_id)
        assert len(rows) == 1
        assert rows[0].status == "aborted"
        assert rows[0].content_blocks == [{"type": "text", "text": "前半段"}]

        # 之後在同一個對話重新生成，不能再被判定成「還在產生回覆」
        async def quick_stream(self, model_name, messages, decrypted_api_key, base_url=None, scenario="normal", **kwargs):
            yield {"choices": [{"delta": {"content": "新的回答"}}], "usage": {"prompt_tokens": 5, "completion_tokens": 2}}

        with patch("app.api.chat.AsyncSessionLocal", side_effect=session_maker), \
             patch.object(LLMService, "stream_chat", new=quick_stream):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                r = await client.post(
                    f"/api/conversations/{conv_id}/messages/{rows[0].id}/regenerate",
                    json={"model": MODEL, "api_key_id": key_id},
                )
        assert r.status_code == 200, r.text
        assert "CONVERSATION_BUSY" not in r.text
        statuses = [m.status for m in await _assistant_rows(session_maker, conv_id)]
        assert "streaming" not in statuses
        assert statuses[-1] == "completed"
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_status_is_completed_before_done_event_tf_02(tmp_path, monkeypatch):
    engine, session_maker, conv_id, key_id = await _setup(tmp_path, monkeypatch)
    seen_at_done: List[str] = []

    async def normal_stream(self, model_name, messages, decrypted_api_key, base_url=None, scenario="normal", **kwargs):
        yield {"choices": [{"delta": {"content": "完整"}}]}
        yield {"choices": [{"delta": {"content": "回答"}}], "usage": {"prompt_tokens": 10, "completion_tokens": 4}}

    async def on_body(data: bytes):
        if b"event: done" in data:
            rows = await _assistant_rows(session_maker, conv_id)
            seen_at_done.extend(r.status for r in rows)

    try:
        with patch("app.api.chat.AsyncSessionLocal", side_effect=session_maker), \
             patch.object(LLMService, "stream_chat", new=normal_stream):
            chunks = await _call_asgi(
                f"/api/conversations/{conv_id}/chat",
                {"content_blocks": [{"type": "text", "text": "你好"}], "api_key_id": key_id, "model": MODEL},
                on_body=on_body,
            )
            await asyncio.wait_for(wait_running_finalizers(), timeout=5)

        text = b"".join(chunks).decode("utf-8")
        assert 'event: done\ndata: {"status": "completed"}' in text
        assert seen_at_done == ["completed"]
        rows = await _assistant_rows(session_maker, conv_id)
        assert rows[0].content_blocks == [{"type": "text", "text": "完整回答"}]
        assert rows[0].usage["input_tokens"] == 10 and rows[0].usage["output_tokens"] == 4
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_status_is_failed_before_error_event_tf_03(tmp_path, monkeypatch):
    engine, session_maker, conv_id, key_id = await _setup(tmp_path, monkeypatch)
    seen_at_error: List[str] = []

    async def failing_stream(self, model_name, messages, decrypted_api_key, base_url=None, scenario="normal", **kwargs):
        yield {"choices": [{"delta": {"content": "一點點"}}]}
        raise FakeProviderError("Simulated upstream server error", status_code=500, error_code="SERVER_ERROR")

    async def on_body(data: bytes):
        if b"event: error" in data:
            rows = await _assistant_rows(session_maker, conv_id)
            seen_at_error.extend(r.status for r in rows)

    try:
        with patch("app.api.chat.AsyncSessionLocal", side_effect=session_maker), \
             patch.object(LLMService, "stream_chat", new=failing_stream):
            await _call_asgi(
                f"/api/conversations/{conv_id}/chat",
                {"content_blocks": [{"type": "text", "text": "你好"}], "api_key_id": key_id, "model": MODEL},
                on_body=on_body,
            )
            await asyncio.wait_for(wait_running_finalizers(), timeout=5)

        assert seen_at_error == ["failed"]
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()
