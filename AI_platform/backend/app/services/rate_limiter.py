import datetime
from zoneinfo import ZoneInfo
from typing import Dict, Any, List, Optional
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.usage_logs import UsageLog
from app.models.rate_limit_profiles import RateLimitProfile
from app.models.api_keys import APIKey


class RateLimiterService:
    """
    Rate Limit 本機估算與監控服務 (P1-16, 依 06-spec-amendments.md §B)
    - RPM: 最近 60 秒內請求數
    - TPM: 最近 60 秒內輸入 (input) Token 總和
    - RPD: 自最近一次太平洋時間午夜 (America/Los_Angeles) 起請求數
    - 狀態判定：ok (<80%), warning (>=80%), exhausted (>=100% 或有 429), unconfigured (上限為 NULL)
    """
    def __init__(self, db: AsyncSession):
        self.db = db

    @staticmethod
    def get_pacific_midnight() -> datetime.datetime:
        """計算最近一次美國太平洋時間 (America/Los_Angeles) 的午夜 UTC 時間點"""
        tz = ZoneInfo("America/Los_Angeles")
        now_pt = datetime.datetime.now(tz)
        midnight_pt = now_pt.replace(hour=0, minute=0, second=0, microsecond=0)
        # 轉換為 UTC
        return midnight_pt.astimezone(datetime.timezone.utc)

    @staticmethod
    def get_next_pacific_midnight() -> datetime.datetime:
        """計算下一次太平洋時間午夜 UTC 時間點 (用於 RPD 重置倒數)"""
        tz = ZoneInfo("America/Los_Angeles")
        now_pt = datetime.datetime.now(tz)
        tomorrow_pt = (now_pt + datetime.timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        return tomorrow_pt.astimezone(datetime.timezone.utc)

    async def calculate_limits(
        self,
        api_key_id: int,
        model: str,
        default_limits: Optional[Dict[str, Optional[int]]] = None
    ) -> Dict[str, Any]:
        now_utc = datetime.datetime.now(datetime.timezone.utc)
        one_min_ago = now_utc - datetime.timedelta(seconds=60)
        pt_midnight_utc = self.get_pacific_midnight()

        # 1. 取得設定檔 (RateLimitProfile)
        stmt_prof = select(RateLimitProfile).where(
            RateLimitProfile.api_key_id == api_key_id,
            RateLimitProfile.model == model
        )
        prof_res = await self.db.execute(stmt_prof)
        profile = prof_res.scalars().first()

        defaults = default_limits or {}
        rpm_limit = profile.rpm if (profile and profile.rpm is not None) else defaults.get("rpm")
        tpm_limit = profile.tpm if (profile and profile.tpm is not None) else defaults.get("tpm")
        rpd_limit = profile.rpd if (profile and profile.rpd is not None) else defaults.get("rpd")
        is_default_baseline = (profile is None or (profile.rpm is None and profile.tpm is None and profile.rpd is None)) and bool(defaults)

        # 2. 統計最近 60 秒的 RPM 與 TPM (只計 input_tokens)
        stmt_60s = select(
            func.count(UsageLog.id).label("rpm_used"),
            func.coalesce(func.sum(UsageLog.input_tokens), 0).label("tpm_used")
        ).where(
            UsageLog.api_key_id == api_key_id,
            UsageLog.model == model,
            UsageLog.created_at >= one_min_ago
        )
        res_60s = await self.db.execute(stmt_60s)
        row_60s = res_60s.first()
        rpm_used = row_60s.rpm_used if row_60s else 0
        tpm_used = int(row_60s.tpm_used) if row_60s else 0

        # 3. 統計 RPD (自太平洋午夜起的請求數)
        stmt_rpd = select(func.count(UsageLog.id)).where(
            UsageLog.api_key_id == api_key_id,
            UsageLog.model == model,
            UsageLog.created_at >= pt_midnight_utc
        )
        res_rpd = await self.db.execute(stmt_rpd)
        rpd_used = res_rpd.scalar_one() or 0

        # 4. 檢查最近是否有 429 錯誤
        stmt_429 = select(UsageLog).where(
            UsageLog.api_key_id == api_key_id,
            UsageLog.model == model,
            UsageLog.http_status == 429,
            UsageLog.created_at >= pt_midnight_utc
        ).order_by(UsageLog.created_at.desc()).limit(1)
        res_429 = await self.db.execute(stmt_429)
        last_429 = res_429.scalars().first()

        def compute_status(used: int, limit: Optional[int]) -> tuple[str, Optional[int]]:
            if limit is None:
                return "unconfigured", None
            remaining = max(limit - used, 0)
            if used >= limit:
                return "exhausted", remaining
            elif used / limit >= 0.8:
                return "warning", remaining
            return "ok", remaining

        rpm_status, rpm_rem = compute_status(rpm_used, rpm_limit)
        tpm_status, tpm_rem = compute_status(tpm_used, tpm_limit)
        rpd_status, rpd_rem = compute_status(rpd_used, rpd_limit)

        suspected = []
        if last_429:
            suspected.append("rpd")
            rpd_status = "exhausted"

        next_reset_utc = self.get_next_pacific_midnight()
        # 換算為台北時間 (UTC+8) 本機顯示
        tz_local = ZoneInfo("Asia/Taipei")
        next_reset_local = next_reset_utc.astimezone(tz_local)

        return {
            "rpm": {"used": rpm_used, "limit": rpm_limit, "remaining": rpm_rem, "status": rpm_status},
            "tpm": {"used": tpm_used, "limit": tpm_limit, "remaining": tpm_rem, "status": tpm_status},
            "rpd": {
                "used": rpd_used,
                "limit": rpd_limit,
                "remaining": rpd_rem,
                "status": rpd_status,
                "resets_at_utc": next_reset_utc.isoformat(),
                "resets_at_local": next_reset_local.isoformat()
            },
            "suspected_exhausted": suspected,
            "is_default_baseline": is_default_baseline
        }
