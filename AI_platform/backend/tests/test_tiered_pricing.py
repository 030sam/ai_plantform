"""
D-034：長上下文階梯價、LiteLLM 離線模式標示與 MODEL_REGISTRY 校正的測試（全部 Mock，不連網）。
"""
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
from app.services.usage import (
    _parse_litellm_tiers,
    compute_base_cost,
    compute_request_cost,
    describe_tier_impact,
    resolve_model_pricing,
    select_price_tier,
)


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
def tier_session():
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


_PRICING = {
    "input_price_per_m": 1.25,
    "output_price_per_m": 10.0,
    "tiers": [{"threshold_tokens": 200_000, "input_price_per_m": 2.5, "output_price_per_m": 15.0}],
}


def test_parse_litellm_tiers_reads_standard_above_keys_only():
    entry = {
        "input_cost_per_token": 1.25e-06,
        "output_cost_per_token": 1e-05,
        "input_cost_per_token_above_200k_tokens": 2.5e-06,
        "output_cost_per_token_above_200k_tokens": 1.5e-05,
        "input_cost_per_token_above_200k_tokens_priority": 4.5e-06,
        "cache_read_input_token_cost_above_200k_tokens": 2.5e-07,
    }
    tiers = _parse_litellm_tiers(entry)
    assert len(tiers) == 1
    assert tiers[0]["threshold_tokens"] == 200_000
    assert tiers[0]["input_price_per_m"] == pytest.approx(2.5)
    assert tiers[0]["output_price_per_m"] == pytest.approx(15.0)


def test_tier_applies_only_above_threshold_and_to_whole_request():
    assert select_price_tier(_PRICING, 200_000) is None
    assert select_price_tier(_PRICING, 200_001)["threshold_tokens"] == 200_000

    # 未超過門檻：與基本價相同
    assert compute_request_cost(_PRICING, 100_000, 1_000) == pytest.approx(compute_base_cost(_PRICING, 100_000, 1_000))
    # 超過門檻：輸入與輸出皆用階梯價
    assert compute_request_cost(_PRICING, 300_000, 1_000_000) == pytest.approx(0.3 * 2.5 + 1.0 * 15.0)


def test_describe_tier_impact_reports_difference():
    assert describe_tier_impact(_PRICING, [(10_000, 500)]) is None
    assert describe_tier_impact({"input_price_per_m": 1.0, "output_price_per_m": 2.0}, [(999_999, 1)]) is None

    impact = describe_tier_impact(_PRICING, [(10_000, 500), (400_000, 0)])
    assert impact["applies"] is True
    assert impact["tier_calls"] == 1
    assert impact["base_usd"] == pytest.approx((10_000 * 1.25 + 500 * 10 + 400_000 * 1.25) / 1_000_000)
    assert impact["tiered_usd"] == pytest.approx((10_000 * 1.25 + 500 * 10 + 400_000 * 2.5) / 1_000_000)
    assert impact["extra_usd"] == pytest.approx(400_000 * 1.25 / 1_000_000)


@pytest.mark.asyncio
async def test_resolve_pricing_user_tier_and_litellm_prefixed_lookup(tier_session, monkeypatch):
    import litellm

    session, _ = tier_session
    monkeypatch.setattr(
        litellm,
        "model_cost",
        {
            "gemini/gemini-2.5-pro": {
                "input_cost_per_token": 1.25e-06,
                "output_cost_per_token": 1e-05,
                "input_cost_per_token_above_200k_tokens": 2.5e-06,
                "output_cost_per_token_above_200k_tokens": 1.5e-05,
            }
        },
    )

    # LiteLLM 備援：以帶前綴名稱 gemini/gemini-2.5-pro 查得，並解析階梯價
    p1 = await resolve_model_pricing(session, "gemini-2.5-pro")
    assert p1 is not None and p1["source"] == "litellm"
    assert p1["tiers"][0]["threshold_tokens"] == 200_000

    # 自填單價優先，且只使用自填的階梯價
    session.add(ModelPricing(
        provider="gemini",
        model="gemini-2.5-pro",
        input_price_per_m=1.0,
        output_price_per_m=8.0,
        tier_threshold_tokens=100_000,
        input_price_per_m_above=2.0,
        output_price_per_m_above=12.0,
        source_note="測試填入",
    ))
    await session.commit()
    p2 = await resolve_model_pricing(session, "gemini-2.5-pro")
    assert p2["source"] == "user"
    assert p2["tiers"] == [{"threshold_tokens": 100_000, "input_price_per_m": 2.0, "output_price_per_m": 12.0}]


