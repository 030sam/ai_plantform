import datetime
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel, Field
from app.core.database import get_db
from app.models.chat_modes import ChatMode
from app.services.keys_repository import KeysRepository

router = APIRouter(prefix="/api/modes", tags=["Chat Modes"])


# D-065：欄位長度與資料表一致（name 64、mode_type 32、default_model 255），原本太長會寫入失敗（500）
class ModeCreate(BaseModel):
    name: str = Field(..., max_length=64)
    mode_type: str = Field("custom", max_length=32)
    system_prompt: str = ""
    default_api_key_id: Optional[int] = None
    default_model: Optional[str] = Field("gemini-3.5-flash-lite", max_length=255)


class ModeUpdate(BaseModel):
    name: Optional[str] = Field(None, max_length=64)
    mode_type: Optional[str] = Field(None, max_length=32)
    system_prompt: Optional[str] = None
    default_api_key_id: Optional[int] = None
    default_model: Optional[str] = Field(None, max_length=255)


def _clean_name(name: str) -> str:
    cleaned = (name or "").strip()
    if not cleaned:
        raise HTTPException(status_code=400, detail="模式名稱不可為空白")
    return cleaned


async def _ensure_key_usable(db: AsyncSession, key_id: Optional[int]) -> None:
    """D-065：預設金鑰必須存在且沒被刪除（原本會撞外鍵限制回 500，或綁到已刪除的金鑰）。"""
    if key_id is not None and await KeysRepository(db).get_by_id(key_id, include_deleted=False) is None:
        raise HTTPException(status_code=404, detail="找不到這把預設金鑰，可能已被刪除")


class ModeResponse(BaseModel):
    id: int
    name: str
    mode_type: str
    system_prompt: str
    default_api_key_id: Optional[int]
    default_model: Optional[str]
    created_at: datetime.datetime


DEFAULT_MODES = [
    {
        "name": "一般對話",
        "mode_type": "general",
        "system_prompt": "你是一位親切、聰慧且樂於助人的 AI 助理，能以繁體中文為使用者解答各類日常或工作疑問。",
        "default_model": "gemini-3.5-flash-lite"
    },
    {
        "name": "程式助手",
        "mode_type": "coding",
        "system_prompt": "你是一位專業的資深軟體工程師，擅長架構分析、代碼除錯與最佳實踐。請給予高質量、嚴謹且附帶說明的程式碼。",
        "default_model": "gemini-3.5-flash-lite"
    },
    {
        "name": "文件摘要",
        "mode_type": "summary",
        "system_prompt": "你是一位專業的資料分析與文獻摘要專家，能夠客觀提煉文字重點，條理清晰地輸出核心結論。",
        "default_model": "gemini-3.5-flash-lite"
    }
]


@router.get("", response_model=List[ModeResponse])
async def list_modes(db: AsyncSession = Depends(get_db)):
    stmt = select(ChatMode).order_by(ChatMode.id.asc())
    res = await db.execute(stmt)
    modes = res.scalars().all()

    # 若尚未初始化預設模式，自動播種 (Seed)
    if not modes:
        for d in DEFAULT_MODES:
            mode_obj = ChatMode(**d)
            db.add(mode_obj)
        await db.commit()
        res = await db.execute(stmt)
        modes = res.scalars().all()

    return [
        ModeResponse(
            id=m.id,
            name=m.name,
            mode_type=m.mode_type,
            system_prompt=m.system_prompt,
            default_api_key_id=m.default_api_key_id,
            default_model=m.default_model,
            created_at=m.created_at
        ) for m in modes
    ]


@router.post("", response_model=ModeResponse, status_code=status.HTTP_201_CREATED)
async def create_mode(req: ModeCreate, db: AsyncSession = Depends(get_db)):
    name = _clean_name(req.name)
    await _ensure_key_usable(db, req.default_api_key_id)
    mode = ChatMode(
        name=name,
        mode_type=req.mode_type,
        system_prompt=req.system_prompt,
        default_api_key_id=req.default_api_key_id,
        default_model=req.default_model
    )
    db.add(mode)
    await db.commit()
    await db.refresh(mode)
    return ModeResponse(
        id=mode.id,
        name=mode.name,
        mode_type=mode.mode_type,
        system_prompt=mode.system_prompt,
        default_api_key_id=mode.default_api_key_id,
        default_model=mode.default_model,
        created_at=mode.created_at
    )


@router.patch("/{mode_id}", response_model=ModeResponse)
async def update_mode(mode_id: int, req: ModeUpdate, db: AsyncSession = Depends(get_db)):
    mode = await db.get(ChatMode, mode_id)
    if not mode:
        raise HTTPException(status_code=404, detail="模式不存在")
    if req.name is not None:
        mode.name = _clean_name(req.name)
    if req.mode_type is not None:
        mode.mode_type = req.mode_type
    if req.system_prompt is not None:
        mode.system_prompt = req.system_prompt
    if req.default_api_key_id is not None:
        await _ensure_key_usable(db, req.default_api_key_id)
        mode.default_api_key_id = req.default_api_key_id
    if req.default_model is not None:
        mode.default_model = req.default_model

    mode.updated_at = datetime.datetime.now(datetime.timezone.utc)
    await db.commit()
    await db.refresh(mode)
    return ModeResponse(
        id=mode.id,
        name=mode.name,
        mode_type=mode.mode_type,
        system_prompt=mode.system_prompt,
        default_api_key_id=mode.default_api_key_id,
        default_model=mode.default_model,
        created_at=mode.created_at
    )


@router.delete("/{mode_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_mode(mode_id: int, db: AsyncSession = Depends(get_db)):
    mode = await db.get(ChatMode, mode_id)
    if not mode:
        raise HTTPException(status_code=404, detail="模式不存在")
    await db.delete(mode)
    await db.commit()
    return None
