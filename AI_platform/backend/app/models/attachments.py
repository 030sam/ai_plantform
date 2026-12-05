import datetime
from sqlalchemy import Integer, String, BigInteger, DateTime, ForeignKey, Text
from sqlalchemy.orm import Mapped, mapped_column
from app.core.database import Base


class Attachment(Base):
    """
    附件中繼資料表（P1-03 / P1-30 預先建立結構；第一階段不使用，供第二階段 PDF 與圖片使用）
    """
    __tablename__ = "attachments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    conversation_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("conversations.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    message_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("messages.id", ondelete="SET NULL"),
        nullable=True,
    )
    attachment_type: Mapped[str] = mapped_column(String(32), default="file", nullable=False)  # pdf | image | file
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(128), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    storage_relpath: Mapped[str] = mapped_column(String(512), nullable=False)
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # 第三階段模組 E（D-049，Alembic 0005）：upload = 使用者上傳；generated = 自架生圖伺服器產生
    source: Mapped[str] = mapped_column(String(16), default="upload", server_default="upload", nullable=False)
    # 生成圖片的提示詞（上傳的附件為 NULL）
    prompt: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.datetime.now(datetime.timezone.utc),
        nullable=False,
    )
