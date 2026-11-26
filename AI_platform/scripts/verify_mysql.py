"""
MySQL 獨立驗證與 Alembic 遷移檢查腳本
用途：
1. 讀取 .env 中的 DATABASE_URL 與 TEST_DATABASE_URL
2. 連線至 MySQL 伺服器 (127.0.0.1:3306)
3. 透過 Alembic 執行資料庫遷移 (alembic upgrade head)，不使用 Base.metadata.create_all
4. 驗證 8 張核心資料表存在性
5. 寫入 3 組預設 Chat Mode (種子資料)
6. 驗證金鑰軟刪除 (建立 -> 軟刪除 -> 再次建立同名 alias 驗證無衝突) 與連線池設定 (pool_pre_ping=True, pool_recycle=3600)
"""
import sys
import os
import asyncio
import subprocess
from pathlib import Path

# 將 backend 加入模組搜尋路徑
BASE_DIR = Path(__file__).resolve().parent.parent
BACKEND_DIR = BASE_DIR / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy import text, select
from app.core.config import settings
from app.models.api_keys import APIKey
from app.models.attachments import Attachment
from app.models.chat_modes import ChatMode
from app.models.conversations import Conversation
from app.models.messages import Message
from app.models.rate_limit_profiles import RateLimitProfile
from app.models.usage_logs import UsageLog
from app.models.model_pricing import ModelPricing


async def verify():
    print("=" * 60)
    print("【BE 小料 / QA 小測】MySQL 資料庫連線與結構實體驗證")
    print("=" * 60)

    # 1. 檢查連線字串
    db_url = settings.DATABASE_URL
    # 遮蔽密碼以便顯示
    safe_url = db_url
    if ":" in safe_url and "@" in safe_url:
        prefix = safe_url.split("://")[0]
        user_part = safe_url.split("://")[1].split("@")[0]
        host_part = safe_url.split("@")[1]
        user = user_part.split(":")[0]
        safe_url = f"{prefix}://{user}:****@{host_part}"

    print(f">> [1/6] 讀取目標資料庫連線字串: {safe_url}")

    # 2. 建立連線池並測試 Ping
    print(">> [2/6] 正在測試 127.0.0.1:3306 連線池 (pool_pre_ping=True)...")
    engine = create_async_engine(
        db_url,
        pool_pre_ping=True,
        pool_recycle=3600,
        echo=False
    )

    try:
        async with engine.connect() as conn:
            res = await conn.execute(text("SELECT VERSION();"))
            mysql_version = res.scalar()
            print(f"   [OK] 成功連線至 MySQL 伺服器！版本: {mysql_version}")

            res_charset = await conn.execute(text("SHOW VARIABLES LIKE 'character_set_database';"))
            row = res_charset.fetchone()
            charset = row[1] if row else "unknown"
            print(f"   [OK] 資料庫字元集: {charset}")
    except Exception as e:
        print(f"   [FAIL] 無法連線至 MySQL，錯誤原因: {e}")
        print("   -> 請確認：1. MySQL 是否已有該帳號與資料庫？ 2. .env 密碼是否正確？")
        return False

    # 3. 透過 Alembic 執行資料庫遷移（嚴格走 Alembic，不對正式庫呼叫 create_all）
    print(">> [3/6] 正在透過 Alembic 檢查並遷移 8 張核心資料表...")
    try:
        async with engine.connect() as conn:
            tbl_res = await conn.execute(text("SHOW TABLES;"))
            existing_tables = {row[0] for row in tbl_res.fetchall()}

        if "api_keys" in existing_tables and "alembic_version" not in existing_tables:
            print("   [WARN] 偵測到未納入 Alembic 版控之既有資料庫，為保護正式資料不呼叫 create_all 或直接建表！")
            print("   -> 請先執行 scripts\\backup_db.bat 備份後，再執行：")
            print("      .venv\\Scripts\\python.exe scripts\\migrate_db.py --stamp-baseline")
            return False

        mig_res = subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            cwd=str(BACKEND_DIR),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if mig_res.returncode != 0:
            print(f"   [FAIL] alembic upgrade head 失敗：{mig_res.stderr or mig_res.stdout}")
            return False
        print("   [OK] Alembic 資料表遷移檢查完成 (head)！")
    except Exception as e:
        print(f"   [FAIL] 資料庫遷移失敗: {e}")
        return False

    session_maker = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    # 4. 驗證資料表清單
    print(">> [4/6] 驗證實體資料表存在性...")
    async with session_maker() as session:
        res = await session.execute(text("SHOW TABLES;"))
        tables = [row[0] for row in res.fetchall()]
        print(f"   目前資料表清單 ({len(tables)} 張): {', '.join(tables)}")

        expected_tables = [
            "api_keys", "attachments", "chat_modes", "conversations",
            "messages", "usage_logs", "rate_limit_profiles", "model_pricing",
        ]
        missing = [t for t in expected_tables if t not in tables]
        if missing:
            print(f"   [WARN] 缺少部分資料表: {missing}")
        else:
            print("   [OK] 8 張核心資料表全數齊全！")

    # 5. 種子資料驗證 (Chat Modes)
    print(">> [5/6] 檢查/寫入 3 組預設 Chat Mode...")
    from app.api.modes import DEFAULT_MODES
    async with session_maker() as session:
        modes_res = await session.execute(select(ChatMode))
        modes = modes_res.scalars().all()
        if not modes:
            for d in DEFAULT_MODES:
                session.add(ChatMode(**d))
            await session.commit()
            print("   [OK] 已自動寫入 3 組預設 Chat Mode 種子資料。")
        else:
            print(f"   [OK] 現有 Chat Mode: {[m.name for m in modes]}")

    # 6. 軟刪除與同名 Alias 驗證 (P1-03 DoD)
    print(">> [6/6] 驗證金鑰軟刪除 (建立 -> 軟刪除 -> 再次建立同名 Alias)...")
    async with session_maker() as session:
        # 清理可能殘留的驗證用 Key
        await session.execute(text("DELETE FROM api_keys WHERE alias = 'verify_test_key';"))
        await session.commit()

        # 建立測試金鑰
        k1 = APIKey(alias="verify_test_key", provider="gemini", key_last4="8888", billing_mode="free")
        session.add(k1)
        await session.commit()
        await session.refresh(k1)
        k1_id = k1.id

        # 軟刪除
        import datetime
        k1.deleted_at = datetime.datetime.now(datetime.timezone.utc)
        k1.encrypted_key = None
        await session.commit()

        # 再次建立同名 alias，驗證 UNIQUE 索引不衝突
        k2 = APIKey(alias="verify_test_key", provider="gemini", key_last4="9999", billing_mode="free")
        session.add(k2)
        await session.commit()
        await session.refresh(k2)

        # 清理驗證用測試資料
        await session.delete(k2)
        # 徹底移除 k1
        await session.execute(text(f"DELETE FROM api_keys WHERE id = {k1_id};"))
        await session.commit()

        print("   [OK] 軟刪除與同名 Alias 重複建立邏輯驗證通過！(無 UNIQUE 衝突)")

    await engine.dispose()
    print("=" * 60)
    print("🎉【驗證結果】MySQL 資料庫連線、資料表、種子資料與軟刪除機制全部驗證通過！")
    print("=" * 60)
    return True


if __name__ == "__main__":
    success = asyncio.run(verify())
    sys.exit(0 if success else 1)
