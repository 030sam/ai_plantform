import pytest
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from app.core.database import Base
from app.models.api_keys import APIKey
from app.models.model_pricing import ModelPricing
from app.services.usage import UsageService


@pytest.fixture
async def test_session():
    engine = create_async_engine("sqlite+aiosqlite:///./usage_ai_platform_test.db", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_maker = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with session_maker() as session:
        yield session

    await engine.dispose()
    import os
    if os.path.exists("./usage_ai_platform_test.db"):
        try:
            os.remove("./usage_ai_platform_test.db")
        except Exception:
            pass


@pytest.mark.asyncio
async def test_usage_logging_free_vs_paid(test_session: AsyncSession, monkeypatch):
    """
    T-03 / T-16: 用量與費用規則驗證
    - free Key: estimated_cost 恆為 0.0
    - paid Key: 正確計算預估費用
    - 遇到中斷或估算時 is_estimated = True
    """
    # D-032：LiteLLM 1.109.3 內建價格表已收錄 claude-sonnet-5-5。本測試要驗證「完全查無單價」的情境，
    # 因此暫時清空 LiteLLM 價格表，避免結果取決於套件版本。
    import litellm
    monkeypatch.setattr(litellm, "model_cost", {})
    usage_svc = UsageService(test_session)

    # 1. 免費 Key
    free_key = APIKey(
        alias="免費測試",
        provider="gemini",
        key_last4="1234",
        billing_mode="free"
    )
    test_session.add(free_key)
    await test_session.commit()
    await test_session.refresh(free_key)

    log1 = await usage_svc.record_usage(
        api_key=free_key,
        model="gemini-3.5-flash-lite",
        input_tokens=500,
        output_tokens=300,
        is_estimated=False,
        status="success"
    )
    assert log1.estimated_cost == 0.0
    assert log1.total_tokens == 800
    assert log1.is_estimated is False

    # 2. 付費 Key（先確認無單價時為 NULL，設定單價後正確計算）
    paid_key = APIKey(
        alias="付費測試",
        provider="anthropic",
        key_last4="5678",
        billing_mode="paid"
    )
    test_session.add(paid_key)
    await test_session.commit()
    await test_session.refresh(paid_key)

    log_no_price = await usage_svc.record_usage(
        api_key=paid_key,
        model="claude-sonnet-5-5",
        input_tokens=1000,
        output_tokens=1000,
        is_estimated=True,
        status="aborted"
    )
    assert log_no_price.estimated_cost is None
    assert log_no_price.status == "aborted"
    assert log_no_price.is_estimated is True

    test_session.add(ModelPricing(
        provider="anthropic",
        model="claude-sonnet-5-5",
        input_price_per_m=2.0,
        output_price_per_m=8.0,
        source_note="usage logging 測試單價",
    ))
    await test_session.commit()

    log2 = await usage_svc.record_usage(
        api_key=paid_key,
        model="claude-sonnet-5-5",
        input_tokens=1000,
        output_tokens=1000,
        is_estimated=True,
        status="aborted"
    )
    # 補齊單價後預估費用大於 0
    assert float(log2.estimated_cost) > 0.0
