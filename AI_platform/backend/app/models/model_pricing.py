import datetime
from sqlalchemy import Integer, String, Numeric, DateTime
from sqlalchemy.orm import Mapped, mapped_column
from app.core.database import Base


class ModelPricing(Base):
    """
    模型價格表 (LiteLLM 查無價格時之本機備援)
    """
    __tablename__ = "model_pricing"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    model: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    input_price_per_m: Mapped[float] = mapped_column(Numeric(10, 4), nullable=False)
    output_price_per_m: Mapped[float] = mapped_column(Numeric(10, 4), nullable=False)

    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.datetime.now(datetime.timezone.utc),
        onupdate=lambda: datetime.datetime.now(datetime.timezone.utc),
        nullable=False
    )
