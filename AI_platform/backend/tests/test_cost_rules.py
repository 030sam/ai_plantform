import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base
from app.models.api_keys import APIKey
from app.models.model_pricing import ModelPricing
from app.services.usage import UsageService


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


@pytest.fixture
def cost_session():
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
        yield adapter
    finally:
        adapter._s.close()
        engine.dispose()


@pytest.mark.asyncio
async def test_cost_rules_t16(cost_session):
    """
    T-16 / P1-26:
    - free Key 費用恆為 0.0
    - paid Key 查無單價時 estimated_cost 為 NULL（None），且不拋例外
    - paid Key 於 model_pricing 有單價時正確依單價表計算
    """
    usage_svc = UsageService(cost_session)

    free_key = APIKey(alias="免費規則", provider="gemini", key_last4="1111", billing_mode="free")
    paid_key = APIKey(alias="付費規則", provider="anthropic", key_last4="2222", billing_mode="paid")
    cost_session.add_all([free_key, paid_key])
    await cost_session.commit()
    await cost_session.refresh(free_key)
    await cost_session.refresh(paid_key)

    log_free = await usage_svc.record_usage(
        api_key=free_key,
        model="gemini-3.5-flash-lite",
        input_tokens=1000,
        output_tokens=500,
        is_estimated=False,
        status="success",
    )
    assert float(log_free.estimated_cost) == 0.0

    log_unknown = await usage_svc.record_usage(
        api_key=paid_key,
        model="unpriced-custom-model",
        input_tokens=1000,
        output_tokens=1000,
        is_estimated=False,
        status="success",
    )
    assert log_unknown.estimated_cost is None

    cost_session.add(ModelPricing(
        provider="anthropic",
        model="claude-sonnet-5-5",
        input_price_per_m=2.0,
        output_price_per_m=10.0,
        source_note="T-16 測試定價",
    ))
    await cost_session.commit()

    log_priced = await usage_svc.record_usage(
        api_key=paid_key,
        model="claude-sonnet-5-5",
        input_tokens=500_000,   # $1.00
        output_tokens=200_000,  # $2.00
        is_estimated=False,
        status="success",
    )
    assert float(log_priced.estimated_cost) == pytest.approx(3.0, rel=1e-5)
