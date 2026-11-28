import datetime
from sqlalchemy import Integer, String, DateTime, ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.core.database import Base


class RateLimitProfile(Base):
    """
    Rate Limit 設定資料表 (RPM, TPM, RPD)
    依 06-spec-amendments.md §B：數值由使用者填入，未設定則為 NULL
    """
    __tablename__ = "rate_limit_profiles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    api_key_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("api_keys.id", ondelete="CASCADE"),
        nullable=False
    )
    model: Mapped[str] = mapped_column(String(255), nullable=False)
    rpm: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tpm: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rpd: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tpm_counts: Mapped[str] = mapped_column(String(16), default="input", nullable=False)
    tier: Mapped[str] = mapped_column(String(16), default="free", nullable=False)
    reset_timezone: Mapped[str] = mapped_column(String(64), default="America/Los_Angeles", nullable=False)
    source_note: Mapped[str | None] = mapped_column(String(128), nullable=True)

    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.datetime.now(datetime.timezone.utc),
        onupdate=lambda: datetime.datetime.now(datetime.timezone.utc),
        nullable=False
    )

    __table_args__ = (
        UniqueConstraint("api_key_id", "model", name="uq_key_model"),
    )

    api_key = relationship("APIKey", back_populates="rate_limit_profiles", lazy="selectin")
