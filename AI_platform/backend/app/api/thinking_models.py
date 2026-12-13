"""
D-059：模型「思考」能力查詢 API

- GET /api/thinking-models/check?model=&api_key_id=&base_url=   目前選的模型能不能思考、能不能關（前端決定要不要顯示開關）
- GET /api/thinking-models/catalog                             D-072：所有內建雲端模型能不能思考（模型選擇清單標示用，不連線）
- GET /api/thinking-models/forced                              D-072：使用者勾選「強制使用思考模式」的模型
- PUT /api/thinking-models/forced                              D-072：勾選／取消「強制使用思考模式」

判斷規則見 app.services.thinking_support（不發聊天訊息測試，只讀已知的能力資訊）。
可帶 api_key_id（金鑰自己綁的網址優先，規則同 /chat，P-06）或 base_url（無金鑰的自架模式）。
自架端點會用金鑰（若有）讀伺服器的模型資訊端點；網址與金鑰不會回傳、也不會記錄。
"""

from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto import get_crypto_service
from app.core.database import get_db
from app.services.keys_repository import BaseUrlOverrideError, KeysRepository, resolve_effective_base_url
from app.services.thinking_prefs import (
    SCOPE_CLOUD,
    SCOPE_SELF_HOSTED,
    read_forced_thinking,
    set_forced_thinking,
)
from app.services.thinking_support import apply_forced, resolve_thinking_support

router = APIRouter(prefix="/api/thinking-models", tags=["Thinking"])

MAX_MODEL_NAME_LENGTH = 255


class ThinkingCheckResponse(BaseModel):
    model: str
    supports_thinking: bool
    # False：模型固定會思考（開關鎖定為開）
    can_disable: bool
    # registry | litellm | litellm_params | lmstudio | ollama | llamacpp | name_rule | unknown
    source: str
    custom_endpoint: bool
    # D-072：使用者勾選了「強制使用思考模式」
    forced: bool = False
    # D-072：「關」的實際效果 off｜minimum｜default｜locked
    off_effect: str = "off"


class ThinkingCatalogItem(BaseModel):
    model: str
    supports_thinking: bool
    can_disable: bool
    forced: bool
    off_effect: str


class ThinkingCatalogResponse(BaseModel):
    models: List[ThinkingCatalogItem]


class ForcedThinkingResponse(BaseModel):
    cloud: List[str]
    self_hosted: List[str]


class ForcedThinkingRequest(BaseModel):
    model: str = Field(..., min_length=1, max_length=MAX_MODEL_NAME_LENGTH)
    scope: Literal["cloud", "self_hosted"]
    force: bool


def _error(http_status: int, code: str, message: str) -> None:
    raise HTTPException(
        status_code=http_status,
        detail={"error": {"code": code, "http_status": http_status, "message": message, "details": {}}},
    )


@router.get("/check", response_model=ThinkingCheckResponse)
async def check_thinking(
    model: str = Query(..., min_length=1, max_length=MAX_MODEL_NAME_LENGTH),
    api_key_id: Optional[int] = Query(None),
    base_url: Optional[str] = Query(None, max_length=2048),
    db: AsyncSession = Depends(get_db),
):
    model_name = model.strip()
    if not model_name:
        _error(422, "VALIDATION_ERROR", "請指定模型名稱")

    key_obj = None
    if api_key_id is not None:
        key_obj = await KeysRepository(db).get_by_id(api_key_id, include_deleted=False)
        if not key_obj:
            _error(409, "KEY_UNUSABLE", "此金鑰不存在或已被刪除")
    try:
        effective = resolve_effective_base_url(key_obj, base_url)
    except BaseUrlOverrideError as exc:
        _error(409, "KEY_UNUSABLE", str(exc))
        return  # pragma: no cover

    api_key: Optional[str] = None
    if key_obj is not None and key_obj.encrypted_key:
        try:
            api_key = get_crypto_service().decrypt(key_obj.encrypted_key)
        except Exception:
            api_key = None  # 解密失敗就不帶金鑰查（查不到時視為不支援，不擋使用者）

    support = await resolve_thinking_support(model_name, effective, api_key=api_key)
    return ThinkingCheckResponse(model=model_name, **support.public())


def _catalog_sync(forced_cloud: List[str]) -> List[ThinkingCatalogItem]:
    """內建雲端模型逐一判斷（只讀註冊表與 LiteLLM 內附資料，不連線，不花 Token）。"""
    from app.services.llm import MODEL_REGISTRY
    from app.services.thinking_support import _cloud_support_sync

    items: List[ThinkingCatalogItem] = []
    for name in MODEL_REGISTRY:
        support = apply_forced(_cloud_support_sync(name), name in forced_cloud)
        items.append(
            ThinkingCatalogItem(
                model=name,
                supports_thinking=support.supports_thinking,
                can_disable=support.can_disable,
                forced=support.forced,
                off_effect=support.off_effect(),
            )
        )
    return items


@router.get("/catalog", response_model=ThinkingCatalogResponse)
async def thinking_catalog():
    forced = await read_forced_thinking()
    items = await run_in_threadpool(_catalog_sync, forced[SCOPE_CLOUD])
    return ThinkingCatalogResponse(models=items)


@router.get("/forced", response_model=ForcedThinkingResponse)
async def get_forced_thinking():
    forced = await read_forced_thinking()
    return ForcedThinkingResponse(cloud=forced[SCOPE_CLOUD], self_hosted=forced[SCOPE_SELF_HOSTED])


@router.put("/forced", response_model=ForcedThinkingResponse)
async def put_forced_thinking(req: ForcedThinkingRequest):
    model_name = req.model.strip()
    if not model_name:
        _error(422, "VALIDATION_ERROR", "請指定模型名稱")
    if req.scope == SCOPE_CLOUD and req.force:
        from app.services.llm import MODEL_REGISTRY
        from app.services.thinking_support import _cloud_support_sync

        if model_name not in MODEL_REGISTRY:
            _error(422, "THINKING_FORCE_UNKNOWN_MODEL", "找不到這個雲端模型")
        support = await run_in_threadpool(_cloud_support_sync, model_name)
        if not support.supports_thinking:
            # 送思考參數給不會思考的雲端模型會直接錯誤
            _error(422, "THINKING_FORCE_UNSUPPORTED", "這個雲端模型沒有思考模式，不能強制開啟")
    forced = await set_forced_thinking(req.scope, model_name, req.force)
    return ForcedThinkingResponse(cloud=forced[SCOPE_CLOUD], self_hosted=forced[SCOPE_SELF_HOSTED])
