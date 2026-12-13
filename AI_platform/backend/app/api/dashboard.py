import datetime
from typing import List, Optional, Dict, Any
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import select, func, or_, update, case, and_
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.database import get_db
from app.models.api_keys import APIKey
from app.models.usage_logs import UsageLog
from app.models.rate_limit_profiles import RateLimitProfile
from app.services.rate_limiter import RateLimiterService
from app.services.limit_reference import LimitReferenceService
from app.services.usage_analytics import (
    UsageQueryError,
    build_usage_query,
    build_usage_report,
    render_csv,
)

router = APIRouter(prefix="/api/dashboard", tags=["Dashboard"])


# D-075：只用來網頁搜尋的金鑰（Tavily）不是聊天模型，不放進限流卡片（用量分析分頁照樣統計）
SEARCH_ONLY_PROVIDERS = {"tavily"}
# D-075：雲端金鑰只能跑自己供應商的模型；自架金鑰（openai / custom）的模型名稱由伺服器決定，不檢查
CLOUD_PROVIDERS = {"gemini", "anthropic"}
# D-075：金鑰完全沒有紀錄、也沒有目前選的模型時，各供應商顯示一張預設卡（與對話頁預設模型一致，P-23）
PROVIDER_DEFAULT_MODEL = {"gemini": "gemini-3.5-flash-lite", "anthropic": "claude-sonnet-5-5"}
# 每把金鑰最多列出幾個用過的模型（依最近使用排序）
MAX_USED_MODELS_PER_KEY = 12


def model_provider_of(model: str) -> str:
    """D-075：依模型註冊表／名稱判斷模型屬於哪個雲端供應商（gemini / anthropic / 其他）。"""
    try:
        from app.services.llm import LLMService

        return str(LLMService().get_model_info(model).get("provider") or "unknown").lower()
    except Exception:
        return "unknown"


def model_fits_key(model: str, key_provider: str) -> bool:
    """D-075：模型能不能用這把金鑰。雲端金鑰要同供應商；自架金鑰不限。"""
    if key_provider in CLOUD_PROVIDERS:
        return model_provider_of(model) == key_provider
    return True


