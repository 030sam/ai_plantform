from unittest.mock import patch

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.crypto import get_crypto_service
from app.core.database import Base, get_db
from app.main import app
from app.models.api_keys import APIKey
from app.models.conversations import Conversation
from app.models.model_pricing import ModelPricing


class _AsyncSessionAdapter:
    def __init__(self, session_factory):
        self._s = session_factory()

    def add(self, instance):
        self._s.add(instance)

    def add_all(self, instances):
        self._s.add_all(instances)

    async def get(self, entity, ident):
        return self._s.get(entity, ident)

    async def execute(self, statement):
        return self._s.execute(statement)

    async def delete(self, instance):
        self._s.delete(instance)

    async def commit(self):
        self._s.commit()

    async def refresh(self, instance):
        self._s.refresh(instance)

    async def close(self):
        self._s.close()

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        self._s.close()


@pytest.fixture
def failsafe_session():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        echo=False,
    )
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    adapter = _AsyncSessionAdapter(SessionLocal)
    try:
        yield adapter, (lambda: _AsyncSessionAdapter(SessionLocal))
    finally:
        adapter._s.close()
        engine.dispose()


@pytest.mark.asyncio
async def test_unknown_price_failsafe_and_allow_override(failsafe_session, monkeypatch):
    """P1-25: 付費 Key + USD 上限 + 查無單價 -> 403 PRICE_UNKNOWN 且上游呼叫 0 次；設定單價或 allow_unknown_price=True 後可送出。"""
    # D-032：LiteLLM 1.109.3 內建價格表已收錄 claude-sonnet-5-5。本測試要驗證「完全查無單價」的情境，
    # 因此暫時清空 LiteLLM 價格表，避免結果取決於套件版本。
    import litellm
    monkeypatch.setattr(litellm, "model_cost", {})
    session, session_maker = failsafe_session

    async def override_get_db():
        async with session_maker() as s:
            yield s

    app.dependency_overrides[get_db] = override_get_db

    try:
        crypto = get_crypto_service()
        conv = Conversation(title="未知單價防呆測試")
        paid_key = APIKey(
            alias="未知單價預設阻擋",
            provider="anthropic",
            encrypted_key=crypto.encrypt("sk-ant-failsafe-0001"),
            key_last4="0001",
            billing_mode="paid",
            hard_limit_usd=5.0,
            allow_unknown_price=False,
        )
        session.add_all([conv, paid_key])
        await session.commit()
        await session.refresh(conv)
        await session.refresh(paid_key)

        call_count = 0

        async def spy_stream_chat(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            yield {"choices": [{"delta": {"content": "ok"}}], "usage": {"prompt_tokens": 4, "completion_tokens": 2}}

        with patch("app.api.chat.AsyncSessionLocal", side_effect=session_maker), \
             patch("app.api.chat.LLMService.stream_chat", side_effect=spy_stream_chat):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as ac:
                r1 = await ac.post(
                    f"/api/conversations/{conv.id}/chat",
                    json={"content_blocks": [{"type": "text", "text": "test"}], "api_key_id": paid_key.id, "model": "claude-sonnet-5-5"},
                )
                assert r1.status_code == 403
                assert r1.json()["detail"]["error"]["code"] == "PRICE_UNKNOWN"
                assert call_count == 0

                paid_key.allow_unknown_price = True
                await session.commit()
                r2 = await ac.post(
                    f"/api/conversations/{conv.id}/chat",
                    json={"content_blocks": [{"type": "text", "text": "test"}], "api_key_id": paid_key.id, "model": "claude-sonnet-5-5"},
                )
                assert r2.status_code == 200
                assert call_count == 1

                paid_key.allow_unknown_price = False
                session.add(ModelPricing(
                    provider="anthropic",
                    model="claude-sonnet-5-5",
                    input_price_per_m=3.0,
                    output_price_per_m=15.0,
                    source_note="測試填入",
                ))
                await session.commit()
                r3 = await ac.post(
                    f"/api/conversations/{conv.id}/chat",
                    json={"content_blocks": [{"type": "text", "text": "test"}], "api_key_id": paid_key.id, "model": "claude-sonnet-5-5"},
                )
                assert r3.status_code == 200
                assert call_count == 2
    finally:
        app.dependency_overrides.clear()
