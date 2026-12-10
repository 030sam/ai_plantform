import datetime
import logging
import os
import re
from typing import Optional, Dict, Any, List
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.usage_logs import UsageLog
from app.models.api_keys import APIKey
from app.models.model_pricing import ModelPricing

logger = logging.getLogger("app.services.usage")


_LITELLM_TIER_KEY = re.compile(r"^input_cost_per_token_above_(\d+)([km])_tokens$")


def _parse_litellm_tiers(entry: Dict[str, Any]) -> List[Dict[str, Any]]:
    """
    D-034：從 LiteLLM 價格表項目解析長上下文階梯價，例如
    input_cost_per_token_above_200k_tokens / output_cost_per_token_above_200k_tokens。
    只解析一般（標準）價格，不處理 _priority／_batches／_flex 與快取價。
    """
    tiers: List[Dict[str, Any]] = []
    for key, val in entry.items():
        m = _LITELLM_TIER_KEY.match(str(key))
        if not m or not isinstance(val, (int, float)):
            continue
        num, unit = int(m.group(1)), m.group(2)
        threshold = num * (1_000 if unit == "k" else 1_000_000)
        out_val = entry.get(f"output_cost_per_token_above_{m.group(1)}{unit}_tokens")
        if not isinstance(out_val, (int, float)):
            out_val = entry.get("output_cost_per_token")
        if not isinstance(out_val, (int, float)):
            continue
        tiers.append({
            "threshold_tokens": threshold,
            "input_price_per_m": float(val) * 1_000_000,
            "output_price_per_m": float(out_val) * 1_000_000,
        })
    tiers.sort(key=lambda t: t["threshold_tokens"])
    return tiers


def _litellm_lookup_names(model: str) -> List[str]:
    """先用帶供應商前綴的 LiteLLM 名稱（如 gemini/gemini-2.5-pro）查，再用原始名稱查（D-034）。"""
    names: List[str] = []
    try:
        from app.services.llm import LLMService

        litellm_name = LLMService().get_model_info(model).get("litellm_model")
        if litellm_name:
            names.append(str(litellm_name))
    except Exception:
        pass
    if model not in names:
        names.append(model)
    return names


async def resolve_model_pricing(db: AsyncSession, model: str) -> Optional[Dict[str, Any]]:
    """
    查詢模型單價（每百萬 Tokens 之 USD 價格），嚴禁寫死常數或由 AI 編造單價 (P1-26 / Q20)。
    查詢順序：
    1. model_pricing 資料表（使用者填入；可選填階梯價）
    2. 模型註冊表內建單價（D-064；只填 PO 提供的官方價目，例如 LiteLLM 沒有的 claude-fable-5-2）
    3. LiteLLM 內建價格表（僅讀本機記憶體字典，不進行連網抓取；PO 2026-11-28 決定維持備援）
    4. 皆查無時回傳 None
    回傳的 "tiers" 為長上下文階梯價清單（依門檻由小到大）；單次請求輸入 Token 超過門檻時，
    該次請求的輸入與輸出全部改用該階單價計算（D-034）。
    """
    # 1. 先查使用者設定的 model_pricing 表
    stmt = select(ModelPricing).where(ModelPricing.model == model)
    res = await db.execute(stmt)
    row = res.scalars().first()
    if row is not None:
        tiers: List[Dict[str, Any]] = []
        threshold = getattr(row, "tier_threshold_tokens", None)
        in_above = getattr(row, "input_price_per_m_above", None)
        out_above = getattr(row, "output_price_per_m_above", None)
        if threshold and in_above is not None and out_above is not None:
            tiers.append({
                "threshold_tokens": int(threshold),
                "input_price_per_m": float(in_above),
                "output_price_per_m": float(out_above),
            })
        return {
            "input_price_per_m": float(row.input_price_per_m),
            "output_price_per_m": float(row.output_price_per_m),
            "tiers": tiers,
            "source": "user",
            "source_note": row.source_note,
        }

    # 2. 再查模型註冊表內建單價（D-064）；讀取失敗時略過，交給 LiteLLM
    try:
        from app.services.model_registry import load_price_overrides

        override = load_price_overrides().get(model)
    except Exception:
        override = None
    if override is not None:
        return {
            "input_price_per_m": override["input_price_per_m"],
            "output_price_per_m": override["output_price_per_m"],
            "tiers": [dict(t) for t in override["tiers"]],
            "source": "registry",
            "source_note": override["source_note"],
        }

    # 3. 次查 LiteLLM 內建字典（測試環境啟用 LITELLM_LOCAL_MODEL_COST_MAP=True 時不連外網）
    if os.environ.get("LLM_MODE") != "mock" or os.environ.get("LITELLM_LOCAL_MODEL_COST_MAP") == "True":
        try:
            import litellm
            cost_map = getattr(litellm, "model_cost", None)
            if isinstance(cost_map, dict):
                for name in _litellm_lookup_names(model):
                    entry = cost_map.get(name)
                    if not isinstance(entry, dict):
                        continue
                    in_tok = entry.get("input_cost_per_token")
                    out_tok = entry.get("output_cost_per_token")
                    if isinstance(in_tok, (int, float)) and isinstance(out_tok, (int, float)):
                        return {
                            "input_price_per_m": float(in_tok) * 1_000_000,
                            "output_price_per_m": float(out_tok) * 1_000_000,
                            "tiers": _parse_litellm_tiers(entry),
                            "source": "litellm",
                            "source_note": f"LiteLLM 內建本機定價表（{name}）",
                        }
        except Exception:
            pass

    return None


