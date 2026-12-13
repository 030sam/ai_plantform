"""
D-051：每則回答記錄生成耗時（usage.duration_ms）

T-T-01 一般對話完成：SSE usage 事件與資料庫 usage 都有 duration_ms，且至少涵蓋上游串流花的時間
T-T-02 上游失敗：資料庫 usage 仍記錄到失敗為止的耗時
"""

import asyncio
import json
from pathlib import Path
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

MODEL = "gemini-3.5-flash-lite"
DELAY_SECONDS = 0.12
# Windows 計時器精度約 15.6 ms，asyncio.sleep 可能提早一點醒來，所以容許 20 ms 誤差
TIMER_SLACK_MS = 20


async def _setup(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(settings, "STORAGE_DIR", str(tmp_path / "storage"))
    db_file = tmp_path / "timing_test.db"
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
            alias="Gemini-耗時",
            provider="gemini",
            encrypted_key=get_crypto_service().encrypt("AIzaTimingTestKey123456"),
            key_last4="3456",
            billing_mode="free",
        )
        conv = Conversation(title="耗時測試")
        db.add_all([key, conv])
        await db.commit()
        await db.refresh(key)
        await db.refresh(conv)
        return engine, session_maker, conv.id, key.id


def _sse_events(text: str):
    events = []
    for block in text.split("\n\n"):
        lines = block.splitlines()
        name = next((ln[len("event: "):] for ln in lines if ln.startswith("event: ")), None)
        data = next((ln[len("data: "):] for ln in lines if ln.startswith("data: ")), None)
        if name and data:
            events.append((name, json.loads(data)))
    return events


async def _assistant_usage(session_maker, conv_id):
    async with session_maker() as db:
        rows = (await db.execute(
            select(Message).where(Message.conversation_id == conv_id, Message.role == "assistant").order_by(Message.id)
        )).scalars().all()
        return rows[-1].status, rows[-1].usage


@pytest.mark.asyncio
async def test_completed_answer_records_duration_tt_01(tmp_path, monkeypatch):
    engine, session_maker, conv_id, key_id = await _setup(tmp_path, monkeypatch)
    try:
        async def slow_stream(self, model_name, messages, decrypted_api_key, base_url=None, scenario="normal", **kwargs):
            yield {"choices": [{"delta": {"content": "第一段"}}]}
            await asyncio.sleep(DELAY_SECONDS)
            yield {"choices": [{"delta": {"content": "第二段"}}], "usage": {"prompt_tokens": 30, "completion_tokens": 6}}

        with patch("app.api.chat.AsyncSessionLocal", side_effect=session_maker), \
             patch.object(LLMService, "stream_chat", new=slow_stream):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                r = await client.post(
                    f"/api/conversations/{conv_id}/chat",
                    json={"content_blocks": [{"type": "text", "text": "你好"}], "api_key_id": key_id, "model": MODEL},
                )
        assert r.status_code == 200, r.text
        usage_evt = next(data for name, data in _sse_events(r.text) if name == "usage")
        assert isinstance(usage_evt["duration_ms"], int)
        assert usage_evt["duration_ms"] >= int(DELAY_SECONDS * 1000) - TIMER_SLACK_MS

        status, usage = await _assistant_usage(session_maker, conv_id)
        assert status == "completed"
        assert usage["input_tokens"] == 30 and usage["output_tokens"] == 6
        assert usage["duration_ms"] >= usage_evt["duration_ms"]
        # 本機測試不應該跑到好幾秒
        assert usage["duration_ms"] < 10_000
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_failed_answer_still_records_duration_tt_02(tmp_path, monkeypatch):
    engine, session_maker, conv_id, key_id = await _setup(tmp_path, monkeypatch)
    try:
        async def failing_stream(self, model_name, messages, decrypted_api_key, base_url=None, scenario="normal", **kwargs):
            await asyncio.sleep(DELAY_SECONDS)
            raise FakeProviderError("Simulated upstream server error", status_code=500, error_code="SERVER_ERROR")
            yield  # pragma: no cover

        with patch("app.api.chat.AsyncSessionLocal", side_effect=session_maker), \
             patch.object(LLMService, "stream_chat", new=failing_stream):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                r = await client.post(
                    f"/api/conversations/{conv_id}/chat",
                    json={"content_blocks": [{"type": "text", "text": "你好"}], "api_key_id": key_id, "model": MODEL},
                )
        assert r.status_code == 200, r.text
        assert any(name == "error" for name, _ in _sse_events(r.text))

        status, usage = await _assistant_usage(session_maker, conv_id)
        assert status == "failed"
        assert usage["duration_ms"] >= int(DELAY_SECONDS * 1000) - TIMER_SLACK_MS
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()