@router.get("/limits")
async def get_dashboard_limits(
    active_model: Optional[str] = Query(None, description="使用者目前選擇或最近使用的模型"),
    include_deleted: bool = Query(False, description="是否包含已刪除的 Key"),
    active_key_id: Optional[int] = Query(None, description="對話頁目前選的金鑰（D-075：目前模型只標在這把金鑰上）"),
    db: AsyncSession = Depends(get_db)
):
    stmt = select(APIKey)
    if not include_deleted:
        stmt = stmt.where(APIKey.deleted_at.is_(None))
    res = await db.execute(stmt)
    keys = [
        k for k in res.scalars().all()
        if (k.provider or "").lower() not in SEARCH_ONLY_PROVIDERS
    ]

    rate_service = RateLimiterService(db)
    ref_service = LimitReferenceService()
    ref_meta = ref_service.get_meta()

    cards = []
    key_list = []
    now_utc = datetime.datetime.now(datetime.timezone.utc)
    ten_min_ago = now_utc - datetime.timedelta(minutes=10)
    # 直接呼叫函式（測試）時未傳的參數會是 Query 物件，一律當成沒傳
    active_model = (active_model.strip() or None) if isinstance(active_model, str) else None
    if isinstance(active_key_id, bool) or not isinstance(active_key_id, int):
        active_key_id = None

    for key_obj in keys:
        provider = (key_obj.provider or "").lower()
        billing_mode = (key_obj.billing_mode or "free").lower()
        p_facts = ref_service.get_provider_facts(provider)
        key_list.append({
            "api_key_id": key_obj.id,
            "alias": key_obj.alias,
            "provider": key_obj.provider,
            "is_deleted": key_obj.deleted_at is not None,
        })

        # 1. 查詢該 Key 最近一次使用的模型
        stmt_recent = select(UsageLog.model).where(
            UsageLog.api_key_id == key_obj.id
        ).order_by(UsageLog.created_at.desc()).limit(1)
        recent_res = await db.execute(stmt_recent)
        last_used_model = recent_res.scalar_one_or_none()

        # 2. D-075：這把金鑰實際用過的所有模型（依最近使用排序）。
        #    原本只列「目前模型＋最近一次模型」，同一把金鑰用過的其他模型看不到，用量像是都記在同一筆。
        stmt_used = (
            select(UsageLog.model, func.max(UsageLog.created_at).label("last_at"))
            .where(UsageLog.api_key_id == key_obj.id)
            .group_by(UsageLog.model)
            .order_by(func.max(UsageLog.created_at).desc())
            .limit(MAX_USED_MODELS_PER_KEY)
        )
        used_res = await db.execute(stmt_used)
        used_models: List[str] = []
        try:
            for row in used_res.all():
                name = row[0]
                if isinstance(name, str) and name and name not in used_models:
                    used_models.append(name)
        except TypeError:
            used_models = []

        # 使用者自訂限額的模型
        stmt_profs = select(RateLimitProfile.model).where(
            RateLimitProfile.api_key_id == key_obj.id
        )
        prof_res = await db.execute(stmt_profs)
        prof_models = [m for m in prof_res.scalars().all() if isinstance(m, str) and m]

        # 3. D-075：「目前對話模型」只標在對的金鑰上。
        #    有傳 active_key_id：只標在那把金鑰（且模型要符合金鑰供應商）；
        #    沒傳（舊版前端）：雲端金鑰依模型供應商判斷，自架金鑰不標。
        #    原本 Gemini 以外的金鑰一律當成 Claude，OpenAI／自架金鑰也會顯示 claude-sonnet-5-5。
        chosen_active: Optional[str] = None
        if active_model:
            if active_key_id is not None:
                if key_obj.id == active_key_id and model_fits_key(active_model, provider):
                    chosen_active = active_model
            elif provider in CLOUD_PROVIDERS and model_fits_key(active_model, provider):
                chosen_active = active_model

        supported_models: List[str] = []
        for m in ([chosen_active] if chosen_active else []) + ([last_used_model] if last_used_model else []) + used_models + prof_models:
            if m and m not in supported_models:
                supported_models.append(m)
        if not supported_models and provider in PROVIDER_DEFAULT_MODEL:
            supported_models.append(PROVIDER_DEFAULT_MODEL[provider])

        for model in supported_models:
            # 取得 RateLimitProfile (若有) 以確認 tier
            stmt_p = select(RateLimitProfile).where(
                RateLimitProfile.api_key_id == key_obj.id,
                RateLimitProfile.model == model
            )
            p_res = await db.execute(stmt_p)
            profile_obj = p_res.scalars().first()

            # tier 判定：若未自訂，免費預設 free，付費預設 tier1
            default_tier = "free" if billing_mode == "free" else "tier1"
            current_tier = getattr(profile_obj, "tier", None) or default_tier

            # 檢測 billing_mode 與 tier 不一致警告 (D-013, T-20)
            tier_mismatch_warning = None
            if billing_mode == "free" and current_tier in ["tier1", "tier2", "tier3"]:
                tier_mismatch_warning = f"配置衝突：金鑰模式為免費 (free)，但層級設定為 {current_tier}。超額可能產生費用或拒絕。"
            elif billing_mode == "paid" and current_tier == "free":
                tier_mismatch_warning = "配置衝突：金鑰模式為付費 (paid)，但層級仍為 free。"

            # 自參考檔查詢額度 (無寫死數字)
            ref_model_info = ref_service.get_model_limit(provider, model, tier=current_tier)

            windows = await rate_service.calculate_limits(
                api_key_id=key_obj.id,
                model=model,
                ref_model_info=ref_model_info
            )

            # 抓取最近 20 筆錯誤（僅保留未清除之錯誤代號或訊息）
            stmt_err = select(UsageLog).where(
                UsageLog.api_key_id == key_obj.id,
                UsageLog.model == model,
                UsageLog.status == "failed",
                or_(
                    UsageLog.error_code.is_not(None),
                    UsageLog.error_message.is_not(None),
                ),
            ).order_by(UsageLog.created_at.desc()).limit(20)
            err_res = await db.execute(stmt_err)
            errors = err_res.scalars().all()
            err_list = [
                {
                    "id": e.id,
                    "at": e.created_at.isoformat(),
                    "http_status": e.http_status,
                    "error_code": e.error_code,
                    "message": e.error_message,
                    "retry_after_seconds": e.retry_after_seconds
                } for e in errors
            ]

            # 針對付費 Key，計算使用量視圖 (T-20, §6.7, P1-26 支援 NULL 未知價格)
            usage_data = None
            if billing_mode == "paid":
                # 累計 Token 與 USD，並檢查是否有查無單價的請求 (estimated_cost IS NULL)
                stmt_usage_sum = select(
                    func.coalesce(func.sum(UsageLog.total_tokens), 0),
                    func.sum(UsageLog.estimated_cost),
                    # D-075：原本用 count(...) FILTER (WHERE ...)，MySQL 不支援（SQL 語法錯誤 1064），
                    # 有付費金鑰時整個 /limits 回 500、儀表板顯示「尚未配置任何可用 API Key」；改用 SUM(CASE ...)
                    func.sum(
                        case(
                            (and_(UsageLog.estimated_cost.is_(None), UsageLog.total_tokens > 0), 1),
                            else_=0,
                        )
                    ),
                ).where(
                    UsageLog.api_key_id == key_obj.id,
                    UsageLog.model == model
                )
                res_usage = await db.execute(stmt_usage_sum)
                sum_row = res_usage.first()
                tot_tokens = int(sum_row[0]) if (sum_row and len(sum_row) > 0) else 0
                tot_usd_raw = sum_row[1] if (sum_row and len(sum_row) > 1) else None
                unknown_cost_count = int(sum_row[2]) if (sum_row and len(sum_row) > 2 and sum_row[2] is not None) else 0
                tot_usd = float(tot_usd_raw) if tot_usd_raw is not None else None

                # 最近 10 分鐘支出 (Gemini Tier 限額對照)
                stmt_10m = select(
                    func.coalesce(func.sum(UsageLog.estimated_cost), 0.0)
                ).where(
                    UsageLog.api_key_id == key_obj.id,
                    UsageLog.model == model,
                    UsageLog.created_at >= ten_min_ago
                )
                res_10m = await db.execute(stmt_10m)
                spend_10min = float(res_10m.scalar_one() or 0.0)

                # 查詢該 tier 的 10 分鐘限制
                tier_info = p_facts.get("tiers", {}).get(current_tier, {})
                spend_limit_10min = tier_info.get("spend_limit_per_10min_usd")

                # 計算軟/硬上限進度
                soft_usd = float(key_obj.soft_limit_usd) if key_obj.soft_limit_usd is not None else None
                hard_usd = float(key_obj.hard_limit_usd) if key_obj.hard_limit_usd is not None else None
                soft_progress = round((tot_usd or 0.0) / soft_usd, 4) if (soft_usd and soft_usd > 0) else None
                hard_progress = round((tot_usd or 0.0) / hard_usd, 4) if (hard_usd and hard_usd > 0) else None

                usage_data = {
                    "tokens": tot_tokens,
                    "usd": round(tot_usd, 4) if tot_usd is not None else None,
                    "has_unknown_cost": unknown_cost_count > 0,
                    "is_estimated": True,
                    "spend_10min_usd": round(spend_10min, 4),
                    "spend_limit_10min_usd": spend_limit_10min,
                    "soft_limit_usd": soft_usd,
                    "hard_limit_usd": hard_usd,
                    "soft_limit_progress": soft_progress,
                    "hard_limit_progress": hard_progress
                }

            cards.append({
                "api_key_id": key_obj.id,
                "alias": key_obj.alias,
                "provider": key_obj.provider,
                "model": model,
                "mode": billing_mode,
                "billing_mode": billing_mode,
                "tier": current_tier,
                "tier_mismatch_warning": tier_mismatch_warning,
                "is_deleted": key_obj.deleted_at is not None,
                "is_current_active": (chosen_active is not None and model == chosen_active),
                "is_recent_used": (model == last_used_model),
                # D-075：模型不屬於這把金鑰的供應商（舊版前端會用錯金鑰送出，紀錄照實顯示並提醒）
                "model_provider_mismatch": not model_fits_key(model, provider),
                "doc_url": p_facts.get("doc_url"),
                "view_limits_url": p_facts.get("view_limits_url"),
                "windows": windows,
                "usage": usage_data,
                "suspected_exhausted": windows.get("suspected_exhausted", []),
                "recent_errors": err_list
            })

    return {
        "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "is_local_estimate": True,
        "reference_meta": ref_meta,
        # D-075：金鑰清單另外回傳，沒有任何卡片的金鑰（例如還沒用過的自架金鑰）也能在選單看到
        "keys": key_list,
        "cards": cards
    }


