import datetime
from sqlalchemy import Integer, String, Numeric, DateTime
from sqlalchemy.orm import Mapped, mapped_column
from app.core.database import Base


class ModelPricing(Base):
    """
    模型價格表 (P1-26：使用者依官方定價表手動填入)
    """
    __tablename__ = "model_pricing"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    model: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    input_price_per_m: Mapped[float] = mapped_column(Numeric(10, 4), nullable=False)
    output_price_per_m: Mapped[float] = mapped_column(Numeric(10, 4), nullable=False)
    source_note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # D-034：長上下文階梯價（選填）。單次請求輸入 Token 超過門檻時，輸入與輸出皆改用下列單價。
    tier_threshold_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    input_price_per_m_above: Mapped[float | None] = mapped_column(Numeric(10, 4), nullable=True)
    output_price_per_m_above: Mapped[float | None] = mapped_column(Numeric(10, 4), nullable=True)

    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.datetime.now(datetime.timezone.utc),
        onupdate=lambda: datetime.datetime.now(datetime.timezone.utc),
        nullable=False
    )
