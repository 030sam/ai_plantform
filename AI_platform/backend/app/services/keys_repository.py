import datetime
from typing import List, Optional
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.api_keys import APIKey
from app.models.chat_modes import ChatMode
from app.core.crypto import get_crypto_service


class BaseUrlOverrideError(ValueError):
    """使用已儲存金鑰時，禁止請求端以不符的 base_url 覆蓋金鑰端點（P-06）。"""


SELF_HOSTED_PROVIDERS = ("custom", "openai")
# D-050：只用於網頁搜尋的金鑰類型，不能拿來對話、生圖、PDF 或看圖
SEARCH_ONLY_PROVIDERS = ("tavily",)


def resolve_effective_base_url(
    key_obj: Optional[APIKey],
    raw_req_base_url: Optional[str],
) -> Optional[str]:
    """
    依 P-06 安全原則決定本次請求的 base_url：
    - 指定了儲存的金鑰時，優先且僅採用金鑰自身的 base_url；
      若請求另外夾帶不相符的 base_url（包含雲端 Key 配自架網址），立即拒絕以防金鑰外洩。
    - 未指定金鑰時，方可使用請求端的自架 base_url。
    """
    req_url = (raw_req_base_url or "").strip() or None
    if key_obj is None:
        return req_url

    key_url = (key_obj.base_url or "").strip() or None
    provider = (getattr(key_obj, "provider", "") or "").strip().lower()
    if provider in SEARCH_ONLY_PROVIDERS:
        raise BaseUrlOverrideError("Tavily 金鑰只能用於網頁搜尋，不能拿來對話；請改選模型用的金鑰。")
    if req_url is not None and key_url is None and provider in SELF_HOSTED_PROVIDERS:
        # P-15：自架類型（custom / openai 相容）且本身未綁定網址的金鑰，原本就是設計給使用者指定端點用，
        # 允許採用請求端的 base_url；雲端供應商（gemini / anthropic）的金鑰仍一律禁止覆蓋（P-06）。
        return req_url
    if req_url is not None:
        key_norm = key_url.rstrip("/") if key_url else None
        req_norm = req_url.rstrip("/")
        if key_norm is None or req_norm != key_norm:
            raise BaseUrlOverrideError(
                "已選擇儲存的金鑰時，禁止覆蓋其端點網址；若要使用自架端點請改選「無金鑰自架 API」或對應的自架金鑰。"
            )
    return key_url


class KeysRepository:
    """
    APIKey Repository 層
    嚴格規範 (06-spec-amendments.md §A)：
    - 取得可用 Key 一律預設過濾 `deleted_at IS NULL`
    - 禁止在路由中直接裸查 APIKey
    - 軟刪除時：在同一交易內設 deleted_at、將 encrypted_key 設為 NULL、關聯的模式預設 Key 設為 NULL
    """
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_all(self, include_deleted: bool = False) -> List[APIKey]:
        stmt = select(APIKey)
        if not include_deleted:
            stmt = stmt.where(APIKey.deleted_at.is_(None))
        stmt = stmt.order_by(APIKey.created_at.desc())
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def get_by_id(self, key_id: int, include_deleted: bool = False) -> Optional[APIKey]:
        stmt = select(APIKey).where(APIKey.id == key_id)
        if not include_deleted:
            stmt = stmt.where(APIKey.deleted_at.is_(None))
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_by_alias(self, alias: str, include_deleted: bool = False) -> Optional[APIKey]:
        stmt = select(APIKey).where(APIKey.alias == alias)
        if not include_deleted:
            stmt = stmt.where(APIKey.deleted_at.is_(None))
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def create(
        self,
        alias: str,
        provider: str,
        plain_key: str,
        base_url: Optional[str] = None,
        billing_mode: str = "free",
        soft_limit_tokens: Optional[int] = None,
        hard_limit_tokens: Optional[int] = None,
        soft_limit_usd: Optional[float] = None,
        hard_limit_usd: Optional[float] = None,
        allow_unknown_price: bool = False,
    ) -> APIKey:
        crypto = get_crypto_service()
        encrypted = crypto.encrypt(plain_key)
        last4 = crypto.get_last4(plain_key)

        key_obj = APIKey(
            alias=alias,
            provider=provider,
            encrypted_key=encrypted,
            key_last4=last4,
            base_url=base_url,
            billing_mode=billing_mode,
            soft_limit_tokens=soft_limit_tokens,
            hard_limit_tokens=hard_limit_tokens,
            soft_limit_usd=soft_limit_usd,
            hard_limit_usd=hard_limit_usd,
            allow_unknown_price=allow_unknown_price,
        )
        self.db.add(key_obj)
        await self.db.commit()
        await self.db.refresh(key_obj)
        return key_obj

    async def update(
        self,
        key_id: int,
        alias: Optional[str] = None,
        plain_key: Optional[str] = None,
        base_url: Optional[str] = None,
        billing_mode: Optional[str] = None,
        soft_limit_tokens: Optional[int] = None,
        hard_limit_tokens: Optional[int] = None,
        soft_limit_usd: Optional[float] = None,
        hard_limit_usd: Optional[float] = None,
        allow_unknown_price: Optional[bool] = None,
    ) -> Optional[APIKey]:
        key_obj = await self.get_by_id(key_id, include_deleted=False)
        if not key_obj:
            return None

        if alias is not None:
            key_obj.alias = alias
        if plain_key is not None:
            crypto = get_crypto_service()
            key_obj.encrypted_key = crypto.encrypt(plain_key)
            key_obj.key_last4 = crypto.get_last4(plain_key)
        if base_url is not None:
            key_obj.base_url = base_url
        if billing_mode is not None:
            key_obj.billing_mode = billing_mode
        if soft_limit_tokens is not None:
            key_obj.soft_limit_tokens = soft_limit_tokens
        if hard_limit_tokens is not None:
            key_obj.hard_limit_tokens = hard_limit_tokens
        if soft_limit_usd is not None:
            key_obj.soft_limit_usd = soft_limit_usd
        if hard_limit_usd is not None:
            key_obj.hard_limit_usd = hard_limit_usd
        if allow_unknown_price is not None:
            key_obj.allow_unknown_price = allow_unknown_price

        key_obj.updated_at = datetime.datetime.now(datetime.timezone.utc)
        await self.db.commit()
        await self.db.refresh(key_obj)
        return key_obj

    async def soft_delete(self, key_id: int) -> bool:
        """
        執行軟刪除：
        同一交易內：
        1. 設定 deleted_at
        2. 清空密文 encrypted_key = NULL
        3. 將 chat_modes.default_api_key_id 指向此 Key 者設為 NULL
        """
        key_obj = await self.get_by_id(key_id, include_deleted=False)
        if not key_obj:
            return False

        now = datetime.datetime.now(datetime.timezone.utc)
        key_obj.deleted_at = now
        key_obj.encrypted_key = None  # 清空密文防外洩

        # 解除模式綁定
        await self.db.execute(
            update(ChatMode)
            .where(ChatMode.default_api_key_id == key_id)
            .values(default_api_key_id=None)
        )

        await self.db.commit()
        return True
