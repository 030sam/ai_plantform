import pytest
from unittest.mock import AsyncMock, MagicMock
from app.api.dashboard import get_dashboard_limits
from app.models.api_keys import APIKey
from app.models.rate_limit_profiles import RateLimitProfile


@pytest.mark.asyncio
async def test_free_and_paid_mode_switch_t20():
    """
    T-20: 免費／付費模式切換與使用量測試
    1. free: 回傳三視窗
    2. paid: 回傳使用量 (tokens, usd, 10分鐘支出, 軟/硬上限進度)
    3. tier 不一致時回傳 tier_mismatch_warning
    """
    mock_db = AsyncMock()

    # 1. 建立 Free Key 與 Paid Key
    free_key = APIKey(
        alias="測試免費金鑰",
        provider="gemini",
        key_last4="1111",
        billing_mode="free"
    )
    free_key.id = 1
    free_key.deleted_at = None

    paid_key = APIKey(
        alias="測試付費金鑰",
        provider="gemini",
        key_last4="2222",
        billing_mode="paid",
        soft_limit_usd=5.0,
        hard_limit_usd=10.0
    )
    paid_key.id = 2
    paid_key.deleted_at = None

    # Key 1 (free) 的 RateLimitProfile 設定為 tier1 (產生不一致警告)
    mismatch_prof = RateLimitProfile(
        api_key_id=1,
        model="gemini-2.5-flash",
        tier="tier1",
        rpm=None,
        tpm=None,
        rpd=None
    )

    async def mock_execute(stmt):
        stmt_str = str(stmt).lower()
        mock_res = MagicMock()

        # 1. API Keys 列表
        if "from api_keys" in stmt_str:
            mock_res.scalars.return_value.all.return_value = [free_key, paid_key]
            return mock_res

        # 2. RateLimitProfile 查詢
        if "from rate_limit_profiles" in stmt_str:
            if "select rate_limit_profiles.model" in stmt_str:
                mock_res.scalars.return_value.all.return_value = ["gemini-2.5-flash"]
                mock_res.scalars.return_value.first.return_value = None
                return mock_res
            
            try:
                compiled = stmt.compile()
                binds = compiled.params
            except Exception:
                binds = {}

            key_id = binds.get("api_key_id_1")
            model_name = binds.get("model_1")

            if key_id == 1 and (model_name == "gemini-2.5-flash" or model_name is None):
                mock_res.scalars.return_value.first.return_value = mismatch_prof
            else:
                mock_res.scalars.return_value.first.return_value = None
            mock_res.scalars.return_value.all.return_value = []
            return mock_res

        # 3. UsageLog 查詢
        if "from usage_logs" in stmt_str:
            # 最近使用的模型
            if "order by usage_logs.created_at desc" in stmt_str and "limit" in stmt_str and "status" not in stmt_str:
                mock_res.scalar_one_or_none.return_value = "gemini-2.5-flash"
                return mock_res

            # 最近錯誤記錄
            if "status = 'failed'" in stmt_str or "status = :status_1" in stmt_str or "status" in stmt_str:
                mock_res.scalars.return_value.all.return_value = []
                return mock_res

            # 429 查詢
            if "429" in stmt_str:
                mock_res.scalars.return_value.first.return_value = None
                return mock_res

            # 60s RPM / TPM
            if "rpm_used" in stmt_str or ("count(usage_logs.id)" in stmt_str and "input_tokens" in stmt_str):
                row = MagicMock(rpm_used=1, tpm_used=100)
                mock_res.first.return_value = row
                return mock_res

            # 10 分鐘支出 (只有 estimated_cost 沒有 total_tokens)
            if "estimated_cost" in stmt_str and "total_tokens" not in stmt_str:
                mock_res.scalar_one.return_value = 0.20
                return mock_res

            # 付費總使用量 (total_tokens, estimated_cost)
            if "total_tokens" in stmt_str:
                mock_res.first.return_value = (15000, 0.75)
                return mock_res

            # RPD 請求總數
            if "count(usage_logs.id)" in stmt_str:
                mock_res.scalar_one.return_value = 5
                return mock_res

        # 預設備援
        mock_res.scalar_one_or_none.return_value = None
        mock_res.scalars.return_value.all.return_value = []
        mock_res.scalars.return_value.first.return_value = None
        mock_res.scalar_one.return_value = 0
        mock_res.first.return_value = MagicMock(rpm_used=0, tpm_used=0)
        return mock_res

    mock_db.execute.side_effect = mock_execute

    res = await get_dashboard_limits(active_model="gemini-2.5-flash", db=mock_db)
    cards = res["cards"]
    assert len(cards) >= 2

    # 檢視 Key 1 (Free)
    card_free = next(c for c in cards if c["api_key_id"] == 1)
    assert card_free["mode"] == "free"
    assert card_free["tier_mismatch_warning"] is not None
    assert "配置衝突" in card_free["tier_mismatch_warning"]
    assert card_free["usage"] is None  # free 模式不顯示付費 usage 視圖

    # 檢視 Key 2 (Paid)
    card_paid = next(c for c in cards if c["api_key_id"] == 2)
    assert card_paid["mode"] == "paid"
    assert card_paid["usage"] is not None
    assert card_paid["usage"]["tokens"] == 15000
    assert card_paid["usage"]["usd"] == 0.75
    assert card_paid["usage"]["spend_10min_usd"] == 0.2
    assert card_paid["usage"]["soft_limit_progress"] == 0.15  # 0.75 / 5.0 = 0.15
    assert card_paid["usage"]["hard_limit_progress"] == 0.075 # 0.75 / 10.0 = 0.075
