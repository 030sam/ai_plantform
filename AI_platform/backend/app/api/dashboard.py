import datetime
from typing import List, Optional, Dict, Any
from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.database import get_db
from app.models.api_keys import APIKey
from app.models.usage_logs import UsageLog
from app.models.rate_limit_profiles import RateLimitProfile
from app.services.rate_limiter import RateLimiterService
from app.services.llm import MODEL_REGISTRY

router = APIRouter(prefix="/api/dashboard", tags=["Dashboard"])

# 官方 Gemini 免費與付費標準規格對照表
GEMINI_TIER_SPECS: Dict[str, Dict[str, Any]] = {
    "gemini-2.5-flash": {
        "name": "Gemini 2.5 Flash",
        "free": {"rpm": 15, "tpm": 1_000_000, "rpd": 1_500},
        "paid": {
            "rpm": 1_000,
            "tpm": 4_000_000,
            "rpd": "無每日上限 (Pay-as-you-go)",
            "privacy": "零數據訓練保證 (資料絕不用於模型訓練)",
            "pricing": "輸入 $0.075 / 1M，輸出 $0.30 / 1M"
        }
    },
    "gemini-2.5-pro": {
        "name": "Gemini 2.5 Pro",
        "free": {"rpm": 2, "tpm": 32_000, "rpd": 50},
        "paid": {
            "rpm": 360,
            "tpm": 2_000_000,
            "rpd": "無每日上限 (Pay-as-you-go)",
            "privacy": "零數據訓練保證 (資料絕不用於模型訓練)",
            "pricing": "輸入 $1.25 / 1M，輸出 $5.00 / 1M"
        }
    },
    "gemini-2.0-flash": {
        "name": "Gemini 2.0 Flash",
        "free": {"rpm": 15, "tpm": 1_000_000, "rpd": 1_500},
        "paid": {
            "rpm": 2_000,
            "tpm": 4_000_000,
            "rpd": "無每日上限 (Pay-as-you-go)",
            "privacy": "零數據訓練保證 (資料絕不用於模型訓練)",
            "pricing": "輸入 $0.10 / 1M，輸出 $0.40 / 1M"
        }
    },
    "gemini-2.0-flash-lite": {
        "name": "Gemini 2.0 Flash-Lite",
        "free": {"rpm": 30, "tpm": 1_000_000, "rpd": 1_500},
        "paid": {
            "rpm": 4_000,
            "tpm": 4_000_000,
            "rpd": "無每日上限 (Pay-as-you-go)",
            "privacy": "零數據訓練保證 (資料絕不用於模型訓練)",
            "pricing": "輸入 $0.075 / 1M，輸出 $0.30 / 1M"
        }
    },
    "gemini-1.5-pro": {
        "name": "Gemini 1.5 Pro",
        "free": {"rpm": 2, "tpm": 32_000, "rpd": 50},
        "paid": {
            "rpm": 360,
            "tpm": 2_000_000,
            "rpd": "無每日上限 (Pay-as-you-go)",
            "privacy": "零數據訓練保證 (資料絕不用於模型訓練)",
            "pricing": "輸入 $1.25 / 1M，輸出 $5.00 / 1M"
        }
    },
    "gemini-1.5-flash": {
        "name": "Gemini 1.5 Flash",
        "free": {"rpm": 15, "tpm": 1_000_000, "rpd": 1_500},
        "paid": {
            "rpm": 1_000,
            "tpm": 4_000_000,
            "rpd": "無每日上限 (Pay-as-you-go)",
            "privacy": "零數據訓練保證 (資料絕不用於模型訓練)",
            "pricing": "輸入 $0.075 / 1M，輸出 $0.30 / 1M"
        }
    },
    "gemini-3.5-flash-lite": {
        "name": "Gemini 3.5 Flash-Lite",
        "free": {"rpm": 15, "tpm": 1_000_000, "rpd": 1_500},
        "paid": {
            "rpm": 1_000,
            "tpm": 4_000_000,
            "rpd": "無每日上限 (Pay-as-you-go)",
            "privacy": "零數據訓練保證 (資料絕不用於模型訓練)",
            "pricing": "Pay-as-you-go"
        }
    }
}


