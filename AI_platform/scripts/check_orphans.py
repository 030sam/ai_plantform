"""
附件孤兒檔案與孤兒紀錄檢查工具 (P2-11)

檢查項目：
1. DB `attachments` 資料表有紀錄，但磁碟找不到對應檔案
2. `STORAGE_DIR/uploads/` 磁碟有檔案（.pdf / .extracted.json），但 DB 無對應紀錄

預設行為：僅列出報告，絕不自動刪除任何檔案或資料庫紀錄（可傳入 --delete 才執行磁碟清理）。
"""

import argparse
import asyncio
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

BASE_DIR = Path(__file__).resolve().parent.parent
BACKEND_DIR = BASE_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import settings
from app.models.attachments import Attachment
from app.services.storage import StorageService


async def scan_orphans(
    db_url: Optional[str] = None,
    storage_dir: Optional[Path] = None,
) -> Dict[str, List[str]]:
    """
    掃描資料庫與儲存目錄的不一致項目，回傳：
    - missing_on_disk: DB 有紀錄但實檔遺失之 storage_relpath 清單
    - orphan_files_on_disk: 磁碟存在但 DB 無對應紀錄之相對路徑清單
    """
    storage = StorageService(base_dir=storage_dir)
    target_db_url = db_url or settings.DATABASE_URL

    is_sqlite = "sqlite" in target_db_url.lower()
    kwargs: Dict[str, Any] = {"echo": False}
    if not is_sqlite:
        kwargs.update({"pool_pre_ping": True, "pool_recycle": 3600})

    engine = create_async_engine(target_db_url, **kwargs)
    session_maker = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    db_relpaths: set[str] = set()
    missing_on_disk: List[str] = []

    try:
        async with session_maker() as session:
            rows = (await session.execute(select(Attachment.storage_relpath))).scalars().all()
            for rel in rows:
                norm_rel = str(rel).replace("\\", "/")
                db_relpaths.add(norm_rel)
                try:
                    abs_path = storage.resolve_safe_path(norm_rel)
                    if not abs_path.exists():
                        missing_on_disk.append(norm_rel)
                except Exception:
                    missing_on_disk.append(norm_rel)
    finally:
        await engine.dispose()

    expected_disk_paths: set[str] = set(db_relpaths)
    for rel in db_relpaths:
        try:
            expected_disk_paths.add(storage.get_sidecar_relpath(rel))
        except Exception:
            pass

    orphan_files_on_disk: List[str] = []
    uploads_dir = storage.base_dir / "uploads"
    if uploads_dir.exists():
        for file_path in sorted(uploads_dir.rglob("*")):
            if not file_path.is_file():
                continue
            rel_posix = file_path.relative_to(storage.base_dir).as_posix()
            if rel_posix not in expected_disk_paths:
                orphan_files_on_disk.append(rel_posix)

    return {
        "missing_on_disk": sorted(missing_on_disk),
        "orphan_files_on_disk": sorted(orphan_files_on_disk),
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="檢查附件資料庫紀錄與本機儲存目錄的一致性（預設僅報告不刪除）")
    parser.add_argument("--db-url", default=None, help="覆寫資料庫連線字串（測試用途）")
    parser.add_argument("--storage-dir", default=None, help="覆寫儲存根目錄（測試用途）")
    parser.add_argument("--delete-disk-orphans", action="store_true", help="明確授權刪除磁碟孤兒檔案（預設停用）")
    args = parser.parse_args(argv)

    storage_override = Path(args.storage_dir).resolve() if args.storage_dir else None
    report = asyncio.run(scan_orphans(db_url=args.db_url, storage_dir=storage_override))

    missing = report["missing_on_disk"]
    orphans = report["orphan_files_on_disk"]

    print("=" * 60)
    print("  AI Platform 附件孤兒檢查報告 (P2-11)")
    print("=" * 60)
    print(f"DB 有紀錄但磁碟檔案不存在: {len(missing)} 筆")
    for item in missing:
        print(f"  [MISSING_FILE] {item}")

    print(f"磁碟有檔案但 DB 無紀錄:     {len(orphans)} 筆")
    for item in orphans:
        print(f"  [ORPHAN_FILE]  {item}")

    if args.delete_disk_orphans and orphans:
        storage = StorageService(base_dir=storage_override)
        for item in orphans:
            storage._delete_path_sync(storage.resolve_safe_path(item))
        print(f"已依 --delete-disk-orphans 清理 {len(orphans)} 個磁碟孤兒檔案。")
    elif orphans:
        print("\n提示：預設僅報告不刪除任何檔案。")

    return 0


if __name__ == "__main__":
    sys.exit(main())
