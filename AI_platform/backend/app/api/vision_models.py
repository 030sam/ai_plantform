"""
模型看圖能力 API（第三階段第二批模組 D，P3-21，D-046）

- GET /api/vision-models/check?model=&base_url=   查詢目前選用的模型能不能看圖（前端附圖前提示用）
- PUT /api/vision-models                         自架模型勾選／取消「支援看圖」（只限自架端點）

可帶 api_key_id（金鑰自己綁的網址優先，規則同 /chat，P-06）或 base_url（無金鑰的自架模式）。
注意：網址只用來判斷「是不是自架端點」，不會連線、不會回傳或記錄網址內容。
"""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.services.keys_repository import BaseUrlOverrideError, KeysRepository, resolve_effective_base_url

from app.services.vision import (
    MAX_MODEL_NAME_LENGTH,
    is_custom_endpoint,
    resolve_vision_support,
    set_user_vision_flag,
)

router = APIRouter(prefix="/api/vision-models", tags=["Vision"])


class VisionCheckResponse(BaseModel):
    model: str
    supports_vision: bool
    source: str
    custom_endpoint: bool


class VisionFlagRequest(BaseModel):
    model: str = Field(..., min_length=1, max_length=MAX_MODEL_NAME_LENGTH)
    api_key_id: Optional[int] = None
    base_url: Optional[str] = Field(None, max_length=2048)  # D-067：限制長度，避免超長字串撞到資料庫欄位上限變成 500
    supports_vision: bool


def _error(http_status: int, code: str, message: str) -> None:
    raise HTTPException(
        status_code=http_status,
        detail={"error": {"code": code, "http_status": http_status, "message": message, "details": {}}},
    )


async def _effective_base_url(db: AsyncSession, api_key_id: Optional[int], base_url: Optional[str]) -> Optional[str]:
    key_obj = None
    if api_key_id is not None:
        key_obj = await KeysRepository(db).get_by_id(api_key_id, include_deleted=False)
        if not key_obj:
            _error(409, "KEY_UNUSABLE", "此金鑰不存在或已被刪除")
    try:
        return resolve_effective_base_url(key_obj, base_url)
    except BaseUrlOverrideError as exc:
        _error(409, "KEY_UNUSABLE", str(exc))
    return None


@router.get("/check", response_model=VisionCheckResponse)
async def check_vision(
    model: str = Query(..., min_length=1, max_length=MAX_MODEL_NAME_LENGTH),
    api_key_id: Optional[int] = Query(None),
    base_url: Optional[str] = Query(None, max_length=2048),
    db: AsyncSession = Depends(get_db),
):
    model_name = model.strip()
    if not model_name:
        _error(422, "VALIDATION_ERROR", "請指定模型名稱")
    effective = await _effective_base_url(db, api_key_id, base_url)
    result = await resolve_vision_support(model_name, effective)
    return VisionCheckResponse(model=model_name, **result)


@router.put("", response_model=VisionCheckResponse)
async def set_vision_flag(req: VisionFlagRequest, db: AsyncSession = Depends(get_db)):
    model_name = req.model.strip()
    if not model_name:
        _error(422, "VALIDATION_ERROR", "請指定模型名稱")
    effective = await _effective_base_url(db, req.api_key_id, req.base_url)
    if not is_custom_endpoint(effective):
        # 雲端模型的看圖能力由模型註冊表決定，不開放手動改（避免把圖片送給不支援的模型）
        _error(
            422,
            "VISION_FLAG_CLOUD_MODEL",
            "只有自架模型（LM Studio 等）可以手動設定是否支援看圖；雲端模型請修改 config/model_registry.json 的 supports_vision",
        )
    await set_user_vision_flag(model_name, bool(req.supports_vision))
    result = await resolve_vision_support(model_name, effective)
    return VisionCheckResponse(model=model_name, **result)
