import datetime
from typing import List, Optional
from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.database import get_db
from app.models.api_keys import APIKey
from app.models.usage_logs import UsageLog
from app.services.rate_limiter import RateLimiterService
from app.services.llm import MODEL_REGISTRY

router = APIRouter(prefix="/api/dashboard", tags=["Dashboard"])


@router.get("/limits")
async def get_dashboard_limits(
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
        # 對該 Key 支援的模型產出卡片
        supported_models = ["gemini-3.5-flash-lite"] if key_obj.provider == "gemini" else ["claude-sonnet-5-5"]
        for model in supported_models:
            windows = await rate_service.calculate_limits(key_obj.id, model)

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
                "billing_mode": key_obj.billing_mode,
                "is_deleted": key_obj.deleted_at is not None,
                "windows": windows,
                "suspected_exhausted": windows.get("suspected_exhausted", []),
                "recent_errors": err_list
            })

    return {
        "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "is_local_estimate": True,
        "cards": cards
    }
