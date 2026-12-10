"""
Windows 本機 MySQL 資料庫備份工具 (scripts/backup_db.py) - P1-19，D-063 修正
依據 06-spec-amendments.md §D 與硬性規範 #19 / #20：
- 全程 UTF-8 與 pathlib 處理，不透過 cmd.exe 直接解析中文或 >> 重新導向
- 憑證檔讀取 %USERPROFILE%\\.ai_platform_backup.cnf，不在指令列暴露密碼
- 自動偵測 PATH 或 Program Files\\MySQL 內的 mysqldump.exe

D-063（2026-12-10）：
- 不再使用 --single-transaction：MySQL 26.10 會要求 RELOAD／FLUSH_TABLES 權限，
  ai_platform 帳號執行會出現錯誤 1227。改用 mysqldump 預設的 --lock-tables
  （整個資料庫一起鎖住讀取，資料一致；ai_platform 在自己的資料庫有 LOCK TABLES 權限）。
- 加上 --no-tablespaces（不需 PROCESS 權限）、--set-gtid-purged=OFF、utf8mb4、--hex-blob。
- MySQL 26 的 mysqldump 會讀取系統的遮罩規則表（column_masking_policy），ai_platform 沒有權限。
  遇到權限錯誤時，若在互動視窗執行，會詢問一次 MySQL root 密碼後重試；
  密碼只寫進 %TEMP% 的暫存登入檔，用完立刻刪除，不出現在指令列、畫面或 log。
  也可以用 --root 直接用 root 備份。
"""

from __future__ import annotations

import argparse
import configparser
import datetime
import getpass
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Optional

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = "3306"

# 權限不足時的 MySQL 錯誤：1227（需要 RELOAD 等權限）、1142（SELECT command denied）、1044（資料庫存取被拒）
PRIVILEGE_ERROR_CODES = {1044, 1142, 1227}
PRIVILEGE_PATTERNS = (
    "command denied",
    "access denied; you need",
    "column_masking_policy",
)

DUMP_OPTIONS = [
    "--quick",
    "--no-tablespaces",
    "--set-gtid-purged=OFF",
    "--default-character-set=utf8mb4",
    "--hex-blob",
]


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


def read_cnf_connection(cnf_file: Path) -> tuple[str, str]:
    """從憑證檔讀 host／port（root 重試時沿用同一台 MySQL）；讀不到就用 127.0.0.1:3306。"""
    parser = configparser.ConfigParser(allow_no_value=True, strict=False, interpolation=None)
    try:
        parser.read(cnf_file, encoding="utf-8")
    except (configparser.Error, OSError, UnicodeDecodeError):
        return DEFAULT_HOST, DEFAULT_PORT
    if not parser.has_section("client"):
        return DEFAULT_HOST, DEFAULT_PORT
    host = (parser.get("client", "host", fallback=DEFAULT_HOST) or DEFAULT_HOST).strip().strip('"\'')
    port = (parser.get("client", "port", fallback=DEFAULT_PORT) or DEFAULT_PORT).strip().strip('"\'')
    return host or DEFAULT_HOST, port or DEFAULT_PORT


def option_file_value(password: str) -> Optional[str]:
    """把密碼寫成 MySQL 設定檔可用的值（加引號、跳脫反斜線）。同時含單、雙引號時無法安全表示，回傳 None。"""
    escaped = password.replace("\\", "\\\\")
    if '"' not in password:
        return f'"{escaped}"'
    if "'" not in password:
        return f"'{escaped}'"
    return None


class TempClientCnf:
    """暫存的 MySQL 登入設定檔（放在 %TEMP%，用完立刻刪除），避免密碼出現在指令列。"""

    def __init__(self, user: str, password: str, host: str = DEFAULT_HOST, port: str = DEFAULT_PORT):
        value = option_file_value(password)
        if value is None:
            raise ValueError("密碼同時含有單引號與雙引號")
        self.text = (
            "[client]\n"
            f"user={user}\n"
            f"password={value}\n"
            f"host={host}\n"
            f"port={port}\n"
        )
        self.path: Optional[Path] = None

    def __enter__(self) -> Path:
        fd, name = tempfile.mkstemp(prefix="aip_bk_", suffix=".cnf")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(self.text)
        self.path = Path(name)
        return self.path

    def __exit__(self, *exc) -> None:
        if self.path is not None:
            try:
                self.path.unlink()
            except OSError:
                pass


