from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.database import get_db
from app.schemas.key_schemas import KeyCreateRequest, KeyUpdateRequest, KeyResponse
from app.services.keys_repository import KeysRepository
from app.services.fake_provider import FakeProvider
from app.core.config import settings

router = APIRouter(prefix="/api/keys", tags=["API Keys"])


def to_key_response(key_obj) -> KeyResponse:
    limits = {
        "soft_tokens": key_obj.soft_limit_tokens,
        "hard_tokens": key_obj.hard_limit_tokens,
        "soft_usd": float(key_obj.soft_limit_usd) if key_obj.soft_limit_usd is not None else None,
        "hard_usd": float(key_obj.hard_limit_usd) if key_obj.hard_limit_usd is not None else None,
    }
    # 依 Q22：僅 Google Gemini 的免費額度適用「內容依 Google 條款可能被用於改進服務」提示
    notice = "google_free_tier_notice" if (key_obj.provider and key_obj.provider.lower() == "gemini" and key_obj.billing_mode == "free") else None
    return KeyResponse(
        id=key_obj.id,
        alias=key_obj.alias,
        provider=key_obj.provider,
        key_last4=key_obj.key_last4,
        base_url=key_obj.base_url,
        billing_mode=key_obj.billing_mode,
        allow_unknown_price=bool(getattr(key_obj, "allow_unknown_price", False)),
        limits=limits,
        is_deleted=key_obj.deleted_at is not None,
        deleted_at=key_obj.deleted_at,
        data_policy_notice=notice,
        created_at=key_obj.created_at
    )


@router.get("", response_model=List[KeyResponse])
async def list_keys(
    include_deleted: bool = Query(False, description="是否包含已刪除的金鑰 (供歷史顯示)"),
    db: AsyncSession = Depends(get_db)
):
    repo = KeysRepository(db)
    keys = await repo.get_all(include_deleted=include_deleted)
    return [to_key_response(k) for k in keys]


@router.post("", response_model=KeyResponse, status_code=status.HTTP_201_CREATED)
async def create_key(
    req: KeyCreateRequest,
    db: AsyncSession = Depends(get_db)
):
    repo = KeysRepository(db)
    # 檢查 active_alias 衝突
    existing = await repo.get_by_alias(req.alias, include_deleted=False)
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"別名 '{req.alias}' 已存在，請使用不同名稱。"
        )

    # D-050：Tavily 金鑰只用於網頁搜尋：不綁網址、不設 Token／金額上限（搜尋次數看「本月已搜尋」）
    search_only = req.provider == "tavily"
    new_key = await repo.create(
        alias=req.alias,
        provider=req.provider,
        plain_key=req.api_key,
        base_url=None if search_only else req.base_url,
        billing_mode="free" if search_only else req.billing_mode,
        soft_limit_tokens=None if search_only else req.soft_limit_tokens,
        hard_limit_tokens=None if search_only else req.hard_limit_tokens,
        soft_limit_usd=None if search_only else req.soft_limit_usd,
        hard_limit_usd=None if search_only else req.hard_limit_usd,
        allow_unknown_price=False if search_only else req.allow_unknown_price,
    )
    return to_key_response(new_key)


@router.patch("/{key_id}", response_model=KeyResponse)
async def update_key(
    key_id: int,
    req: KeyUpdateRequest,
    db: AsyncSession = Depends(get_db)
):
    repo = KeysRepository(db)
    # D-065：改名時也要檢查別名是否和其他金鑰重複（原本會撞到資料庫唯一限制而回 500）
    if req.alias is not None:
        same_alias = await repo.get_by_alias(req.alias, include_deleted=False)
        if same_alias is not None and same_alias.id != key_id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"別名 '{req.alias}' 已存在，請使用不同名稱。"
            )
    updated = await repo.update(
        key_id=key_id,
        alias=req.alias,
        plain_key=req.api_key,
        base_url=req.base_url,
        billing_mode=req.billing_mode,
        soft_limit_tokens=req.soft_limit_tokens,
        hard_limit_tokens=req.hard_limit_tokens,
        soft_limit_usd=req.soft_limit_usd,
        hard_limit_usd=req.hard_limit_usd,
        allow_unknown_price=req.allow_unknown_price,
    )
    if not updated:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到該金鑰或金鑰已刪除")
    return to_key_response(updated)


@router.delete("/{key_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_key(
    key_id: int,
    db: AsyncSession = Depends(get_db)
):
    repo = KeysRepository(db)
    success = await repo.soft_delete(key_id)
    if not success:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到該金鑰或已被刪除")
    return None


@router.post("/{key_id}/test")
async def test_key_connection(
    key_id: int,
    db: AsyncSession = Depends(get_db)
):
    """
    測試連線端點 (依 Q16：測試與本機 Mock 走 FakeProvider)
    """
    repo = KeysRepository(db)
    key_obj = await repo.get_by_id(key_id, include_deleted=False)
    if not key_obj:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="找不到該金鑰或已刪除")

    # D-050：Tavily 金鑰這裡不測試（測一次就扣一次搜尋額度），改用實際搜尋確認
    if (key_obj.provider or "").lower() == "tavily":
        return {
            "status": "unverified",
            "message": "Tavily 金鑰不在這裡測試（每測一次就用掉一次搜尋額度）；請在對話開啟「搜尋」送出一則訊息確認。",
        }

    # P-16：Live 模式下不得以 Mock 結果冒充真實連線成功。
    # 依硬性規範 #14 本端點不主動發出真實上游請求，改回報「未驗證」並引導使用者以實際對話確認。
    if (settings.LLM_MODE or "mock").lower() != "mock":
        return {
            "status": "unverified",
            "message": (
                "目前為真實模式（Live），此按鈕不會實際呼叫供應商，無法驗證金鑰是否有效；"
                "請直接送出一則簡短訊息確認，錯誤時會顯示完整的錯誤分類。"
            ),
        }

    # 模擬連線測試（僅 Mock 模式）
    fake = FakeProvider()
    try:
        async for _ in fake.acompletion(
            model="gemini-3.5-flash-lite" if key_obj.provider == "gemini" else "claude-sonnet-5-5",
            messages=[{"role": "user", "content": "ping"}],
            api_key="mock"
        ):
            pass
        return {"status": "ok", "message": f"{key_obj.provider} 連線測試成功 (Mock 驗證)"}
    except Exception as e:
        return {"status": "error", "message": f"連線測試失敗: {str(e)}"}
