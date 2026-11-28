"""
Windows 本機 MySQL 資料庫備份工具 (scripts/backup_db.py) - P1-19
依據 06-spec-amendments.md §D 與硬性規範 #19 / #20：
- 全程 UTF-8 與 pathlib 處理，不透過 cmd.exe 直接解析中文或 >> 重新導向
- 憑證檔讀取 %USERPROFILE%\\.ai_platform_backup.cnf，不在指令列暴露密碼
- 自動偵測 PATH 或 Program Files\\MySQL 內的 mysqldump.exe
"""

from __future__ import annotations

import argparse
import datetime
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Optional


def find_mysqldump(custom_path: Optional[str] = None) -> Optional[Path]:
    """尋找 mysqldump 執行檔（優先自訂路徑與 PATH，其次搜尋本機常見 MySQL 安裝目錄）。"""
    if custom_path:
        p = Path(custom_path)
        return p if p.is_file() else None

    found_in_path = shutil.which("mysqldump")
    if found_in_path:
        return Path(found_in_path)

    if os.name == "nt":
        roots = [
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "MySQL",
            Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "MySQL",
        ]
        for root in roots:
            if root.is_dir():
                matches = sorted(root.glob("**/bin/mysqldump.exe"), reverse=True)
                for m in matches:
                    if m.is_file():
                        return m
    return None


def get_default_backup_dir() -> Path:
    """預設存放於獨立磁碟 D:\\ai_platform_backups；若 D 槽不存在則改存專案旁 backups 目錄。"""
    if os.name == "nt" and Path("D:/").exists():
        return Path("D:/ai_platform_backups")
    return Path(__file__).resolve().parents[2] / "ai_platform_backups"


def get_default_cnf_file() -> Path:
    return Path.home() / ".ai_platform_backup.cnf"


def build_backup_filename(now: Optional[datetime.datetime] = None) -> str:
    ts = (now or datetime.datetime.now()).strftime("%Y%m%d_%H%M%S")
    return f"ai_platform_{ts}.sql"


def run_backup(
    backup_dir: Optional[Path] = None,
    cnf_file: Optional[Path] = None,
    mysqldump_path: Optional[str] = None,
    database_name: str = "ai_platform",
    dry_run: bool = False,
) -> int:
    print("==============================================================")
    print(" AI 平台 資料庫備份 (Windows / UTF-8)")
    print("==============================================================")
    print(">> 呼叫檔案：scripts\\backup_db.py")

    resolved_cnf = cnf_file or get_default_cnf_file()
    resolved_dir = backup_dir or get_default_backup_dir()

    if not resolved_cnf.is_file():
        print(f"[警告] 找不到備份憑證檔：{resolved_cnf}")
        print("請先於使用者家目錄建立該檔案（參考 AI_platform/docs/notes/backup.md），內容如下：")
        print("  [client]")
        print("  user=ai_platform")
        print("  password=你的資料庫密碼")
        return 1

    dump_bin = find_mysqldump(mysqldump_path)
    if dump_bin is None:
        print("[失敗] 找不到 mysqldump 執行檔。")
        print("請將 MySQL 安裝目錄下的 bin 資料夾加入系統 PATH，或以 --mysqldump-path 指定位置。")
        return 1

    resolved_dir.mkdir(parents=True, exist_ok=True)
    target_sql = resolved_dir / build_backup_filename()

    cmd = [
        str(dump_bin),
        f"--defaults-extra-file={resolved_cnf}",
        "--single-transaction",
        "--quick",
        database_name,
    ]
    print(f">> 執行指令：{dump_bin} --defaults-extra-file=\"{resolved_cnf}\" --single-transaction --quick {database_name} -> {target_sql}")

    if dry_run:
        print("[檢查] dry-run 模式通過，未實際寫出 SQL 檔案。")
        return 0

    try:
        with target_sql.open("wb") as out_f:
            proc = subprocess.run(cmd, stdout=out_f, stderr=subprocess.PIPE, check=False)
        if proc.returncode == 0:
            size_bytes = target_sql.stat().st_size if target_sql.exists() else 0
            print("\n[成功] 資料庫備份完成！")
            print(f"備份檔案：{target_sql}（{size_bytes:,} bytes）")
            print("提醒：.env 中的 FERNET_MASTER_KEY 與 AI_platform\\storage\\uploads\\ 請獨立備份至安全處。")
            print("==============================================================")
            return 0

        err_text = proc.stderr.decode("utf-8", errors="replace").strip()
        if target_sql.exists() and target_sql.stat().st_size == 0:
            target_sql.unlink(missing_ok=True)
        print(f"\n[失敗] 備份過程發生錯誤（exit={proc.returncode}）：{err_text or '請檢查憑證與 MySQL 服務。'}")
        print("==============================================================")
        return proc.returncode or 1
    except Exception as exc:
        if target_sql.exists() and target_sql.stat().st_size == 0:
            target_sql.unlink(missing_ok=True)
        print(f"\n[失敗] 無法執行 mysqldump：{exc}")
        print("==============================================================")
        return 1


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="AI 平台本機 MySQL 備份腳本")
    parser.add_argument("--backup-dir", type=Path, default=None, help="備份輸出目錄")
    parser.add_argument("--cnf-file", type=Path, default=None, help="MySQL 憑證檔路徑")
    parser.add_argument("--mysqldump-path", type=str, default=None, help="手動指定 mysqldump 執行檔路徑")
    parser.add_argument("--database", type=str, default="ai_platform", help="資料庫名稱（預設 ai_platform）")
    parser.add_argument("--dry-run", action="store_true", help="僅檢查憑證與 mysqldump 路徑，不實際匯出")
    args = parser.parse_args(argv)

    return run_backup(
        backup_dir=args.backup_dir,
        cnf_file=args.cnf_file,
        mysqldump_path=args.mysqldump_path,
        database_name=args.database,
        dry_run=args.dry_run,
    )


if __name__ == "__main__":
    sys.exit(main())