def build_dump_command(dump_bin: Path, cnf: Path, database_name: str, target_sql: Path) -> list[str]:
    return [
        str(dump_bin),
        f"--defaults-extra-file={cnf}",
        *DUMP_OPTIONS,
        f"--result-file={target_sql}",
        database_name,
    ]


def is_privilege_error(err_text: str) -> bool:
    text = (err_text or "").lower()
    for code in re.findall(r"\b(1\d{3})\b", text):
        if int(code) in PRIVILEGE_ERROR_CODES:
            return True
    return any(p in text for p in PRIVILEGE_PATTERNS)


def dump_looks_complete(target_sql: Path) -> bool:
    """mysqldump 正常結束時，檔案最後會有「-- Dump completed」。"""
    try:
        size = target_sql.stat().st_size
        with target_sql.open("rb") as fh:
            fh.seek(max(0, size - 300))
            return b"Dump completed" in fh.read()
    except OSError:
        return False


def _remove_partial(target_sql: Path) -> None:
    try:
        target_sql.unlink(missing_ok=True)
    except OSError:
        pass


def _run_dump(dump_bin: Path, cnf: Path, database_name: str, target_sql: Path) -> tuple[int, str]:
    cmd = build_dump_command(dump_bin, cnf, database_name, target_sql)
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    err_text = (proc.stderr or b"").decode("utf-8", errors="replace").strip()
    return proc.returncode, err_text


def ask_root_password() -> Optional[str]:
    """互動視窗才詢問 root 密碼；非互動（例如被其他程式以管線呼叫）直接回傳 None。"""
    if not sys.stdin or not sys.stdin.isatty():
        return None
    print()
    print("   MySQL 26 的 mysqldump 需要讀取系統的遮罩規則表，ai_platform 帳號沒有權限。")
    print("   請輸入 MySQL root 密碼重試（只用這一次，不會顯示、不會寫進 log 或任何檔案；直接按 Enter 取消）。")
    try:
        pw = getpass.getpass("   MySQL root 密碼（輸入時不會顯示）：")
    except (EOFError, KeyboardInterrupt):
        return None
    return pw or None