@router.delete("/errors/{log_id}")
async def clear_single_dashboard_error(
    log_id: int,
    db: AsyncSession = Depends(get_db),
):
    """清除單筆失敗紀錄的錯誤訊息與代號（保留用量計數）。"""
    log_obj = await db.get(UsageLog, log_id)
    if not log_obj:
        raise HTTPException(status_code=404, detail="找不到該筆錯誤紀錄")
    log_obj.error_code = None
    log_obj.error_message = None
    await db.commit()
    return {"cleared": 1, "id": log_id}


@router.delete("/errors")
async def clear_dashboard_errors(
    api_key_id: Optional[int] = Query(None, description="指定清除哪把 API Key 的錯誤"),
    model: Optional[str] = Query(None, description="指定清除哪個模型的錯誤"),
    db: AsyncSession = Depends(get_db),
):
    """批次清除儀表板上的錯誤顯示內容（保留用量計數）。"""
    stmt = (
        update(UsageLog)
        .where(
            UsageLog.status == "failed",
            or_(
                UsageLog.error_code.is_not(None),
                UsageLog.error_message.is_not(None),
            ),
        )
        .values(error_code=None, error_message=None)
    )
    if api_key_id is not None:
        stmt = stmt.where(UsageLog.api_key_id == api_key_id)
    if model is not None:
        stmt = stmt.where(UsageLog.model == model)

    res = await db.execute(stmt)
    await db.commit()
    return {"cleared": int(getattr(res, "rowcount", 0) or 0)}


