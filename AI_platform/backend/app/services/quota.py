import datetime
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.api_keys import APIKey
from app.models.usage_logs import UsageLog
from app.services.usage import resolve_model_pricing


def get_taipei_month_start_utc(now_utc: Optional[datetime.datetime] = None) -> datetime.datetime:
    """計算當月日曆月起算時間（Asia/Taipei 午夜轉 UTC）。"""
    tz_tpe = ZoneInfo("Asia/Taipei")
    current = now_utc or datetime.datetime.now(datetime.timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=datetime.timezone.utc)
    now_tpe = current.astimezone(tz_tpe)
    month_start_tpe = now_tpe.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return month_start_tpe.astimezone(datetime.timezone.utc)


async def check_key_quota(
    db: AsyncSession,
    key_obj: Optional[APIKey],
    model: str,
    now_utc: Optional[datetime.datetime] = None,
) -> Dict[str, Any]:
    """
    送往上游前執行付費 Key 當月軟／硬上限與未知單價防呆檢查 (P1-25)。
    - free Key 與無綁定金鑰之本機端點不套用金額 / Token 上限與 PRICE_UNKNOWN。
    - 週期：當月累計（Asia/Taipei 日曆月），計入 usage_logs（含 aborted 估算值）。
    """
    if key_obj is None or (key_obj.billing_mode or "free").lower() != "paid":
        return {
            "blocked": False,
            "code": None,
            "http_status": 200,
            "message": None,
            "warnings": [],
            "used_tokens": 0,
            "used_usd": 0.0,
            "details": {},
        }

    month_start_utc = get_taipei_month_start_utc(now_utc)
    stmt = select(
        func.coalesce(func.sum(UsageLog.total_tokens), 0),
        func.coalesce(func.sum(UsageLog.estimated_cost), 0.0),
    ).where(
        UsageLog.api_key_id == key_obj.id,
        UsageLog.created_at >= month_start_utc,
    )
    res = await db.execute(stmt)
    row = res.first()
    used_tokens = int(row[0]) if row else 0
    used_usd = float(row[1]) if row else 0.0

    # 1. 硬上限檢查（Token 與 USD 任一達到即阻擋，不進入 SSE、不呼叫上游）
    if key_obj.hard_limit_tokens is not None and used_tokens >= key_obj.hard_limit_tokens:
        return {
            "blocked": True,
            "code": "QUOTA_HARD_LIMIT",
            "http_status": 403,
            "message": (
                f"已達當月 Token 硬上限（{used_tokens:,} / {key_obj.hard_limit_tokens:,} Tokens），"
                "系統已拒絕送出請求以避免產生超額費用。"
            ),
            "warnings": [],
            "used_tokens": used_tokens,
            "used_usd": used_usd,
            "details": {
                "limit_type": "tokens",
                "used": used_tokens,
                "limit": key_obj.hard_limit_tokens,
                "month_start_utc": month_start_utc.isoformat(),
            },
        }

    hard_usd = float(key_obj.hard_limit_usd) if key_obj.hard_limit_usd is not None else None
    if hard_usd is not None and used_usd >= hard_usd:
        return {
            "blocked": True,
            "code": "QUOTA_HARD_LIMIT",
            "http_status": 403,
            "message": (
                f"已達當月費用硬上限（${used_usd:.4f} / ${hard_usd:.4f} USD），"
                "系統已拒絕送出請求以避免產生超額費用。"
            ),
            "warnings": [],
            "used_tokens": used_tokens,
            "used_usd": used_usd,
            "details": {
                "limit_type": "usd",
                "used": round(used_usd, 6),
                "limit": hard_usd,
                "month_start_utc": month_start_utc.isoformat(),
            },
        }

    # 2. 未知價格防呆：付費 Key 若設有金額上限且查無模型單價，預設拒絕送出 (allow_unknown_price=False)
    soft_usd = float(key_obj.soft_limit_usd) if key_obj.soft_limit_usd is not None else None
    has_usd_cap = (soft_usd is not None) or (hard_usd is not None)
    allow_unknown = bool(getattr(key_obj, "allow_unknown_price", False))
    if has_usd_cap and not allow_unknown:
        pricing = await resolve_model_pricing(db, model)
        if pricing is None:
            return {
                "blocked": True,
                "code": "PRICE_UNKNOWN",
                "http_status": 403,
                "message": (
                    f"無法確認金額上限，請先設定模型單價（{model}），"
                    "或於金鑰設定中開啟「允許未知單價照常送出」。"
                ),
                "warnings": [],
                "used_tokens": used_tokens,
                "used_usd": used_usd,
                "details": {
                    "model": model,
                    "allow_unknown_price": False,
                },
            }

    # 3. 軟上限檢查（不阻擋，於串流 meta 之後送出 SSE warning）
    warnings: List[Dict[str, Any]] = []
    if key_obj.soft_limit_tokens is not None and used_tokens >= key_obj.soft_limit_tokens:
        warnings.append({
            "code": "QUOTA_SOFT_LIMIT",
            "window": "monthly_tokens",
            "used": used_tokens,
            "limit": key_obj.soft_limit_tokens,
            "message": (
                f"⚠️ 已達當月 Token 軟上限（{used_tokens:,} / {key_obj.soft_limit_tokens:,}），"
                "對話照常進行，請留意額度消耗。"
            ),
        })

    if soft_usd is not None and used_usd >= soft_usd:
        warnings.append({
            "code": "QUOTA_SOFT_LIMIT",
            "window": "monthly_usd",
            "used": round(used_usd, 6),
            "limit": soft_usd,
            "message": (
                f"⚠️ 已達當月費用軟上限（${used_usd:.4f} / ${soft_usd:.4f} USD），"
                "對話照常進行，請留意費用消耗。"
            ),
        })

    return {
        "blocked": False,
        "code": None,
        "http_status": 200,
        "message": None,
        "warnings": warnings,
        "used_tokens": used_tokens,
        "used_usd": used_usd,
        "details": {},
    }


