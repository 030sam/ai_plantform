import datetime
from typing import Optional
from pydantic import BaseModel, Field


class KeyCreateRequest(BaseModel):
    alias: str = Field(..., min_length=1, max_length=64, description="金鑰別名")
    provider: str = Field(..., pattern="^(gemini|anthropic|custom|openai|tavily)$", description="供應商（tavily 只用於網頁搜尋，D-050）")
    # D-067：加長度上限（金鑰再長也不會超過 4096 字）；驗證失敗時的 422 回應不會帶出金鑰內容（見 core/security.py）
    api_key: str = Field(..., min_length=1, max_length=4096, description="明文 API Key (僅送出時傳輸，不留存)")
    base_url: Optional[str] = Field(None, max_length=255)
    billing_mode: str = Field("free", pattern="^(free|paid)$")
    soft_limit_tokens: Optional[int] = Field(None, ge=0)
    hard_limit_tokens: Optional[int] = Field(None, ge=0)
    soft_limit_usd: Optional[float] = Field(None, ge=0)
    hard_limit_usd: Optional[float] = Field(None, ge=0)
    allow_unknown_price: bool = Field(False, description="是否允許未知單價模型照常送出（付費 USD 上限時預設為 False）")


class KeyUpdateRequest(BaseModel):
    alias: Optional[str] = Field(None, min_length=1, max_length=64)
    api_key: Optional[str] = Field(None, min_length=8, max_length=4096, description="若提供則更新金鑰密文")
    base_url: Optional[str] = Field(None, max_length=255)
    billing_mode: Optional[str] = Field(None, pattern="^(free|paid)$")
    soft_limit_tokens: Optional[int] = Field(None, ge=0)
    hard_limit_tokens: Optional[int] = Field(None, ge=0)
    soft_limit_usd: Optional[float] = Field(None, ge=0)
    hard_limit_usd: Optional[float] = Field(None, ge=0)
    allow_unknown_price: Optional[bool] = None


class KeyResponse(BaseModel):
    id: int
    alias: str
    provider: str
    key_last4: str
    base_url: Optional[str]
    billing_mode: str
    allow_unknown_price: bool = False
    limits: dict
    is_deleted: bool
    deleted_at: Optional[datetime.datetime]
    data_policy_notice: Optional[str] = None
    created_at: datetime.datetime
