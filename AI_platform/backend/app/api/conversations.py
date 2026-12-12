import datetime
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select, delete, exists, or_
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel
from app.core.database import get_db
from app.models.attachments import Attachment
from app.models.chat_modes import ChatMode
from app.models.conversations import Conversation
from app.models.messages import Message
from app.services.answer_groups import context_answer_ids, is_hidden
from app.services.storage import StorageService

router = APIRouter(prefix="/api/conversations", tags=["Conversations"])

# 建立對話時的預設標題；第一則訊息送出後 chat／pdf-run／生圖會依內容改名
DEFAULT_TITLE = "新對話"


class ConversationCreate(BaseModel):
    title: Optional[str] = DEFAULT_TITLE
    mode_id: Optional[int] = None


class ConversationUpdate(BaseModel):
    title: Optional[str] = None
    mode_id: Optional[int] = None
    is_pinned: Optional[bool] = None


class ConversationResponse(BaseModel):
    id: int
    title: str
    mode_id: Optional[int]
    is_pinned: bool = False
    created_at: datetime.datetime
    updated_at: datetime.datetime


class MessageResponse(BaseModel):
    id: int
    conversation_id: int
    role: str
    status: str
    content_blocks: list
    api_key_id: Optional[int]
    model: Optional[str]
    usage: Optional[dict]
    metadata: Optional[dict] = None
    # D-048：這份回答是不是後續對話會送給模型的那一份（同一個問題有多份回答時）；使用者訊息為 None
    is_context_answer: Optional[bool] = None
    created_at: datetime.datetime


@router.get("", response_model=List[ConversationResponse])
async def list_conversations(db: AsyncSession = Depends(get_db)):
    # D-063（D-057 後續）：附了圖片或 PDF 卻沒送出時，對話已建立但沒有任何訊息。
    # 這種「標題仍是預設、一則訊息都沒有」的對話不列在清單（資料保留在資料庫，不刪除），
    # 重新整理後就不會多出空的「新對話」。使用者改過名字的對話照常顯示。
    has_message = exists().where(Message.conversation_id == Conversation.id)
    stmt = select(Conversation).where(
        or_(Conversation.title != DEFAULT_TITLE, has_message)
    ).order_by(
        Conversation.is_pinned.desc(),
        Conversation.updated_at.desc(),
    )
    result = await db.execute(stmt)
    convs = result.scalars().all()
    return [
        ConversationResponse(
            id=c.id,
            title=c.title,
            mode_id=c.mode_id,
            is_pinned=bool(c.is_pinned),
            created_at=c.created_at,
            updated_at=c.updated_at
        ) for c in convs
    ]


async def _ensure_mode_exists(db: AsyncSession, mode_id: Optional[int]) -> None:
    """D-055：指定的對話模式必須存在（不存在時回 404，不寫入）。"""
    if mode_id is not None and await db.get(ChatMode, mode_id) is None:
        raise HTTPException(status_code=404, detail="找不到這個對話模式，可能已被刪除")


@router.post("", response_model=ConversationResponse, status_code=status.HTTP_201_CREATED)
async def create_conversation(req: ConversationCreate, db: AsyncSession = Depends(get_db)):
    await _ensure_mode_exists(db, req.mode_id)
    # D-065：標題去掉前後空白並截到資料庫欄位長度（128 字），原本太長會寫入失敗（500）
    title = (req.title or "").strip()[:128] or DEFAULT_TITLE
    conv = Conversation(
        title=title,
        mode_id=req.mode_id,
        is_pinned=False,
    )
    db.add(conv)
    await db.commit()
    await db.refresh(conv)
    return ConversationResponse(
        id=conv.id,
        title=conv.title,
        mode_id=conv.mode_id,
        is_pinned=bool(conv.is_pinned),
        created_at=conv.created_at,
        updated_at=conv.updated_at
    )


@router.patch("/{conv_id}", response_model=ConversationResponse)
async def update_conversation(conv_id: int, req: ConversationUpdate, db: AsyncSession = Depends(get_db)):
    conv = await db.get(Conversation, conv_id)
    if not conv:
        raise HTTPException(status_code=404, detail="找不到該對話室")
    changed_content = False
    if req.title is not None:
        cleaned = req.title.strip()
        if not cleaned:
            raise HTTPException(status_code=400, detail="對話標籤不可為空白")
        conv.title = cleaned[:128]
        changed_content = True
    # D-055：mode_id 可以設成 null（改回「不使用模式」），所以看有沒有送這個欄位，而不是看值是不是 None；
    # 換模式只是設定，不更新 updated_at（避免對話清單順序跳動）
    if "mode_id" in req.model_fields_set and req.mode_id != conv.mode_id:
        await _ensure_mode_exists(db, req.mode_id)
        conv.mode_id = req.mode_id
    if req.is_pinned is not None:
        conv.is_pinned = bool(req.is_pinned)
    if changed_content:
        conv.updated_at = datetime.datetime.now(datetime.timezone.utc)
    await db.commit()
    await db.refresh(conv)
    return ConversationResponse(
        id=conv.id,
        title=conv.title,
        mode_id=conv.mode_id,
        is_pinned=bool(conv.is_pinned),
        created_at=conv.created_at,
        updated_at=conv.updated_at
    )


@router.delete("/{conv_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_conversation(conv_id: int, db: AsyncSession = Depends(get_db)):
    conv = await db.get(Conversation, conv_id)
    if not conv:
        raise HTTPException(status_code=404, detail="找不到該對話室")

    att_stmt = select(Attachment.storage_relpath).where(Attachment.conversation_id == conv_id)
    relpaths = [str(p) for p in (await db.execute(att_stmt)).scalars().all() if p]

    # 因 Conversation.messages 採 lazy="noload" (P-07)，明確批次刪除附件與訊息以兼容無 FK pragma 之 SQLite 與 MySQL
    await db.execute(delete(Attachment).where(Attachment.conversation_id == conv_id))
    await db.execute(delete(Message).where(Message.conversation_id == conv_id))
    await db.delete(conv)
    await db.commit()

    storage = StorageService()
    for relpath in relpaths:
        await storage.delete_attachment_files(relpath)
    return None


@router.get("/{conv_id}/messages", response_model=List[MessageResponse])
async def get_conversation_messages(conv_id: int, db: AsyncSession = Depends(get_db)):
    conv = await db.get(Conversation, conv_id)
    if not conv:
        raise HTTPException(status_code=404, detail="找不到該對話室")
    stmt = select(Message).where(Message.conversation_id == conv_id).order_by(Message.id.asc())
    result = await db.execute(stmt)
    # D-048：被「編輯訊息」或「重新生成」取代的訊息隱藏保留在資料庫，不回傳給畫面
    all_rows = result.scalars().all()
    context_ids = context_answer_ids(all_rows)
    msgs = [m for m in all_rows if not is_hidden(m)]
    return [
        MessageResponse(
            id=m.id,
            conversation_id=m.conversation_id,
            role=m.role,
            status=m.status,
            content_blocks=m.content_blocks,
            api_key_id=m.api_key_id,
            model=m.model,
            usage=m.usage,
            metadata=m.metadata_,
            is_context_answer=(m.id in context_ids) if m.role == "assistant" else None,
            created_at=m.created_at
        ) for m in msgs
    ]
