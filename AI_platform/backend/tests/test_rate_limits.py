import pytest
import datetime
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from app.core.database import Base
from app.models.api_keys import APIKey
from app.models.rate_limit_profiles import RateLimitProfile
from app.models.usage_logs import UsageLog
from app.services.rate_limiter import RateLimiterService


@pytest.fixture
async def test_session():
    engine = create_async_engine("sqlite+aiosqlite:///./rate_limits_ai_platform_test.db", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_maker = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with session_maker() as session:
        yield session

    await engine.dispose()
    import os
    if os.path.exists("./rate_limits_ai_platform_test.db"):
        try:
            os.remove("./rate_limits_ai_platform_test.db")
        except Exception:
            pass


@pytest.mark.asyncio
async def test_rate_limiter_rpm_tpm_rpd_and_warning(test_session: AsyncSession):
    """
    T-13: Rate Limit 本機估算測試
    驗證 RPM 60秒滑動、TPM 只計 input_tokens、RPD 統計、80% warning 狀態判定
    """
    # 建立 Key
    key = APIKey(alias="監控測試", provider="gemini", key_last4="9999", billing_mode="free")
    test_session.add(key)
    await test_session.commit()
    await test_session.refresh(key)

    # 建立限制設定檔：RPM=10, TPM=1000, RPD=20
    profile = RateLimitProfile(
        api_key_id=key.id,
        model="gemini-3.5-flash-lite",
        rpm=10,
        tpm=1000,
        rpd=20,
        reset_timezone="America/Los_Angeles"
    )
    test_session.add(profile)
    await test_session.commit()

    rate_svc = RateLimiterService(test_session)

    # 1. 初始狀態 (0 次用量)
    limits_0 = await rate_svc.calculate_limits(key.id, "gemini-3.5-flash-lite")
    assert limits_0["rpm"]["used"] == 0
    assert limits_0["rpm"]["status"] == "ok"
    assert limits_0["tpm"]["used"] == 0
    assert limits_0["rpd"]["used"] == 0

    # 2. 模擬送出 8 次請求，累積 850 input tokens (達到 80% 警戒線)
    for _ in range(8):
        log = UsageLog(
            api_key_id=key.id,
            model="gemini-3.5-flash-lite",
            input_tokens=110,
            output_tokens=50,
            total_tokens=160,
            status="success",
            created_at=datetime.datetime.now(datetime.timezone.utc)
        )
        test_session.add(log)
    await test_session.commit()

    # 3. 再次計算
    limits_after = await rate_svc.calculate_limits(key.id, "gemini-3.5-flash-lite")
    assert limits_after["rpm"]["used"] == 8
    # 8 / 10 = 80%，應轉為 warning
    assert limits_after["rpm"]["status"] == "warning"
    assert limits_after["tpm"]["used"] == 880
    assert limits_after["tpm"]["status"] == "warning"
    assert limits_after["rpd"]["used"] == 8


def test_no_hardcoded_rate_limits_or_pricing_constants_t13():
    """
    T-13 / P1-26 / P1-27 靜態檢查：
    1. backend/app 與 frontend/src 原始碼不得出現寫死的 rpm / tpm / rpd 數值常數或舊版編造計數。
    2. backend/app/services/usage.py 不得出現舊版寫死的 3.0 / 15.0 單價常數。
    """
    import re
    from pathlib import Path

    platform_dir = Path(__file__).resolve().parents[2]
    usage_src = (platform_dir / "backend" / "app" / "services" / "usage.py").read_text(encoding="utf-8")
    assert "3.0" not in usage_src
    assert "15.0" not in usage_src
    assert "Sonnet 5.5" not in usage_src

    chat_src = (platform_dir / "backend" / "app" / "api" / "chat.py").read_text(encoding="utf-8")
    assert '{"rpm": 1, "tpm": 100, "rpd": 1}' not in chat_src

    scan_roots = [
        platform_dir / "backend" / "app",
        platform_dir / "frontend" / "src",
    ]
    hardcoded_rate_pattern = re.compile(r'["\'](?:rpm|tpm|rpd)["\']\s*:\s*\d+')
    for root in scan_roots:
        for path in root.rglob("*"):
            if path.suffix not in {".py", ".ts", ".vue"}:
                continue
            if "__tests__" in path.parts or path.name.endswith(".spec.ts"):
                continue
            content = path.read_text(encoding="utf-8", errors="replace")
            matches = hardcoded_rate_pattern.findall(content)
            assert not matches, f"Found hardcoded rate limit constant in {path}: {matches}"
