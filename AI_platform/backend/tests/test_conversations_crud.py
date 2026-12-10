import datetime
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.models.conversations import Conversation
from app.api.conversations import (
    ConversationCreate,
    ConversationUpdate,
    create_conversation,
    delete_conversation,
    list_conversations,
    update_conversation,
)


class _AsyncSessionAdapter:
    """使用內建同步 SQLite Session 包裝成 AsyncSession 介面，避免測試依賴 aiosqlite。"""

    def __init__(self, sync_session):
        self._s = sync_session

    def add(self, instance):
        self._s.add(instance)

    async def get(self, entity, ident):
        return self._s.get(entity, ident)

    async def execute(self, statement):
        return self._s.execute(statement)

    async def delete(self, instance):
        self._s.delete(instance)

    async def commit(self):
        self._s.commit()

    async def refresh(self, instance):
        self._s.refresh(instance)


@pytest.fixture
def db_session():
    engine = create_engine("sqlite:///:memory:", echo=False)
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    sync_sess = SessionLocal()
    try:
        yield _AsyncSessionAdapter(sync_sess)
    finally:
        sync_sess.close()
        engine.dispose()


@pytest.mark.asyncio
async def test_conversation_pin_rename_and_delete(db_session):
    # 建立兩筆對話
    c1 = await create_conversation(ConversationCreate(title="較舊對話"), db_session)
    c2 = await create_conversation(ConversationCreate(title="較新對話"), db_session)

    # 調整 updated_at 確保順序明確
    row1 = await db_session.get(Conversation, c1.id)
    row2 = await db_session.get(Conversation, c2.id)
    now = datetime.datetime.now(datetime.timezone.utc)
    row1.updated_at = now - datetime.timedelta(minutes=10)
    row2.updated_at = now
    await db_session.commit()

    # 預設未置頂時，較新者在前
    listed = await list_conversations(db_session)
    assert [c.id for c in listed] == [c2.id, c1.id]

    # 將較舊對話置頂並修改標籤
    updated = await update_conversation(
        c1.id,
        ConversationUpdate(title="重要置頂對話", is_pinned=True),
        db_session,
    )
    assert updated.is_pinned is True
    assert updated.title == "重要置頂對話"

    # 置頂對話應排在最上方
    listed_pinned = await list_conversations(db_session)
    assert [c.id for c in listed_pinned] == [c1.id, c2.id]
    assert listed_pinned[0].is_pinned is True

    # 取消置頂
    unpinned = await update_conversation(
        c1.id,
        ConversationUpdate(is_pinned=False),
        db_session,
    )
    assert unpinned.is_pinned is False

    # 刪除對話
    await delete_conversation(c1.id, db_session)
    after_del = await list_conversations(db_session)
    assert [c.id for c in after_del] == [c2.id]


@pytest.mark.asyncio
async def test_empty_default_conversation_is_not_listed(db_session):
    """D-063（D-057 後續）：附了圖片／PDF 但沒送出時建立的空白「新對話」不列在清單；
    有訊息或改過名字的對話照常顯示，資料不刪除。"""
    from app.models.messages import Message

    named = await create_conversation(ConversationCreate(title="有名字的空對話"), db_session)
    empty = await create_conversation(ConversationCreate(), db_session)
    with_msg = await create_conversation(ConversationCreate(), db_session)
    db_session.add(Message(conversation_id=with_msg.id, role="user", status="completed",
                           content_blocks=[{"type": "text", "text": "你好"}]))
    await db_session.commit()

    listed_ids = {c.id for c in await list_conversations(db_session)}
    assert named.id in listed_ids
    assert with_msg.id in listed_ids
    assert empty.id not in listed_ids
    # 資料仍在資料庫（只是不列出）
    assert await db_session.get(Conversation, empty.id) is not None

    # 使用者手動改名後就會顯示
    await update_conversation(empty.id, ConversationUpdate(title="手動命名"), db_session)
    assert empty.id in {c.id for c in await list_conversations(db_session)}