@router.get("/limits")
async def get_dashboard_limits(
    active_model: Optional[str] = Query(None, description="使用者目前選擇或最近使用的模型"),
    include_deleted: bool = Query(False, description="是否包含已刪除的 Key"),
    db: AsyncSession = Depends(get_db)
):
    stmt = select(APIKey)
    if not include_deleted:
        stmt = stmt.where(APIKey.deleted_at.is_(None))
    res = await db.execute(stmt)
    keys = res.scalars().all()

    rate_service = RateLimiterService(db)
    cards = []

    for key_obj in keys:
        provider = (key_obj.provider or "").lower()

        # 1. 查詢該 Key 最近一次使用的模型
        stmt_recent = select(UsageLog.model).where(
            UsageLog.api_key_id == key_obj.id
        ).order_by(UsageLog.created_at.desc()).limit(1)
        recent_res = await db.execute(stmt_recent)
        last_used_model = recent_res.scalar_one_or_none()

        # 2. 決定當前優先顯示的模型清單
        if provider == "gemini":
            # 優先採用：前端傳入的 active_model (若為 gemini) > 最近使用之模型 > 預設 gemini-2.5-flash
            chosen_active = (
                active_model
                if (active_model and "gemini" in active_model.lower())
                else (last_used_model or "gemini-2.5-flash")
            )

            # 查詢使用者在資料庫中已自訂 RateLimitProfile 的模型
            stmt_profs = select(RateLimitProfile.model).where(
                RateLimitProfile.api_key_id == key_obj.id
            )
            prof_res = await db.execute(stmt_profs)
            prof_models = list(prof_res.scalars().all())

            # 組合展示模型清單：當前選擇模型置頂，其次為最近使用模型與自訂模型
            model_candidates = [chosen_active]
            if last_used_model and last_used_model not in model_candidates:
                model_candidates.append(last_used_model)
            for pm in prof_models:
                if pm not in model_candidates:
                    model_candidates.append(pm)

            # 若清單較少，加入常用的 Flash 與 Pro 供切換參考
            for default_m in ["gemini-2.5-flash", "gemini-2.5-pro", "gemini-2.0-flash"]:
                if default_m not in model_candidates:
                    model_candidates.append(default_m)

            supported_models = model_candidates
        else:
            chosen_active = (
                active_model
                if (active_model and "claude" in active_model.lower())
                else (last_used_model or "claude-3-5-sonnet")
            )
            supported_models = [chosen_active]
            if last_used_model and last_used_model not in supported_models:
                supported_models.append(last_used_model)

        for model in supported_models:
            specs = GEMINI_TIER_SPECS.get(model)
            # 若為 Gemini 且未個別自訂上限，依 billing_mode 注入官方標準配額作為基準
            default_limits = None
            paid_tier_specs = None
            if specs and provider == "gemini":
                if key_obj.billing_mode == "free":
                    default_limits = specs["free"]
                    paid_tier_specs = specs["paid"]
                elif key_obj.billing_mode == "paid":
                    default_limits = {"rpm": specs["paid"]["rpm"], "tpm": specs["paid"]["tpm"], "rpd": None}

            windows = await rate_service.calculate_limits(key_obj.id, model, default_limits=default_limits)

            # 抓取最近 20 筆錯誤
            stmt_err = select(UsageLog).where(
                UsageLog.api_key_id == key_obj.id,
                UsageLog.model == model,
                UsageLog.status == "failed"
            ).order_by(UsageLog.created_at.desc()).limit(20)
            err_res = await db.execute(stmt_err)
            errors = err_res.scalars().all()

            err_list = [
                {
                    "at": e.created_at.isoformat(),
                    "http_status": e.http_status,
                    "error_code": e.error_code,
                    "message": e.error_message,
                    "retry_after_seconds": e.retry_after_seconds
                } for e in errors
            ]

            cards.append({
                "api_key_id": key_obj.id,
                "alias": key_obj.alias,
                "provider": key_obj.provider,
                "model": model,
                "model_display_name": specs["name"] if specs else model,
                "billing_mode": key_obj.billing_mode,
                "is_deleted": key_obj.deleted_at is not None,
                "is_current_active": (model == chosen_active),
                "is_recent_used": (model == last_used_model),
                "paid_tier_specs": paid_tier_specs,
                "windows": windows,
                "suspected_exhausted": windows.get("suspected_exhausted", []),
                "recent_errors": err_list
            })

    return {
        "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "is_local_estimate": True,
        "cards": cards
    }