def run_backup(
    backup_dir: Optional[Path] = None,
    cnf_file: Optional[Path] = None,
    mysqldump_path: Optional[str] = None,
    database_name: str = "ai_platform",
    dry_run: bool = False,
    use_root: bool = False,
    allow_root_fallback: bool = True,
) -> int:
    print("==============================================================")
    print(" AI 平台 資料庫備份 (Windows / UTF-8)")
    print("==============================================================")
    print(">> 呼叫檔案：scripts\\backup_db.py")

    resolved_cnf = cnf_file or get_default_cnf_file()
    resolved_dir = backup_dir or get_default_backup_dir()

    if not use_root and not resolved_cnf.is_file():
        print(f"[警告] 找不到備份憑證檔：{resolved_cnf}")
        print("請先於使用者家目錄建立該檔案（setup.bat 選項 5 可以幫你建立），內容如下：")
        print("  [client]")
        print("  user=ai_platform")
        print("  password=你的資料庫密碼")
        print("或改用 MySQL root 備份：backup_db.bat --root")
        return 1

    dump_bin = find_mysqldump(mysqldump_path)
    if dump_bin is None:
        print("[失敗] 找不到 mysqldump 執行檔。")
        print("請將 MySQL 安裝目錄下的 bin 資料夾加入系統 PATH，或以 --mysqldump-path 指定位置。")
        return 1

    target_sql = resolved_dir / build_backup_filename()
    shown_cnf = "(暫存 root 登入檔)" if use_root else f"\"{resolved_cnf}\""
    print(f">> 執行指令：{dump_bin} --defaults-extra-file={shown_cnf} {' '.join(DUMP_OPTIONS)} "
          f"--result-file=\"{target_sql}\" {database_name}")
    print("   （不使用 --single-transaction：MySQL 26 需要 RELOAD 權限；改用預設的整庫鎖定讀取，備份期間寫入會稍等）")

    if dry_run:
        print("[檢查] dry-run 模式通過，未實際寫出 SQL 檔案。")
        return 0

    resolved_dir.mkdir(parents=True, exist_ok=True)
    host, port = read_cnf_connection(resolved_cnf) if resolved_cnf.is_file() else (DEFAULT_HOST, DEFAULT_PORT)

    try:
        if use_root:
            pw = ask_root_password()
            if pw is None:
                print("\n[取消] 沒有輸入 root 密碼，未備份。")
                print("==============================================================")
                return 1
            rc, err_text = _run_with_password(dump_bin, pw, host, port, database_name, target_sql)
        else:
            rc, err_text = _run_dump(dump_bin, resolved_cnf, database_name, target_sql)
            if rc != 0 and allow_root_fallback and is_privilege_error(err_text):
                _remove_partial(target_sql)
                print(f"\n[提示] ai_platform 帳號權限不足：{err_text.splitlines()[-1] if err_text else ''}")
                pw = ask_root_password()
                if pw is not None:
                    rc, err_text = _run_with_password(dump_bin, pw, host, port, database_name, target_sql)
                else:
                    print("   非互動執行或已取消，無法改用 root。請在命令視窗執行：backup_db.bat --root")
    except ValueError as exc:
        _remove_partial(target_sql)
        print(f"\n[失敗] {exc}，無法安全寫入暫存登入檔。")
        print("==============================================================")
        return 1
    except Exception as exc:
        _remove_partial(target_sql)
        print(f"\n[失敗] 無法執行 mysqldump：{exc}")
        print("==============================================================")
        return 1

    if rc == 0:
        size_bytes = target_sql.stat().st_size if target_sql.exists() else 0
        if not dump_looks_complete(target_sql):
            print("\n[警告] 備份檔結尾沒有「Dump completed」，檔案可能不完整（磁碟空間不足？）")
        print("\n[成功] 資料庫備份完成！")
        print(f"備份檔案：{target_sql}（{size_bytes:,} bytes）")
        print("提醒：.env 中的 FERNET_MASTER_KEY 與 AI_platform\\storage\\uploads\\ 請獨立備份至安全處。")
        print("==============================================================")
        return 0

    _remove_partial(target_sql)
    print(f"\n[失敗] 備份過程發生錯誤（exit={rc}）：{err_text or '請檢查憑證與 MySQL 服務。'}")
    if is_privilege_error(err_text):
        print("   這是權限不足。請確認輸入的是 MySQL root 密碼，或在命令視窗執行：backup_db.bat --root")
    print("==============================================================")
    return rc or 1


def _run_with_password(dump_bin: Path, password: str, host: str, port: str,
                       database_name: str, target_sql: Path) -> tuple[int, str]:
    with TempClientCnf("root", password, host, port) as tmp_cnf:
        return _run_dump(dump_bin, tmp_cnf, database_name, target_sql)


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="AI 平台本機 MySQL 備份腳本")
    parser.add_argument("--backup-dir", type=Path, default=None, help="備份輸出目錄")
    parser.add_argument("--cnf-file", type=Path, default=None, help="MySQL 憑證檔路徑")
    parser.add_argument("--mysqldump-path", type=str, default=None, help="手動指定 mysqldump 執行檔路徑")
    parser.add_argument("--database", type=str, default="ai_platform", help="資料庫名稱（預設 ai_platform）")
    parser.add_argument("--dry-run", action="store_true", help="僅檢查憑證與 mysqldump 路徑，不實際匯出")
    parser.add_argument("--root", action="store_true", help="直接用 MySQL root 備份（會詢問密碼，不儲存）")
    parser.add_argument("--no-root-fallback", action="store_true",
                        help="權限不足時不要詢問 root 密碼，直接回報失敗")
    args = parser.parse_args(argv)

    return run_backup(
        backup_dir=args.backup_dir,
        cnf_file=args.cnf_file,
        mysqldump_path=args.mysqldump_path,
        database_name=args.database,
        dry_run=args.dry_run,
        use_root=args.root,
        allow_root_fallback=not args.no_root_fallback,
    )


if __name__ == "__main__":
    sys.exit(main())