@pytest.mark.asyncio
async def test_chat_requires_consent_before_tiered_pricing(tier_session, monkeypatch):
    """付費 Key + 本次輸入超過階梯門檻：未同意 -> 409 且上游 0 次；帶 confirm_tiered_pricing=true -> 200。"""
    import litellm

    monkeypatch.setattr(litellm, "model_cost", {})
    session, session_maker = tier_session

    async def override_get_db():
        async with session_maker() as s:
            yield s

    app.dependency_overrides[get_db] = override_get_db
    try:
        crypto = get_crypto_service()
        conv = Conversation(title="階梯價確認測試")
        paid_key = APIKey(
            alias="付費階梯價",
            provider="anthropic",
            encrypted_key=crypto.encrypt("sk-ant-tier-0001"),
            key_last4="0001",
            billing_mode="paid",
            hard_limit_usd=100.0,
            allow_unknown_price=False,
        )
        session.add_all([conv, paid_key])
        session.add(ModelPricing(
            provider="anthropic",
            model="claude-sonnet-5-5",
            input_price_per_m=3.0,
            output_price_per_m=15.0,
            tier_threshold_tokens=20,
            input_price_per_m_above=6.0,
            output_price_per_m_above=22.5,
            source_note="測試用極低門檻",
        ))
        await session.commit()
        await session.refresh(conv)
        await session.refresh(paid_key)

        call_count = 0

        async def spy_stream_chat(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            yield {"choices": [{"delta": {"content": "ok"}}], "usage": {"prompt_tokens": 40, "completion_tokens": 2}}

        long_text = "這是一段用來超過階梯門檻的測試文字。" * 10
        body = {"content_blocks": [{"type": "text", "text": long_text}], "api_key_id": paid_key.id, "model": "claude-sonnet-5-5"}

        with patch("app.api.chat.AsyncSessionLocal", side_effect=session_maker), \
             patch("app.api.chat.LLMService.stream_chat", side_effect=spy_stream_chat):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as ac:
                r1 = await ac.post(f"/api/conversations/{conv.id}/chat", json=body)
                assert r1.status_code == 409
                err = r1.json()["detail"]["error"]
                assert err["code"] == "TIERED_PRICE_CONFIRM_REQUIRED"
                assert err["details"]["threshold_tokens"] == 20
                assert err["details"]["extra_usd"] > 0
                assert err["details"]["tiered_usd"] > err["details"]["base_usd"]
                assert call_count == 0

                r2 = await ac.post(f"/api/conversations/{conv.id}/chat", json={**body, "confirm_tiered_pricing": True})
                assert r2.status_code == 200
                assert call_count == 1

    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_health_reports_litellm_offline_mode():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        data = (await client.get("/api/health")).json()
    assert data["litellm"]["offline_mode"] is True
    assert "不連外更新價格表" in data["litellm"]["message"]


def test_registry_context_windows_not_above_litellm_reference():
    from app.services.llm import MODEL_REGISTRY

    assert MODEL_REGISTRY["gemini-2.5-pro"]["context_window"] == 1_048_576
    assert MODEL_REGISTRY["gemini-4-hydrogen"]["context_window"] == 1_048_576
    assert MODEL_REGISTRY["gemini-robotics-er-2-preview"]["context_window"] == 131_072
    assert MODEL_REGISTRY["gemini-2.5-pro"]["max_output_tokens"] == 65_536
    assert MODEL_REGISTRY["claude-sonnet-5-5"]["max_output_tokens"] == 128_000
