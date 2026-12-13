"""
D-075：限流監控儀表板的金鑰／模型歸屬修正（T-75-01 ~ T-75-07）。
依硬性規範 #14：只用本機 SQLite 記憶體資料庫（aiosqlite），不連外、不呼叫模型。
"""
import datetime

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

import app.main  # noqa: F401  載入所有資料表
from app.api.dashboard import get_dashboard_limits, model_fits_key
from app.core.database import Base
from app.models.api_keys import APIKey
from app.models.usage_logs import UsageLog


@pytest.fixture
async def db():
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with maker() as session:
        yield session
    await engine.dispose()


def _ago(minutes: int) -> datetime.datetime:
    now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    return now - datetime.timedelta(minutes=minutes)


async def _key(db, alias, provider, billing_mode="free"):
    k = APIKey(alias=alias, provider=provider, key_last4="1234", encrypted_key="x", billing_mode=billing_mode)
    db.add(k)
    await db.commit()
    await db.refresh(k)
    return k


async def _log(db, key, model, minutes_ago, status="success"):
    db.add(UsageLog(
        api_key_id=key.id if key else None, model=model, input_tokens=10, output_tokens=5,
        total_tokens=15, is_estimated=False, estimated_cost=0.0, status=status,
        http_status=200, created_at=_ago(minutes_ago),
    ))
    await db.commit()


async def _limits(db, active_model=None, active_key_id=None):
    return await get_dashboard_limits(
        active_model=active_model, include_deleted=False, active_key_id=active_key_id, db=db
    )


def _cards_of(result, key_id):
    return [c for c in result["cards"] if c["api_key_id"] == key_id]


def test_t75_01_model_fits_key():
    """T-75-01：雲端金鑰只配同供應商模型；自架金鑰不限。"""
    assert model_fits_key("gemini-3.5-flash-lite", "gemini") is True
    assert model_fits_key("claude-sonnet-5-5", "gemini") is False
    assert model_fits_key("claude-sonnet-5-5", "anthropic") is True
    assert model_fits_key("gemini-2.5-flash", "anthropic") is False
    assert model_fits_key("qwen2.5:14b", "openai") is True
    assert model_fits_key("anything", "custom") is True


@pytest.mark.asyncio
async def test_t75_02_every_used_model_gets_a_card(db):
    """T-75-02：同一把金鑰用過的每個模型都有卡片（原本只看得到最近一個）。"""
    g = await _key(db, "Gemini", "gemini")
    await _log(db, g, "gemini-2.5-flash", 3)
    await _log(db, g, "gemini-3.5-flash-lite", 2)
    await _log(db, g, "gemini-3.5-flash-lite", 1)

    result = await _limits(db)
    models = [c["model"] for c in _cards_of(result, g.id)]
    assert models[0] == "gemini-3.5-flash-lite"  # 最近使用排前面
    assert set(models) == {"gemini-3.5-flash-lite", "gemini-2.5-flash"}
    rpd = {c["model"]: c["windows"]["rpd"]["used"] for c in _cards_of(result, g.id)}
    assert rpd == {"gemini-3.5-flash-lite": 2, "gemini-2.5-flash": 1}
    # 不再塞沒用過的舊預設模型
    assert "gemini-2.0-flash" not in models


@pytest.mark.asyncio
async def test_t75_03_non_gemini_keys_are_not_treated_as_claude(db):
    """T-75-03：OpenAI／自架金鑰不再顯示 claude-sonnet-5-5；沒用過就沒有卡片，但金鑰清單看得到。"""
    lm = await _key(db, "LM Studio", "openai")
    result = await _limits(db, active_model="claude-sonnet-5-5")
    assert _cards_of(result, lm.id) == []
    assert any(k["api_key_id"] == lm.id for k in result["keys"])

    await _log(db, lm, "qwen2.5:14b", 3)
    result = await _limits(db, active_model="claude-sonnet-5-5")
    models = [c["model"] for c in _cards_of(result, lm.id)]
    assert models == ["qwen2.5:14b"]
    assert all("claude" not in m for m in models)


