import datetime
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
from app.models.usage_logs import UsageLog
from app.services.quota import check_key_quota, get_taipei_month_start_utc


class _AsyncSessionAdapter:
    """使用內建同步 SQLite Session 包裝成 AsyncSession 介面，兼容 sandbox 與實體環境測試。"""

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
def quota_session():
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
async def test_taipei_month_boundary_and_aborted_inclusion(quota_session):
    """P1-25: 驗證 Asia/Taipei 月邊界計算與 aborted 估算用量計入。"""
    session, _ = quota_session
    before_dec = datetime.datetime(2026, 11, 30, 15, 59, 59, tzinfo=datetime.timezone.utc)
    after_dec = datetime.datetime(2026, 11, 30, 16, 0, 1, tzinfo=datetime.timezone.utc)

    assert get_taipei_month_start_utc(before_dec) == datetime.datetime(2026, 10, 31, 16, 0, 0, tzinfo=datetime.timezone.utc)
    assert get_taipei_month_start_utc(after_dec) == datetime.datetime(2026, 11, 30, 16, 0, 0, tzinfo=datetime.timezone.utc)

    paid_key = APIKey(
        alias="邊界測試金鑰",
        provider="anthropic",
        encrypted_key=get_crypto_service().encrypt("sk-ant-test-key-0001"),
        key_last4="0001",
        billing_mode="paid",
        soft_limit_tokens=100,
        hard_limit_tokens=200,
        allow_unknown_price=True,
    )
    session.add(paid_key)
    await session.commit()
    await session.refresh(paid_key)

    session.add_all([
        UsageLog(
            api_key_id=paid_key.id,
            model="claude-sonnet-5-5",
            input_tokens=500,
            output_tokens=500,
            total_tokens=1000,
            is_estimated=False,
            status="success",
            created_at=before_dec,
        ),
        UsageLog(
            api_key_id=paid_key.id,
            model="claude-sonnet-5-5",
            input_tokens=120,
            output_tokens=30,
            total_tokens=150,
            is_estimated=True,
            status="aborted",
            created_at=after_dec,
        ),
    ])
    await session.commit()

    res_soft = await check_key_quota(session, paid_key, "claude-sonnet-5-5", now_utc=after_dec)
    assert res_soft["blocked"] is False
    assert res_soft["used_tokens"] == 150
    assert any(w["code"] == "QUOTA_SOFT_LIMIT" for w in res_soft["warnings"])


@pytest.mark.asyncio
async def test_quota_hard_limit_and_soft_warning_in_chat_endpoint(quota_session):
    """T-06: 軟上限送 warning 並完成；硬上限 (Token / USD) 回 403 QUOTA_HARD_LIMIT 且上游呼叫 0 次；free Key 不套用 USD 上限。"""
    session, session_maker = quota_session

    async def override_get_db():
        async with session_maker() as s:
            yield s

    app.dependency_overrides[get_db] = override_get_db

    try:
        crypto = get_crypto_service()
        conv = Conversation(title="額度測試")
        session.add(conv)
        session.add(ModelPricing(
            provider="anthropic",
            model="claude-sonnet-5-5",
            input_price_per_m=3.0,
            output_price_per_m=15.0,
            source_note="測試用單價",
        ))

        paid_token_key = APIKey(
            alias="Token上限Key",
            provider="anthropic",
            encrypted_key=crypto.encrypt("sk-ant-token-test-1111"),
            key_last4="1111",
            billing_mode="paid",
            soft_limit_tokens=100,
            hard_limit_tokens=200,
        )
        paid_usd_key = APIKey(
            alias="USD上限Key",
            provider="anthropic",
            encrypted_key=crypto.encrypt("sk-ant-usd-test-2222"),
            key_last4="2222",
            billing_mode="paid",
            soft_limit_usd=1.0,
            hard_limit_usd=2.0,
        )
        free_key = APIKey(
            alias="免費不阻擋USD",
            provider="gemini",
            encrypted_key=crypto.encrypt("AIzaFreeTestKey3333"),
            key_last4="3333",
            billing_mode="free",
            hard_limit_usd=0.01,
        )
        session.add_all([paid_token_key, paid_usd_key, free_key])
        await session.commit()
        for obj in (conv, paid_token_key, paid_usd_key, free_key):
            await session.refresh(obj)

        now_utc = datetime.datetime.now(datetime.timezone.utc)
        session.add_all([
            UsageLog(
                api_key_id=paid_token_key.id,
                model="claude-sonnet-5-5",
                input_tokens=100,
                output_tokens=50,
                total_tokens=150,
                is_estimated=False,
                estimated_cost=0.001,
                status="success",
                created_at=now_utc,
            ),
            UsageLog(
                api_key_id=paid_usd_key.id,
                model="claude-sonnet-5-5",
                input_tokens=1000,
                output_tokens=1000,
                total_tokens=2000,
                is_estimated=False,
                estimated_cost=2.5,
                status="success",
                created_at=now_utc,
            ),
        ])
        await session.commit()

        call_count = 0

        async def spy_stream_chat(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            yield {"choices": [{"delta": {"content": "ok"}}], "usage": None}
            yield {"choices": [], "usage": {"prompt_tokens": 5, "completion_tokens": 2}}

        with patch("app.api.chat.AsyncSessionLocal", side_effect=session_maker), \
             patch("app.api.chat.LLMService.stream_chat", side_effect=spy_stream_chat):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as ac:
                r_soft = await ac.post(
                    f"/api/conversations/{conv.id}/chat",
                    json={"content_blocks": [{"type": "text", "text": "hi"}], "api_key_id": paid_token_key.id, "model": "claude-sonnet-5-5"},
                )
                assert r_soft.status_code == 200
                assert "event: warning" in r_soft.text
                assert "QUOTA_SOFT_LIMIT" in r_soft.text
                assert call_count == 1

                r_usd = await ac.post(
                    f"/api/conversations/{conv.id}/chat",
                    json={"content_blocks": [{"type": "text", "text": "hi"}], "api_key_id": paid_usd_key.id, "model": "claude-sonnet-5-5"},
                )
                assert r_usd.status_code == 403
                assert r_usd.json()["detail"]["error"]["code"] == "QUOTA_HARD_LIMIT"
                assert call_count == 1

                session.add(UsageLog(
                    api_key_id=paid_token_key.id,
                    model="claude-sonnet-5-5",
                    input_tokens=60,
                    output_tokens=0,
                    total_tokens=60,
                    is_estimated=False,
                    estimated_cost=0.001,
                    status="success",
                    created_at=now_utc,
                ))
                await session.commit()

                r_tok = await ac.post(
                    f"/api/conversations/{conv.id}/chat",
                    json={"content_blocks": [{"type": "text", "text": "hi"}], "api_key_id": paid_token_key.id, "model": "claude-sonnet-5-5"},
                )
                assert r_tok.status_code == 403
                assert r_tok.json()["detail"]["error"]["code"] == "QUOTA_HARD_LIMIT"
                assert call_count == 1

                r_free = await ac.post(
                    f"/api/conversations/{conv.id}/chat",
                    json={"content_blocks": [{"type": "text", "text": "hi"}], "api_key_id": free_key.id, "model": "gemini-3.5-flash-lite"},
                )
                assert r_free.status_code == 200
                assert call_count == 2
    finally:
        app.dependency_overrides.clear()
