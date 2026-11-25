import datetime
from typing import Optional
from pydantic import BaseModel, Field


class KeyCreateRequest(BaseModel):
    alias: str = Field(..., min_length=1, max_length=64, description="金鑰別名")
    provider: str = Field(..., pattern="^(gemini|anthropic|custom|openai)$", description="供應商")
    api_key: str = Field(..., min_length=1, description="明文 API Key (僅送出時傳輸，不留存)")
    base_url: Optional[str] = Field(None, max_length=255)
    billing_mode: str = Field("free", pattern="^(free|paid)$")
    soft_limit_tokens: Optional[int] = Field(None, ge=0)
    hard_limit_tokens: Optional[int] = Field(None, ge=0)
    soft_limit_usd: Optional[float] = Field(None, ge=0)
    hard_limit_usd: Optional[float] = Field(None, ge=0)


class KeyUpdateRequest(BaseModel):
    alias: Optional[str] = Field(None, min_length=1, max_length=64)
    api_key: Optional[str] = Field(None, min_length=8, description="若提供則更新金鑰密文")
    base_url: Optional[str] = Field(None, max_length=255)
    billing_mode: Optional[str] = Field(None, pattern="^(free|paid)$")
    soft_limit_tokens: Optional[int] = Field(None, ge=0)
    hard_limit_tokens: Optional[int] = Field(None, ge=0)
    soft_limit_usd: Optional[float] = Field(None, ge=0)
    hard_limit_usd: Optional[float] = Field(None, ge=0)


class KeyResponse(BaseModel):
    id: int
    alias: str
    provider: str
    key_last4: str
    base_url: Optional[str]
    billing_mode: str
    limits: dict
    is_deleted: bool
    deleted_at: Optional[datetime.datetime]
    data_policy_notice: Optional[str] = None
    created_at: datetime.datetime