def select_price_tier(pricing: Dict[str, Any], input_tokens: int) -> Optional[Dict[str, Any]]:
    """回傳本次請求適用的階梯（輸入 Token 嚴格大於門檻者中門檻最高的一階）；不適用時回傳 None。"""
    applicable = None
    for tier in pricing.get("tiers") or []:
        if int(input_tokens) > int(tier["threshold_tokens"]):
            applicable = tier
    return applicable


def compute_request_cost(pricing: Dict[str, Any], input_tokens: int, output_tokens: int) -> float:
    """依單價（含階梯價）計算單次請求費用（USD，未四捨五入）。"""
    tier = select_price_tier(pricing, input_tokens)
    in_pm = float(tier["input_price_per_m"]) if tier else float(pricing["input_price_per_m"])
    out_pm = float(tier["output_price_per_m"]) if tier else float(pricing["output_price_per_m"])
    return (int(input_tokens) / 1_000_000) * in_pm + (int(output_tokens) / 1_000_000) * out_pm


def compute_base_cost(pricing: Dict[str, Any], input_tokens: int, output_tokens: int) -> float:
    """只用基本單價（不套階梯）計算費用，供「與基本價相比的差額」顯示。"""
    return (int(input_tokens) / 1_000_000) * float(pricing["input_price_per_m"]) + (
        int(output_tokens) / 1_000_000
    ) * float(pricing["output_price_per_m"])


def describe_tier_impact(
    pricing: Optional[Dict[str, Any]],
    calls: List[tuple],
) -> Optional[Dict[str, Any]]:
    """
    calls 為 [(input_tokens, output_tokens), ...]（每次上游呼叫一筆）。
    若任一呼叫會套用階梯價，回傳說明 dict（基本價金額、套用後金額、差額與單價）；否則回傳 None。
    """
    if not pricing or not pricing.get("tiers"):
        return None
    applied = [(i, o, select_price_tier(pricing, i)) for i, o in calls]
    hit = [t for _, _, t in applied if t is not None]
    if not hit:
        return None
    tier = max(hit, key=lambda t: int(t["threshold_tokens"]))
    base_usd = sum(compute_base_cost(pricing, i, o) for i, o, _ in applied)
    tiered_usd = sum(compute_request_cost(pricing, i, o) for i, o, _ in applied)
    return {
        "applies": True,
        "threshold_tokens": int(tier["threshold_tokens"]),
        "tier_calls": len(hit),
        "base_usd": round(base_usd, 6),
        "tiered_usd": round(tiered_usd, 6),
        "extra_usd": round(tiered_usd - base_usd, 6),
        "base_input_price_per_m": float(pricing["input_price_per_m"]),
        "base_output_price_per_m": float(pricing["output_price_per_m"]),
        "tier_input_price_per_m": float(tier["input_price_per_m"]),
        "tier_output_price_per_m": float(tier["output_price_per_m"]),
        "source": pricing.get("source"),
    }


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
                # D-034：單次請求輸入超過階梯門檻時，輸入與輸出皆改用階梯單價
                estimated_cost = round(compute_request_cost(pricing, input_tokens, output_tokens), 6)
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
