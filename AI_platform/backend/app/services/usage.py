import datetime
import logging
import os
from typing import Optional, Dict, Any
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.usage_logs import UsageLog
from app.models.api_keys import APIKey
from app.models.model_pricing import ModelPricing

logger = logging.getLogger("app.services.usage")


async def resolve_model_pricing(db: AsyncSession, model: str) -> Optional[Dict[str, Any]]:
    """
    查詢模型單價（每百萬 Tokens 之 USD 價格），嚴禁寫死常數或由 AI 編造單價 (P1-26 / Q20)。
    查詢順序：
    1. model_pricing 資料表（使用者填入）
    2. LiteLLM 內建價格表（僅讀本機記憶體字典，不進行連網抓取）
    3. 皆查無時回傳 None
    """
    # 1. 先查使用者設定的 model_pricing 表
    stmt = select(ModelPricing).where(ModelPricing.model == model)
    res = await db.execute(stmt)
    row = res.scalars().first()
    if row is not None:
        return {
            "input_price_per_m": float(row.input_price_per_m),
            "output_price_per_m": float(row.output_price_per_m),
            "source": "user",
            "source_note": row.source_note,
        }

    # 2. 次查 LiteLLM 內建字典（測試環境啟用 LITELLM_LOCAL_MODEL_COST_MAP=True 時不連外網）
    if os.environ.get("LLM_MODE") != "mock" or os.environ.get("LITELLM_LOCAL_MODEL_COST_MAP") == "True":
        try:
            import litellm
            cost_map = getattr(litellm, "model_cost", None)
            if isinstance(cost_map, dict):
                entry = cost_map.get(model)
                if isinstance(entry, dict):
                    in_tok = entry.get("input_cost_per_token")
                    out_tok = entry.get("output_cost_per_token")
                    if isinstance(in_tok, (int, float)) and isinstance(out_tok, (int, float)):
                        return {
                            "input_price_per_m": float(in_tok) * 1_000_000,
                            "output_price_per_m": float(out_tok) * 1_000_000,
                            "source": "litellm",
                            "source_note": "LiteLLM 內建本機定價表",
                        }
        except Exception:
            pass

    return None


class UsageService:
    """
    用量與成本記帳服務 (P1-07, P1-26, 依 06-spec-amendments.md §B.5 與 §C)
    - 每次請求（含 429、中斷、失敗）皆寫入 usage_logs
    - billing_mode=free 的 Key，estimated_cost 固定記為 0.0
    - billing_mode=paid 的 Key，依單價表計算；查無價格時 estimated_cost 記為 NULL，不使請求失敗
    """
    def __init__(self, db: AsyncSession):
        self.db = db

    async def record_usage(
        self,
        api_key: Optional[APIKey],
        model: str,
        input_tokens: int,
        output_tokens: int,
        is_estimated: bool,
        status: str = "success",  # 'success' | 'aborted' | 'failed'
        http_status: Optional[int] = 200,
        error_code: Optional[str] = None,
        error_message: Optional[str] = None,
        retry_after_seconds: Optional[int] = None,
        latency_ms: Optional[int] = None,
    ) -> UsageLog:
        total_tokens = input_tokens + output_tokens

        # 計算費用：免費模式恆為 0.0；付費模式查詢單價表，查無價格記為 NULL
        estimated_cost: Optional[float] = 0.0
        if api_key and api_key.billing_mode == "paid":
            pricing = await resolve_model_pricing(self.db, model)
            if pricing is not None:
                input_cost = (input_tokens / 1_000_000) * pricing["input_price_per_m"]
                output_cost = (output_tokens / 1_000_000) * pricing["output_price_per_m"]
                estimated_cost = round(input_cost + output_cost, 6)
            else:
                logger.info("付費模型 '%s' 查無單價設定，estimated_cost 記為 NULL", model)
                estimated_cost = None
        else:
            estimated_cost = 0.0

        log_entry = UsageLog(
            api_key_id=api_key.id if api_key else None,
            model=model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total_tokens,
            is_estimated=is_estimated,
            estimated_cost=estimated_cost,
            status=status,
            http_status=http_status,
            error_code=error_code,
            error_message=error_message,
            retry_after_seconds=retry_after_seconds,
            latency_ms=latency_ms,
            created_at=datetime.datetime.now(datetime.timezone.utc)
        )
        self.db.add(log_entry)
        await self.db.commit()
        await self.db.refresh(log_entry)
        return log_entry
