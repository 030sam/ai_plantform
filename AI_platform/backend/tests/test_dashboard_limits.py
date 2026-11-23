import pytest
from unittest.mock import AsyncMock, MagicMock
from app.models.api_keys import APIKey
from app.api.dashboard import get_dashboard_limits, GEMINI_TIER_SPECS
from app.services.rate_limiter import RateLimiterService


def test_gemini_tier_specs_integrity():
    """驗證 Gemini 各核心模型的免費與付費基準規格對照表結構完整性"""
    required_models = [
        "gemini-2.5-flash",
        "gemini-2.5-pro",
        "gemini-2.0-flash",
        "gemini-2.0-flash-lite",
        "gemini-1.5-pro",
        "gemini-1.5-flash",
    ]
    for model in required_models:
        assert model in GEMINI_TIER_SPECS
        spec = GEMINI_TIER_SPECS[model]
        # 驗證免費配額
        assert "free" in spec
        assert spec["free"]["rpm"] > 0
        assert spec["free"]["tpm"] > 0
        assert spec["free"]["rpd"] > 0
        # 驗證付費配額與隱私
        assert "paid" in spec
        assert spec["paid"]["rpm"] >= spec["free"]["rpm"]
        assert spec["paid"]["tpm"] >= spec["free"]["tpm"]
        assert "零數據訓練" in spec["paid"]["privacy"]


@pytest.mark.asyncio
async def test_rate_limiter_service_with_default_baseline():
    """驗證 RateLimiterService 在未設定 Profile 時能正確回退至官方基準配額"""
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
    # 傳入 Gemini 2.5 Flash 的官方免費基準：15 RPM, 1,000,000 TPM, 1,500 RPD
    default_baseline = {"rpm": 15, "tpm": 1000000, "rpd": 1500}
    limits = await service.calculate_limits(
        api_key_id=1,
        model="gemini-2.5-flash",
        default_limits=default_baseline
    )

    assert limits["is_default_baseline"] is True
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
async def test_get_dashboard_limits_active_model_and_paid_tier():
    """驗證 get_dashboard_limits 在傳入 active_model 時之標記與付費欄位"""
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

    mock_keys_res = MagicMock()
    mock_keys_res.scalars().all.return_value = [mock_key]

    # 模擬最近使用模型為 gemini-2.5-flash
    mock_recent_res = MagicMock()
    mock_recent_res.scalar_one_or_none.return_value = "gemini-2.5-flash"

    # 模擬無額外 Profile
    mock_prof_res = MagicMock()
    mock_prof_res.scalars().all.return_value = []

    # 模擬各模型 calculate_limits 內部查詢
    mock_empty_profile = MagicMock()
    mock_empty_profile.scalars().first.return_value = None

    mock_empty_60s = MagicMock()
    mock_row = MagicMock()
    mock_row.rpm_used = 0
    mock_row.tpm_used = 0
    mock_empty_60s.first.return_value = mock_row

    mock_empty_rpd = MagicMock()
    mock_empty_rpd.scalar_one.return_value = 0

    mock_empty_429 = MagicMock()
    mock_empty_429.scalars().first.return_value = None

    mock_empty_errors = MagicMock()
    mock_empty_errors.scalars().all.return_value = []

    # 設定 execute 的傳回隊列
    execute_side_effects = [
        mock_keys_res,
        mock_recent_res,
        mock_prof_res,
    ]
    # 為每個模型注入 5 個查詢 (profile, 60s, rpd, 429, errors)
    for _ in range(10):
        execute_side_effects.extend([
            mock_empty_profile,
            mock_empty_60s,
            mock_empty_rpd,
            mock_empty_429,
            mock_empty_errors,
        ])
    mock_db.execute.side_effect = execute_side_effects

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

    # 檢視付費欄位 (paid_tier_specs)
    assert flash_card["paid_tier_specs"] is not None
    assert flash_card["paid_tier_specs"]["rpm"] == 1000
    assert flash_card["paid_tier_specs"]["tpm"] == 4000000
    assert "零數據訓練" in flash_card["paid_tier_specs"]["privacy"]
