import datetime
from sqlalchemy import Boolean, Integer, String, Text, Numeric, DateTime, Computed, Index
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.core.database import Base


class APIKey(Base):
    """
    API 金鑰資料表 (支援軟刪除與 Rate Limit 控制)
    依 06-spec-amendments.md §A：
    - deleted_at: 軟刪除時間
    - encrypted_key: 可為 NULL (軟刪除時同一交易清空密文)
    - active_alias: 生成欄位，僅約束未刪除之別名唯一
    - billing_mode: 'free' | 'paid'
    """
    __tablename__ = "api_keys"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    alias: Mapped[str] = mapped_column(String(64), nullable=False)
    # active_alias 僅在未刪除時生效，以維持唯一性
    active_alias: Mapped[str | None] = mapped_column(
        String(64),
        Computed("CASE WHEN deleted_at IS NULL THEN alias ELSE NULL END"),
        unique=True,
        nullable=True
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)  # 'gemini' | 'anthropic'
    encrypted_key: Mapped[str | None] = mapped_column(Text, nullable=True)  # 軟刪除時設為 NULL
    key_last4: Mapped[str] = mapped_column(String(8), nullable=False)
    base_url: Mapped[str | None] = mapped_column(String(255), nullable=True)
    billing_mode: Mapped[str] = mapped_column(String(16), default="free", nullable=False)  # 'free' | 'paid'

    # 限額設定 (付費模式適用)
    soft_limit_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    hard_limit_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    soft_limit_usd: Mapped[float | None] = mapped_column(Numeric(10, 4), nullable=True)
    hard_limit_usd: Mapped[float | None] = mapped_column(Numeric(10, 4), nullable=True)
    allow_unknown_price: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.datetime.now(datetime.timezone.utc),
        nullable=False
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.datetime.now(datetime.timezone.utc),
        onupdate=lambda: datetime.datetime.now(datetime.timezone.utc),
        nullable=False
    )
    deleted_at: Mapped[datetime.datetime | None] = mapped_column(
        DateTime(timezone=True),
        index=True,
        nullable=True
    )

    # 關聯
    rate_limit_profiles = relationship("RateLimitProfile", back_populates="api_key", lazy="selectin")
    usage_logs = relationship("UsageLog", back_populates="api_key", lazy="selectin")