# ---------------------------------------------------------------------------
# P3-06：完整用量儀表板（第三階段模組 B，含依 Key 分帳）
# ---------------------------------------------------------------------------
def _usage_query_or_422(
    range_key: str,
    start: Optional[str],
    end: Optional[str],
    group_by: str,
    api_key_id: Optional[int],
    model: Optional[str],
    status: Optional[str],
):
    try:
        return build_usage_query(
            range_key=range_key,
            start=start,
            end=end,
            group_by=group_by,
            api_key_id=api_key_id,
            model=model,
            status=status,
        )
    except UsageQueryError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "USAGE_QUERY_INVALID", "message": exc.message, "param": exc.param},
        )


@router.get("/usage")
async def get_dashboard_usage(
    range_key: str = Query("7d", alias="range", description="7d | 30d | 90d | custom"),
    start: Optional[str] = Query(None, description="custom 時的開始日期（本機時區，YYYY-MM-DD）"),
    end: Optional[str] = Query(None, description="custom 時的結束日期（本機時區，含當日）"),
    group_by: str = Query("day", description="day | week | month"),
    api_key_id: Optional[int] = Query(None, description="只看某把 Key（含已刪除）"),
    model: Optional[str] = Query(None, description="只看某個模型"),
    status: Optional[str] = Query(None, description="success | failed | aborted"),
    db: AsyncSession = Depends(get_db),
):
    """用量趨勢、依 Key 分帳、依模型彙總（只讀 usage_logs，不含任何金鑰內容）。"""
    q = _usage_query_or_422(range_key, start, end, group_by, api_key_id, model, status)
    report = await build_usage_report(db, q)
    return report.to_dict()


@router.get("/usage/export")
async def export_dashboard_usage_csv(
    range_key: str = Query("7d", alias="range"),
    start: Optional[str] = Query(None),
    end: Optional[str] = Query(None),
    group_by: str = Query("day"),
    api_key_id: Optional[int] = Query(None),
    model: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
):
    """匯出 CSV（時段 × 金鑰 × 模型）；只含別名與末 4 碼（#6）。"""
    q = _usage_query_or_422(range_key, start, end, group_by, api_key_id, model, status)
    report = await build_usage_report(db, q)
    filename = f"usage_{q.start_date.isoformat()}_{q.end_date.isoformat()}_{q.group_by}.csv"
    return Response(
        content=render_csv(report).encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
