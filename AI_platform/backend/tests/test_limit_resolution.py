import pytest
from unittest.mock import AsyncMock, MagicMock
from app.services.rate_limiter import RateLimiterService
from app.models.rate_limit_profiles import RateLimitProfile


@pytest.mark.asyncio
async def test_limit_resolution_priority_t17():
    """
    T-17: 來源優先序測試
    使用者設定 > 參考 verified > 參考 unverified > 未設定
    同一模型同時存在多層來源時，依序取用且 source 標示正確
    """
    mock_db = AsyncMock()
    service = RateLimiterService(mock_db)

    # 模擬 60s 與 RPD 查詢為 0
    mock_row = MagicMock(rpm_used=0, tpm_used=0)
    mock_60s = MagicMock(first=lambda: mock_row)
    mock_rpd = MagicMock(scalar_one=lambda: 0)
    mock_429 = MagicMock(scalars=lambda: MagicMock(first=lambda: None))

    # -------------------------------------------------------------
    # 情境 1: 使用者有設定 Profile (最高優先)
    # -------------------------------------------------------------
    user_prof = RateLimitProfile(
        api_key_id=1,
        model="gemini-2.5-flash",
        rpm=50,
        tpm=200000,
        rpd=500
    )
    mock_db.execute.side_effect = [
        MagicMock(scalars=lambda: MagicMock(first=lambda: user_prof)),
        mock_60s,
        mock_rpd,
        mock_429
    ]

    ref_info = {
        "rpm": 15,
        "tpm": 1000000,
        "rpd": 1500,
        "confidence": "verified",
        "verified_at": "2026-11-24"
    }

    limits1 = await service.calculate_limits(1, "gemini-2.5-flash", ref_model_info=ref_info)
    assert limits1["rpm"]["limit"] == 50
    assert limits1["rpm"]["source"] == "user"
    assert limits1["tpm"]["limit"] == 200000
    assert limits1["tpm"]["source"] == "user"

    # -------------------------------------------------------------
    # 情境 2: 使用者未設定，取參考檔 verified (次高優先)
    # -------------------------------------------------------------
    mock_db.execute.side_effect = [
        MagicMock(scalars=lambda: MagicMock(first=lambda: None)),
        mock_60s,
        mock_rpd,
        mock_429
    ]
    limits2 = await service.calculate_limits(1, "gemini-2.5-flash", ref_model_info=ref_info)
    assert limits2["rpm"]["limit"] == 15
    assert limits2["rpm"]["source"] == "reference_verified"
    assert limits2["rpm"]["source_verified_at"] == "2026-11-24"
    assert limits2["rpm"]["status"] == "ok"

    # -------------------------------------------------------------
    # 情境 3: 參考檔為 unverified (第三優先，狀態為 reference_only)
    # -------------------------------------------------------------
    unverified_ref = {
        "rpm": 20,
        "tpm": 500000,
        "rpd": 1000,
        "confidence": "unverified",
        "verified_at": None
    }
    mock_db.execute.side_effect = [
        MagicMock(scalars=lambda: MagicMock(first=lambda: None)),
        mock_60s,
        mock_rpd,
        mock_429
    ]
    limits3 = await service.calculate_limits(1, "gemini-2.5-flash", ref_model_info=unverified_ref)
    assert limits3["rpm"]["limit"] == 20
    assert limits3["rpm"]["source"] == "reference_unverified"
    assert limits3["rpm"]["status"] == "reference_only"

    # -------------------------------------------------------------
    # 情境 4: 全無設定 (最低優先)
    # -------------------------------------------------------------
    mock_db.execute.side_effect = [
        MagicMock(scalars=lambda: MagicMock(first=lambda: None)),
        mock_60s,
        mock_rpd,
        mock_429
    ]
    limits4 = await service.calculate_limits(1, "gemini-2.5-flash", ref_model_info=None)
    assert limits4["rpm"]["limit"] is None
    assert limits4["rpm"]["source"] == "none"
    assert limits4["rpm"]["status"] == "unconfigured"
