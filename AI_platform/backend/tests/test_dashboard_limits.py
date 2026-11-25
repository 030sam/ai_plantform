import pytest
from unittest.mock import AsyncMock, MagicMock
from app.models.api_keys import APIKey
from app.api.dashboard import get_dashboard_limits
from app.services.rate_limiter import RateLimiterService
from app.services.limit_reference import LimitReferenceService


def test_gemini_reference_specs_integrity():
    """驗證 Gemini 規格在 provider_limits.reference.json 之完整性 (D-013)"""
    service = LimitReferenceService()
    p_info = service.get_provider_facts("gemini")
    assert p_info is not None
    assert "facts" in p_info
    assert p_info["facts"]["limits_scope"] == "project"
    assert "rpd_reset_timezone" in p_info["facts"]

    t1 = service.get_tier_spec("gemini", "tier1")
    assert t1 is not None
    assert t1["spend_limit_per_10min_usd"] == 10


@pytest.mark.asyncio
async def test_rate_limiter_service_with_default_baseline():
    """驗證 RateLimiterService 在相容 default_limits 傳入時的運作"""
    mock_db = AsyncMock()

    # 1. Profile 查無設定
    mock_prof_res = MagicMock()
    mock_prof_res.scalars().first.return_value = None

    # 2. 60秒統計：使用 3 次 RPM，2500 TPM
    mock_row_60s = MagicMock()
    mock_row_60s.rpm_used = 3
    mock_row_60s.tpm_used = 2500
    mock_60s_res = MagicMock()
    mock_60s_res.first.return_value = mock_row_60s

    # 3. RPD 統計：使用 15 次
    mock_rpd_res = MagicMock()
    mock_rpd_res.scalar_one.return_value = 15

    # 4. 429 統計：無
    mock_429_res = MagicMock()
    mock_429_res.scalars().first.return_value = None

    mock_db.execute.side_effect = [
        mock_prof_res,
        mock_60s_res,
        mock_rpd_res,
        mock_429_res,
    ]

    service = RateLimiterService(mock_db)
    default_baseline = {"rpm": 15, "tpm": 1000000, "rpd": 1500}
    limits = await service.calculate_limits(
        api_key_id=1,
        model="gemini-2.5-flash",
        default_limits=default_baseline
    )

    # RPM 驗證
    assert limits["rpm"]["limit"] == 15
    assert limits["rpm"]["used"] == 3
    assert limits["rpm"]["remaining"] == 12
    assert limits["rpm"]["status"] == "ok"
    # TPM 驗證
    assert limits["tpm"]["limit"] == 1000000
    assert limits["tpm"]["used"] == 2500
    # RPD 驗證
    assert limits["rpd"]["limit"] == 1500
    assert limits["rpd"]["used"] == 15


@pytest.mark.asyncio
async def test_get_dashboard_limits_active_model_and_card_structure():
    """驗證 get_dashboard_limits 在傳入 active_model 時之標記與卡片結構 (D-013)"""
    mock_db = AsyncMock()

    # 模擬 API Key 清單
    mock_key = APIKey(
        alias="我的 Gemini 免費金鑰",
        provider="gemini",
        key_last4="1234",
        billing_mode="free"
    )
    mock_key.id = 1
    mock_key.deleted_at = None

    async def mock_execute(stmt):
        stmt_str = str(stmt).lower()
        mock_res = MagicMock()

        if "from api_keys" in stmt_str:
            mock_res.scalars.return_value.all.return_value = [mock_key]
            return mock_res

        if "from rate_limit_profiles" in stmt_str:
            mock_res.scalars.return_value.all.return_value = []
            mock_res.scalars.return_value.first.return_value = None
            return mock_res

        if "from usage_logs" in stmt_str:
            if "order by usage_logs.created_at desc" in stmt_str and "limit" in stmt_str and "status" not in stmt_str:
                mock_res.scalar_one_or_none.return_value = "gemini-2.5-flash"
                return mock_res
            if "status = 'failed'" in stmt_str or "status" in stmt_str:
                mock_res.scalars.return_value.all.return_value = []
                return mock_res
            if "429" in stmt_str:
                mock_res.scalars.return_value.first.return_value = None
                return mock_res
            if "rpm_used" in stmt_str:
                mock_res.first.return_value = MagicMock(rpm_used=0, tpm_used=0)
                return mock_res
            if "count(usage_logs.id)" in stmt_str:
                mock_res.scalar_one.return_value = 0
                return mock_res

        mock_res.scalar_one_or_none.return_value = None
        mock_res.scalars.return_value.all.return_value = []
        mock_res.scalars.return_value.first.return_value = None
        mock_res.scalar_one.return_value = 0
        mock_res.first.return_value = MagicMock(rpm_used=0, tpm_used=0)
        return mock_res

    mock_db.execute.side_effect = mock_execute

    result = await get_dashboard_limits(
        active_model="gemini-2.5-flash",
        include_deleted=False,
        db=mock_db
    )

    assert "cards" in result
    cards = result["cards"]
    assert len(cards) >= 1

    # 檢視當前選擇模型卡片
    flash_card = next(c for c in cards if c["model"] == "gemini-2.5-flash")
    assert flash_card["is_current_active"] is True
    assert flash_card["is_recent_used"] is True
    assert flash_card["mode"] == "free"
    assert "windows" in flash_card
    assert flash_card["windows"]["rpm"]["source"] == "reference_verified"
    assert flash_card["windows"]["rpm"]["limit"] == 5
    assert flash_card["windows"]["tpm"]["limit"] == 250000
    assert flash_card["windows"]["rpd"]["limit"] == 20


@pytest.mark.asyncio
async def test_clear_dashboard_errors_endpoints():
    """驗證清除單筆與批次清除儀表板錯誤紀錄端點 (保留 UsageLog 用量統計)"""
    from app.api.dashboard import clear_single_dashboard_error, clear_dashboard_errors
    from app.models.usage_logs import UsageLog

    mock_db = AsyncMock()
    log_row = UsageLog(
        api_key_id=1,
        model="gemini-2.5-flash",
        status="failed",
        http_status=429,
        error_code="RATE_LIMITED",
        error_message="429 Resource exhausted",
    )
    log_row.id = 42
    mock_db.get.return_value = log_row

    res_single = await clear_single_dashboard_error(42, db=mock_db)
    assert res_single == {"cleared": 1, "id": 42}
    assert log_row.error_code is None
    assert log_row.error_message is None
    mock_db.commit.assert_awaited()

    mock_exec_res = MagicMock()
    mock_exec_res.rowcount = 3
    mock_db.execute.return_value = mock_exec_res
    res_batch = await clear_dashboard_errors(api_key_id=1, model="gemini-2.5-flash", db=mock_db)
    assert res_batch == {"cleared": 3}
