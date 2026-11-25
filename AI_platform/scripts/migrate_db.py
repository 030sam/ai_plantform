"""
資料庫遷移工具 (scripts/migrate_db.py) - P1-30
- 執行 `alembic upgrade head`，失敗即停止（不默默忽略）
- 若偵測到「已有資料但尚未納入 Alembic 版控」之既有正式資料庫：
  不重建資料表，提示先執行 scripts\\backup_db.bat 備份，並可用 `--stamp-baseline` 安全標記基準版本後再升級。
"""
import argparse
import asyncio
import subprocess
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
BACKEND_DIR = BASE_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


async def _inspect_db_state() -> dict:
    from sqlalchemy import inspect
    from app.core.database import engine

    try:
        async with engine.connect() as conn:
            def _check(sync_conn):
                inspector = inspect(sync_conn)
                tables = set(inspector.get_table_names())
                return {
                    "connected": True,
                    "has_alembic": "alembic_version" in tables,
                    "has_existing_tables": "api_keys" in tables,
                    "tables": sorted(tables),
                }

            return await conn.run_sync(_check)
    except Exception as exc:
        return {"connected": False, "error": str(exc)}
    finally:
        await engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(description="AI 平台 Alembic 資料庫遷移腳本")
    parser.add_argument(
        "--stamp-baseline",
        action="store_true",
        help="將既有資料庫安全標記為 0001_initial 基準版本後升級至 head（請先執行 backup_db.bat 備份）",
    )
    args = parser.parse_args()

    print(">> 呼叫檔案：scripts\\migrate_db.py")
    state = asyncio.run(_inspect_db_state())
    if not state.get("connected"):
        print(f"   [FAIL] 無法連線資料庫進行遷移檢查：{state.get('error')}")
        return 1

    if state.get("has_existing_tables") and not state.get("has_alembic"):
        if not args.stamp_baseline:
            print("   [WARN] 偵測到既有資料庫尚未建立 alembic_version 紀錄。")
            print("   -> 為保護正式資料，不會自動重建資料表！")
            print("   -> 請先執行備份：AI_platform\\scripts\\backup_db.bat")
            print("   -> 備份完成後，執行以下命令標記基準並完成遷移：")
            print("      .venv\\Scripts\\python.exe scripts\\migrate_db.py --stamp-baseline")
            return 2

        print("   >> [備份提醒] 正在將既有資料庫安全標記為基準版本 (alembic stamp 0001_initial)...")
        rc_stamp = subprocess.call(
            [sys.executable, "-m", "alembic", "stamp", "0001_initial"],
            cwd=str(BACKEND_DIR),
        )
        if rc_stamp != 0:
            print("   [FAIL] alembic stamp 0001_initial 失敗。")
            return rc_stamp

    cmd = [sys.executable, "-m", "alembic", "upgrade", "head"]
    print(f"   >> 指令：{' '.join(cmd)} (於 backend 目錄)")
    rc = subprocess.call(cmd, cwd=str(BACKEND_DIR))
    if rc != 0:
        print("   [FAIL] alembic upgrade head 失敗，啟動已中止。")
        return rc

    print("   [OK] Alembic 資料庫遷移完成 (head)。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
