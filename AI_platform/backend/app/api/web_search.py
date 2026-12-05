"""
第三階段模組 F：網頁搜尋狀態（D-050）

GET /api/web-search/status：有沒有可用的 Tavily 金鑰（只回別名與末 4 碼，#6）、本月已搜尋幾次（本機計數）。
實際搜尋在 /chat 帶 web_search 時執行（見 app/api/chat.py）。
"""
from typing import List

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.models.usage_logs import UsageLog
from app.services.keys_repository import KeysRepository
from app.services.quota import get_taipei_month_start_utc
from app.services.web_search import WEB_SEARCH_PROVIDER, WEB_SEARCH_USAGE_MODEL

router = APIRouter(prefix="/api/web-search", tags=["Web search"])


class SearchKeyItem(BaseModel):
    id: int
    alias: str
    key_last4: str


class WebSearchStatus(BaseModel):
    provider: str
    configured: bool
    keys: List[SearchKeyItem]
    month_count: int
    month_start_utc: str
    free_monthly_credits: int
    max_results: int
    query_max_chars: int


@router.get("/status", response_model=WebSearchStatus)
async def web_search_status(db: AsyncSession = Depends(get_db)) -> WebSearchStatus:
    keys = [
        k for k in await KeysRepository(db).get_all(include_deleted=False)
        if (k.provider or "").lower() == WEB_SEARCH_PROVIDER and k.encrypted_key
    ]
    keys.sort(key=lambda k: k.id)
    month_start = get_taipei_month_start_utc()
    month_count = (
        await db.execute(
            select(func.count(UsageLog.id)).where(
                UsageLog.model == WEB_SEARCH_USAGE_MODEL,
                UsageLog.status == "success",
                UsageLog.created_at >= month_start,
            )
        )
    ).scalar_one()
    return WebSearchStatus(
        provider=WEB_SEARCH_PROVIDER,
        configured=bool(keys),
        keys=[SearchKeyItem(id=k.id, alias=k.alias, key_last4=k.key_last4) for k in keys],
        month_count=int(month_count or 0),
        month_start_utc=month_start.isoformat(),
        free_monthly_credits=int(settings.WEB_SEARCH_FREE_MONTHLY_CREDITS),
        max_results=int(settings.WEB_SEARCH_MAX_RESULTS),
        query_max_chars=int(settings.WEB_SEARCH_QUERY_MAX_CHARS),
    )
