import datetime
from sqlalchemy import Integer, String, DateTime, ForeignKey, JSON
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.core.database import Base


class Message(Base):
    """
    對話訊息資料表 (儲存真實原始紀錄，送出前由 MessageNormalizer 正規化)
    """
    __tablename__ = "messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    conversation_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("conversations.id", ondelete="CASCADE"),
        index=True,
        nullable=False
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)  # 'user' | 'assistant' | 'system'
    status: Mapped[str] = mapped_column(String(16), default="completed", nullable=False)  # 'streaming' | 'completed' | 'aborted' | 'failed'
    
    # 結構化內容塊 [{type: "text", text: "..."}]
    content_blocks: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    
    api_key_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("api_keys.id", ondelete="RESTRICT"),
        nullable=True
    )
    model: Mapped[str | None] = mapped_column(String(255), nullable=True)
    
    # 用量資訊 {input_tokens, output_tokens, is_estimated}
    usage: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    metadata_: Mapped[dict | None] = mapped_column("metadata", JSON, nullable=True)

    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.datetime.now(datetime.timezone.utc),
        nullable=False
    )

    conversation = relationship("Conversation", back_populates="messages", lazy="selectin")