async def check_projected_quota(
    db: AsyncSession,
    key_obj: Optional[APIKey],
    model: str,
    projected_tokens_high: int = 0,
    projected_usd_high: Optional[float] = None,
) -> Dict[str, Any]:
    """
    整合 P1-25 check_key_quota 與 P-09/P2-06/P2-08「已用量 + 本次預估高值 >= 硬上限」檢查。
    """
    base_res = await check_key_quota(db, key_obj, model)
    if base_res["blocked"]:
        return base_res

    if key_obj is None or (key_obj.billing_mode or "free").lower() != "paid":
        return base_res

    used_tokens = int(base_res.get("used_tokens", 0))
    used_usd = float(base_res.get("used_usd", 0.0))

    if key_obj.hard_limit_tokens is not None and (used_tokens + projected_tokens_high) >= key_obj.hard_limit_tokens:
        return {
            "blocked": True,
            "code": "QUOTA_HARD_LIMIT",
            "http_status": 403,
            "message": (
                f"已用量加上本次預估（{used_tokens:,} + {projected_tokens_high:,}）"
                f"將超過當月 Token 硬上限（{key_obj.hard_limit_tokens:,}），已拒絕執行。"
            ),
            "warnings": [],
            "used_tokens": used_tokens,
            "used_usd": used_usd,
            "details": {
                "limit_type": "tokens",
                "used": used_tokens,
                "projected": projected_tokens_high,
                "limit": key_obj.hard_limit_tokens,
            },
        }

    hard_usd = float(key_obj.hard_limit_usd) if key_obj.hard_limit_usd is not None else None
    if hard_usd is not None and projected_usd_high is not None:
        if (used_usd + float(projected_usd_high)) >= hard_usd:
            return {
                "blocked": True,
                "code": "QUOTA_HARD_LIMIT",
                "http_status": 403,
                "message": (
                    f"已用量加上本次預估費用（${used_usd:.4f} + ${projected_usd_high:.4f}）"
                    f"將超過當月費用硬上限（${hard_usd:.4f} USD），已拒絕執行。"
                ),
                "warnings": [],
                "used_tokens": used_tokens,
                "used_usd": used_usd,
                "details": {
                    "limit_type": "usd",
                    "used": round(used_usd, 6),
                    "projected": round(float(projected_usd_high), 6),
                    "limit": hard_usd,
                },
            }

    return base_res
