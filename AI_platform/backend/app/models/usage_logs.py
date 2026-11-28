import datetime
from sqlalchemy import Integer, String, Text, Numeric, Boolean, DateTime, ForeignKey, Index
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.core.database import Base


class UsageLog(Base):
    """
    用量與呼叫日誌 (每次請求包含 429 失敗均記錄，依 06-spec-amendments.md §C)
    """
    __tablename__ = "usage_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    api_key_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("api_keys.id", ondelete="RESTRICT"),
        nullable=True
    )
    model: Mapped[str] = mapped_column(String(255), nullable=False)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    
    is_estimated: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    estimated_cost: Mapped[float | None] = mapped_column(Numeric(10, 6), default=None, nullable=True)
    
    status: Mapped[str] = mapped_column(String(16), default="success", nullable=False)  # success | aborted | failed
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)  # 已遮罩金鑰
    retry_after_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)

    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.datetime.now(datetime.timezone.utc),
        index=True,
        nullable=False
    )

    __table_args__ = (
        Index("idx_usage_key_model_time", "api_key_id", "model", "created_at"),
    )

    api_key = relationship("APIKey", back_populates="usage_logs", lazy="selectin")
