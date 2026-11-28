import datetime
from zoneinfo import ZoneInfo
from typing import Dict, Any, List, Optional, Tuple
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.usage_logs import UsageLog
from app.models.rate_limit_profiles import RateLimitProfile
from app.models.api_keys import APIKey


class RateLimiterService:
    """
    Rate Limit 本機估算與監控服務 (P1-16, P1-24, 依 06-spec-amendments.md §B.2.1)
    - 支援 4 級額度來源優先序 (D-013):
      1. 使用者設定 (rate_limit_profiles) -> source: "user"
      2. 參考檔 verified -> source: "reference_verified" (參與狀態計算)
      3. 參考檔 unverified -> source: "reference_unverified", status: "reference_only" (T-21 只顯示不阻擋)
      4. 未設定 -> source: "none", status: "unconfigured"
    - RPM: 最近 60 秒內請求數
    - TPM: 最近 60 秒內輸入 (input) Token 總和
    - RPD: 自最近一次太平洋時間午夜 (America/Los_Angeles) 起請求數
    """

    def __init__(self, db: AsyncSession):
        self.db = db

    @staticmethod
    def get_pacific_midnight() -> datetime.datetime:
        """計算最近一次美國太平洋時間 (America/Los_Angeles) 的午夜 UTC 時間點"""
        tz = ZoneInfo("America/Los_Angeles")
        now_pt = datetime.datetime.now(tz)
        midnight_pt = now_pt.replace(hour=0, minute=0, second=0, microsecond=0)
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
        ref_model_info: Optional[Dict[str, Any]] = None,
        default_limits: Optional[Dict[str, Optional[int]]] = None
    ) -> Dict[str, Any]:
        now_utc = datetime.datetime.now(datetime.timezone.utc)
        one_min_ago = now_utc - datetime.timedelta(seconds=60)
        pt_midnight_utc = self.get_pacific_midnight()

        # 1. 取得使用者設定檔 (RateLimitProfile)
        stmt_prof = select(RateLimitProfile).where(
            RateLimitProfile.api_key_id == api_key_id,
            RateLimitProfile.model == model
        )
        prof_res = await self.db.execute(stmt_prof)
        profile = prof_res.scalars().first()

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

        # 5. 解析四級優先序 (D-013, T-17, T-21)
        def resolve_limit(
            user_val: Optional[int],
            dimension: str
        ) -> Tuple[Optional[int], str, Optional[str], Optional[str]]:
            # (1) 使用者設定優先
            if user_val is not None:
                return user_val, "user", None, None

            # (2) 參考檔提供
            if ref_model_info and ref_model_info.get(dimension) is not None:
                conf = ref_model_info.get("confidence", "unknown")
                verified_at = ref_model_info.get("verified_at")
                val = ref_model_info.get(dimension)
                if conf == "verified":
                    return val, "reference_verified", None, verified_at
                elif conf == "unverified":
                    # unverified: 只顯示，不參與 warning / exhausted 狀態判定 (T-21)
                    return val, "reference_unverified", "reference_only", verified_at

            # (3) 兼顧向後相容的 default_limits 傳入
            if default_limits and default_limits.get(dimension) is not None:
                return default_limits.get(dimension), "reference_verified", None, None

            # (4) 未設定
            return None, "none", "unconfigured", None

        user_rpm = profile.rpm if profile else None
        user_tpm = profile.tpm if profile else None
        user_rpd = profile.rpd if profile else None

        rpm_limit, rpm_source, rpm_override, rpm_verified_at = resolve_limit(user_rpm, "rpm")
        tpm_limit, tpm_source, tpm_override, tpm_verified_at = resolve_limit(user_tpm, "tpm")
        rpd_limit, rpd_source, rpd_override, rpd_verified_at = resolve_limit(user_rpd, "rpd")

        def compute_status(used: int, limit: Optional[int], override_status: Optional[str]) -> Tuple[str, Optional[int]]:
            if override_status:
                rem = max(limit - used, 0) if limit is not None else None
                return override_status, rem
            if limit is None:
                return "unconfigured", None
            remaining = max(limit - used, 0)
            if used >= limit:
                return "exhausted", remaining
            elif used / limit >= 0.8:
                return "warning", remaining
            return "ok", remaining

        rpm_status, rpm_rem = compute_status(rpm_used, rpm_limit, rpm_override)
        tpm_status, tpm_rem = compute_status(tpm_used, tpm_limit, tpm_override)
        rpd_status, rpd_rem = compute_status(rpd_used, rpd_limit, rpd_override)

        suspected: List[str] = []
        if last_429:
            # P-17：不再把任何一次 429 都視為「每日額度用完」。
            # 依錯誤內容判斷是哪個視窗被觸發；只有明確為每日額度時才把 RPD 標為 exhausted。
            window_429 = self.classify_429_window(last_429, now_utc)
            if window_429 == "rpd":
                suspected.append("rpd")
                if rpd_status != "reference_only":
                    rpd_status = "exhausted"
            elif window_429 in ("rpm", "tpm"):
                suspected.append(window_429)

        next_reset_utc = self.get_next_pacific_midnight()
        tz_local = ZoneInfo("Asia/Taipei")
        next_reset_local = next_reset_utc.astimezone(tz_local)

        return {
            "rpm": {
                "used": rpm_used,
                "limit": rpm_limit,
                "remaining": rpm_rem,
                "status": rpm_status,
                "source": rpm_source,
                "source_verified_at": rpm_verified_at,
            },
            "tpm": {
                "used": tpm_used,
                "limit": tpm_limit,
                "remaining": tpm_rem,
                "status": tpm_status,
                "source": tpm_source,
                "source_verified_at": tpm_verified_at,
            },
            "rpd": {
                "used": rpd_used,
                "limit": rpd_limit,
                "remaining": rpd_rem,
                "status": rpd_status,
                "source": rpd_source,
                "source_verified_at": rpd_verified_at,
                "resets_at_utc": next_reset_utc.isoformat(),
                "resets_at_local": next_reset_local.isoformat()
            },
            "suspected_exhausted": suspected,
            "profile_tier": profile.tier if profile else None
        }

    @staticmethod
    def classify_429_window(last_429: Any, now_utc: Optional[datetime.datetime] = None) -> Optional[str]:
        """
        判斷最近一次 429 觸發的是哪個限流視窗（P-17）：
        - 錯誤訊息明確提到每日（PerDay / per day / daily）→ "rpd"
        - 明確提到每分鐘 Token（tokens per minute）→ "tpm"
        - 明確提到每分鐘（PerMinute / per minute）→ "rpm"
        - 無法判斷時：error_code 為 QUOTA_EXHAUSTED 視為 "rpd"（保守）；
          其餘只有發生在最近 60 秒內才視為 "rpm"，否則回傳 None（不影響任何視窗狀態）
        """
        now = now_utc or datetime.datetime.now(datetime.timezone.utc)
        code = str(getattr(last_429, "error_code", "") or "").upper()
        raw_msg = getattr(last_429, "error_message", "") or ""
        msg = raw_msg.lower() if isinstance(raw_msg, str) else ""
        compact = msg.replace(" ", "").replace("_", "").replace("-", "")

        if "perday" in compact or "daily" in msg or "requestsperday" in compact:
            return "rpd"
        if "tokensperminute" in compact or "inputtokensperminute" in compact:
            return "tpm"
        if "perminute" in compact:
            return "rpm"
        if code == "QUOTA_EXHAUSTED":
            return "rpd"

        created_at = getattr(last_429, "created_at", None)
        if isinstance(created_at, datetime.datetime):
            if created_at.tzinfo is None:
                created_at = created_at.replace(tzinfo=datetime.timezone.utc)
            if (now - created_at) <= datetime.timedelta(seconds=60):
                return "rpm"
        return None

    @staticmethod
    def should_block(limits_result: Dict[str, Any], preblock_enabled: bool = False) -> bool:
        """
        檢查是否應在本機預先阻擋請求 (依 06-spec-amendments.md §B.2.1, T-21):
        - 預設 preblock_enabled 為 False (不阻擋)
        - 若開啟 preblock_enabled:
          - 僅當 source 為 "user" 或 "reference_verified" 且 status 為 "exhausted" 時才阻擋
          - "reference_unverified" 狀態為 "reference_only"，絕不阻擋 (即使使用量超過參考值)
        """
        if not preblock_enabled:
            return False
        for dim in ["rpm", "tpm", "rpd"]:
            info = limits_result.get(dim)
            if not info or not isinstance(info, dict):
                continue
            # 若為未驗證參考值，一律不阻擋 (T-21)
            if info.get("source") == "reference_unverified" or info.get("status") == "reference_only":
                continue
            if info.get("status") == "exhausted":
                return True
        return False
