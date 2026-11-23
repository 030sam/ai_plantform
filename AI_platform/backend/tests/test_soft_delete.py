import pytest
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from app.core.database import Base
from app.services.keys_repository import KeysRepository


@pytest.fixture
async def test_session():
    """建立獨立的測試 async session (使用命名符合規範的 SQLite test db)"""
    engine = create_async_engine("sqlite+aiosqlite:///./ai_platform_test.db", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    session_maker = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with session_maker() as session:
        yield session

    await engine.dispose()
    # 測試後移除暫存測試檔
    import os
    if os.path.exists("./ai_platform_test.db"):
        try:
            os.remove("./ai_platform_test.db")
        except Exception:
            pass


@pytest.mark.asyncio
async def test_api_key_soft_delete_and_recreate_alias(test_session: AsyncSession):
    """
    驗證軟刪除行爲 (T-12, 06-spec-amendments.md §A)：
    1. 刪除後 deleted_at 有值且 encrypted_key 設為 NULL
    2. 列表預設不含已刪除 Key
    3. 同名別名在軟刪除後可重新建立成功
    """
    repo = KeysRepository(test_session)

    # 1. 建立第一個名為 "工作金鑰" 的 Key
    key1 = await repo.create(
        alias="工作金鑰",
        provider="gemini",
        plain_key="AIzaSyFirstSecretKey123456",
        billing_mode="free"
    )
    assert key1.id is not None
    assert key1.deleted_at is None
    assert key1.encrypted_key is not None

    # 2. 執行軟刪除
    delete_success = await repo.soft_delete(key1.id)
    assert delete_success is True

    # 驗證軟刪除狀態
    deleted_key = await repo.get_by_id(key1.id, include_deleted=True)
    assert deleted_key.deleted_at is not None
    assert deleted_key.encrypted_key is None  # 密文已清空

    # 驗證預設查詢不會查到已刪除者
    active_keys = await repo.get_all(include_deleted=False)
    assert len(active_keys) == 0

    # 3. 重新建立相同別名 "工作金鑰"
    key2 = await repo.create(
        alias="工作金鑰",
        provider="anthropic",
        plain_key="sk-ant-secondSecretKey123456",
        billing_mode="paid"
    )
    assert key2.id != key1.id
    assert key2.alias == "工作金鑰"
    assert key2.deleted_at is None

    # 列表只包含新金鑰
    all_active = await repo.get_all(include_deleted=False)
    assert len(all_active) == 1
    assert all_active[0].id == key2.id