@pytest.mark.asyncio
async def test_t75_04_tavily_key_excluded(db):
    """T-75-04：Tavily 搜尋金鑰不是聊天模型，不出現在限流卡片與金鑰清單。"""
    t = await _key(db, "Tavily", "tavily")
    await _log(db, t, "tavily-search", 2)
    result = await _limits(db, active_model="claude-sonnet-5-5")
    assert _cards_of(result, t.id) == []
    assert all(k["api_key_id"] != t.id for k in result["keys"])


@pytest.mark.asyncio
async def test_t75_05_wrong_key_records_are_flagged(db):
    """T-75-05：舊版用 Gemini 金鑰送 Claude 模型的紀錄照實顯示並標示不符；目前模型不標在錯的金鑰上。"""
    g = await _key(db, "Gemini", "gemini")
    await _log(db, g, "claude-sonnet-5-5", 2)
    result = await _limits(db, active_model="claude-sonnet-5-5", active_key_id=g.id)
    cards = _cards_of(result, g.id)
    assert [c["model"] for c in cards] == ["claude-sonnet-5-5"]
    assert cards[0]["model_provider_mismatch"] is True
    assert cards[0]["is_current_active"] is False
    assert cards[0]["is_recent_used"] is True


@pytest.mark.asyncio
async def test_t75_06_active_model_only_on_active_key(db):
    """T-75-06：有傳 active_key_id 時，「目前對話模型」只標在那把金鑰；其他金鑰沒紀錄時顯示供應商預設卡。"""
    g = await _key(db, "Gemini", "gemini")
    a = await _key(db, "Claude", "anthropic")
    result = await _limits(db, active_model="claude-sonnet-5-5", active_key_id=a.id)

    a_cards = _cards_of(result, a.id)
    assert [c["model"] for c in a_cards] == ["claude-sonnet-5-5"]
    assert a_cards[0]["is_current_active"] is True
    assert a_cards[0]["model_provider_mismatch"] is False

    g_cards = _cards_of(result, g.id)
    assert [c["model"] for c in g_cards] == ["gemini-3.5-flash-lite"]
    assert g_cards[0]["is_current_active"] is False


@pytest.mark.asyncio
async def test_t75_07_without_active_key_id_uses_provider(db):
    """T-75-07：舊版前端沒傳 active_key_id 時，依模型供應商決定標在哪把雲端金鑰。"""
    g = await _key(db, "Gemini", "gemini")
    a = await _key(db, "Claude", "anthropic")
    result = await _limits(db, active_model="gemini-2.5-flash")
    assert [c["model"] for c in _cards_of(result, g.id)] == ["gemini-2.5-flash"]
    assert _cards_of(result, g.id)[0]["is_current_active"] is True
    assert [c["model"] for c in _cards_of(result, a.id)] == ["claude-sonnet-5-5"]
    assert _cards_of(result, a.id)[0]["is_current_active"] is False


@pytest.mark.asyncio
async def test_t75_08_paid_key_sql_works_on_mysql(db, monkeypatch):
    """T-75-08：付費金鑰的用量統計不可用 MySQL 不支援的 FILTER 語法（原本 /limits 整個回 500）。"""
    from sqlalchemy.dialects import mysql

    a = await _key(db, "付費 Claude", "anthropic", billing_mode="paid")
    await _log(db, a, "claude-sonnet-5-5", 1)

    compiled = []
    real_execute = db.execute

    async def recording_execute(stmt, *args, **kwargs):
        try:
            compiled.append(str(stmt.compile(dialect=mysql.dialect())))
        except Exception:
            pass
        return await real_execute(stmt, *args, **kwargs)

    monkeypatch.setattr(db, "execute", recording_execute)
    result = await _limits(db, active_model="claude-sonnet-5-5", active_key_id=a.id)
    card = _cards_of(result, a.id)[0]
    assert card["usage"]["tokens"] == 15
    assert compiled, "應該有記錄到查詢"
    assert all("FILTER (WHERE" not in sql.upper() for sql in compiled)
