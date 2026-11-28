import pytest
from unittest.mock import AsyncMock, MagicMock
from app.services.rate_limiter import RateLimiterService
from app.models.rate_limit_profiles import RateLimitProfile


@pytest.mark.asyncio
async def test_unverified_reference_not_enforced_t21():
    """
    T-21: 未驗證值不得強制
    - unverified 的數字：只顯示，狀態為 reference_only
    - 不產生 warning 或 exhausted 狀態 (即使使用量超過 80% 或 100%)
    - 即使開啟「本機預先阻擋」(preblock_enabled=True) 也不阻擋請求
    - 相對地，verified 與使用者設定的數字在超過額度時會進入 exhausted 且在預先阻擋開啟時阻擋
    """
    mock_db = AsyncMock()
    service = RateLimiterService(mock_db)

    # 模擬使用量：RPM 已用 25 次 (超過預期的 limit=20)
    mock_row_over = MagicMock(rpm_used=25, tpm_used=120000)
    mock_60s_over = MagicMock(first=lambda: mock_row_over)
    mock_rpd = MagicMock(scalar_one=lambda: 150)
    mock_no_429 = MagicMock(scalars=lambda: MagicMock(first=lambda: None))

    # -------------------------------------------------------------------------
    # 測試情境 1: 參考檔 unverified，使用量 25 > 上限 20 (125%)
    # -------------------------------------------------------------------------
    mock_db.execute.side_effect = [
        MagicMock(scalars=lambda: MagicMock(first=lambda: None)),  # 無使用者 profile
        mock_60s_over,
        mock_rpd,
        mock_no_429
    ]

    unverified_ref = {
        "rpm": 20,
        "tpm": 100000,
        "rpd": 100,
        "confidence": "unverified",
        "verified_at": None
    }

    limits_unverified = await service.calculate_limits(1, "gemini-test-model", ref_model_info=unverified_ref)

    # 驗證狀態為 reference_only，絕不為 warning 或 exhausted
    assert limits_unverified["rpm"]["source"] == "reference_unverified"
    assert limits_unverified["rpm"]["status"] == "reference_only"
    assert limits_unverified["rpm"]["status"] not in ("warning", "exhausted")

    # 驗證即使啟用「本機預先阻擋」，也不阻擋
    assert service.should_block(limits_unverified, preblock_enabled=True) is False
    assert service.should_block(limits_unverified, preblock_enabled=False) is False

    # -------------------------------------------------------------------------
    # 測試情境 2: 參考檔 verified，使用量 25 > 上限 20
    # -------------------------------------------------------------------------
    mock_db.execute.side_effect = [
        MagicMock(scalars=lambda: MagicMock(first=lambda: None)),
        mock_60s_over,
        mock_rpd,
        mock_no_429
    ]

    verified_ref = {
        "rpm": 20,
        "tpm": 100000,
        "rpd": 100,
        "confidence": "verified",
        "verified_at": "2026-11-24"
    }

    limits_verified = await service.calculate_limits(1, "gemini-test-model", ref_model_info=verified_ref)

    # 驗證 verified 進入 exhausted
    assert limits_verified["rpm"]["source"] == "reference_verified"
    assert limits_verified["rpm"]["status"] == "exhausted"

    # 驗證預先阻擋關閉時不阻擋，開啟時阻擋
    assert service.should_block(limits_verified, preblock_enabled=False) is False
    assert service.should_block(limits_verified, preblock_enabled=True) is True

    # -------------------------------------------------------------------------
    # 測試情境 3: 使用者自訂 Profile，使用量 25 > 上限 20
    # -------------------------------------------------------------------------
    user_prof = RateLimitProfile(
        api_key_id=1,
        model="gemini-test-model",
        rpm=20,
        tpm=100000,
        rpd=100
    )
    mock_db.execute.side_effect = [
        MagicMock(scalars=lambda: MagicMock(first=lambda: user_prof)),
        mock_60s_over,
        mock_rpd,
        mock_no_429
    ]

    limits_user = await service.calculate_limits(1, "gemini-test-model", ref_model_info=unverified_ref)

    # 驗證使用者設定優先且超過時為 exhausted
    assert limits_user["rpm"]["source"] == "user"
    assert limits_user["rpm"]["status"] == "exhausted"
    assert service.should_block(limits_user, preblock_enabled=True) is True

    # -------------------------------------------------------------------------
    # 測試情境 4: 上游 429 發生時，unverified 依然保持 reference_only
    # -------------------------------------------------------------------------
    # P-17：只有明確為每日額度的 429 才會標記 rpd
    mock_429_event = MagicMock(
        created_at="2026-11-24T10:00:00Z",
        error_code="QUOTA_EXHAUSTED",
        error_message="Quota exceeded for quotaId: GenerateRequestsPerDayPerProjectPerModel-FreeTier",
    )
    mock_with_429 = MagicMock(scalars=lambda: MagicMock(first=lambda: mock_429_event))

    mock_db.execute.side_effect = [
        MagicMock(scalars=lambda: MagicMock(first=lambda: None)),
        mock_60s_over,
        mock_rpd,
        mock_with_429
    ]

    limits_with_429 = await service.calculate_limits(1, "gemini-test-model", ref_model_info=unverified_ref)
    assert limits_with_429["rpd"]["status"] == "reference_only"
    assert "rpd" in limits_with_429["suspected_exhausted"]
    assert service.should_block(limits_with_429, preblock_enabled=True) is False
