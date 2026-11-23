import datetime
from typing import Optional
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.usage_logs import UsageLog
from app.models.api_keys import APIKey


class UsageService:
    """
    用量與成本記帳服務
    依 06-spec-amendments.md §B.5 與 §C：
    - 每次請求 (含 429、中斷、失敗) 都寫入 usage_logs
    - billing_mode=free 的 Key，estimated_cost 固定記為 0.0
    - 付費 Key 若查無價格，以 NULL 或 0 記錄，不使請求失敗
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

        # 計算費用
        estimated_cost = 0.0
        if api_key and api_key.billing_mode == "paid":
            # 簡易計價估算 (若無價格則記 0.0 並標記預估)
            # 例如 Claude Sonnet 5.5: input $3/MTok, output $15/MTok
            input_cost = (input_tokens / 1_000_000) * 3.0
            output_cost = (output_tokens / 1_000_000) * 15.0
            estimated_cost = round(input_cost + output_cost, 6)
        else:
            # 免費模式永遠記為 0.0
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
