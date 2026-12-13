r"""
打包程式碼（D-066，由根目錄 pack.bat 呼叫）

只打包「有進 Git 版控」的檔案（用工作區目前的內容）加上 .git 版本紀錄，
給換電腦或分享程式碼用。以下一律不打包：
  - .env、*.cnf 等金鑰與密碼檔（.env.example 範本除外）
  - 資料庫備份（*.sql 等）、上傳檔（storage）、模型（models）、logs
  - .venv、node_modules（新電腦由 setup.bat 重新安裝）
  - Office 開檔時的暫存檔（~$ 開頭，D-071）
  - 沒進版控的檔案（例如自己放的截圖、報告），只列出來給你看

zip 放在專案資料夾的上一層（避免被版控），檔名含日期時間，不會覆蓋舊檔。
只用標準函式庫；需要 Git。

用法：
  pack.bat                 打包到專案上一層資料夾
  pack.bat --out-dir E:\   打包到指定資料夾（不能在專案資料夾內）
  pack.bat --dry-run       只列出會打包幾個檔案，不寫出 zip
"""
from __future__ import annotations

import argparse
import datetime
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path, PurePosixPath
from typing import Iterable, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[2]

# 不論有沒有進版控都不打包的檔案（防止誤把金鑰或資料帶出去）
SENSITIVE_NAMES = {".env"}
ALLOWED_ENV_TEMPLATES = {".env.example"}
SENSITIVE_SUFFIXES = {
    ".cnf", ".sql", ".sqlite3", ".db", ".pem", ".key", ".p12", ".pfx",
    ".zip", ".7z", ".rar", ".log",
}
# 任何層級出現都擋下
SENSITIVE_DIRS_ANYWHERE = {"node_modules", ".venv", "venv", "__pycache__"}
# 只擋專案根目錄或 AI_platform 底下這一層（backend/app/models 是程式碼，不能擋）
DATA_DIRS = {"storage", "logs", "models"}
APP_DIR = "ai_platform"
# D-071：Office 開檔時產生的暫存檔（例如 ~$報告.docx）。不是內容，Word 開著時還可能讀不到而讓打包失敗
OFFICE_TEMP_PREFIX = "~$"


def is_sensitive(rel_path: str) -> bool:
    """rel_path 為相對專案根目錄、以 / 分隔的路徑。"""
    p = PurePosixPath(rel_path)
    name = p.name.lower()
    if name in ALLOWED_ENV_TEMPLATES:
        return False
    if name in SENSITIVE_NAMES or name.startswith(".env."):
        return True
    if name.startswith(OFFICE_TEMP_PREFIX):
        return True
    if p.suffix.lower() in SENSITIVE_SUFFIXES:
        return True
    dirs = [part.lower() for part in p.parts[:-1]]
    if any(d in SENSITIVE_DIRS_ANYWHERE for d in dirs):
        return True
    if dirs and dirs[0] in DATA_DIRS:
        return True
    return len(dirs) >= 2 and dirs[0] == APP_DIR and dirs[1] in DATA_DIRS


def find_git() -> Optional[str]:
    return shutil.which("git")


def git_list(git: str, root: Path, *args: str) -> List[str]:
    cmd = [git, "-C", str(root), *args]
    out = subprocess.run(cmd, capture_output=True, check=True).stdout
    return [f for f in out.decode("utf-8", errors="replace").split("\0") if f]


def git_lines(git: str, root: Path, *args: str) -> List[str]:
    cmd = [git, "-C", str(root), *args]
    out = subprocess.run(cmd, capture_output=True, check=True).stdout
    return [l for l in out.decode("utf-8", errors="replace").splitlines() if l.strip()]


def split_files(tracked: Iterable[str]) -> Tuple[List[str], List[str]]:
    keep, blocked = [], []
    for f in sorted(set(tracked)):
        (blocked if is_sensitive(f) else keep).append(f)
    return keep, blocked


def is_inside(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def build_zip(root: Path, files: List[str], out: Path) -> int:
    top = PurePosixPath(root.name)
    count = 0
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6, allowZip64=True) as z:
        for f in files:
            src = root / f
            if src.is_file():  # 已刪除但還沒提交的檔案略過
                z.write(src, str(top / f))
                count += 1
        git_dir = root / ".git"
        for dirpath, _dirs, names in os.walk(git_dir):
            for name in names:
                if name.endswith(".lock"):
                    continue
                src = Path(dirpath) / name
                z.write(src, str(top / src.relative_to(root).as_posix()))
                count += 1
    return count


def remove_partial_zip(out: Path) -> None:
    """刪掉沒完成或檢查沒通過的 zip（D-071）。"""
    try:
        if out.exists():
            out.unlink()
            print(f"       已刪除不完整的壓縮檔：{out}")
    except OSError as exc:
        print(f"       [注意] 無法刪除不完整的壓縮檔 {out}（{exc}），請手動刪除，不要拿來用。")


def human_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{n} B"
        n /= 1024
    return f"{n:.1f} GB"


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="打包程式碼（不含金鑰、資料庫、上傳檔、模型）")
    parser.add_argument("--out-dir", type=Path, default=None, help="zip 輸出資料夾（預設為專案上一層）")
    parser.add_argument("--dry-run", action="store_true", help="只列出會打包的檔案數，不寫出 zip")
    args = parser.parse_args(argv)

    print("==============================================================")
    print(" AI 平台 打包程式碼（不含 .env、資料庫、上傳檔、模型）")
    print("==============================================================")
    print(">> 呼叫檔案：AI_platform\\scripts\\pack_code.py")

    git = find_git()
    if git is None:
        # D-071：setup.bat 沒有安裝 Git 的選項，改成直接給安裝方式
        print("[失敗] 找不到 Git。請先安裝 Git for Windows，再執行一次：")
        print("       winget install --id Git.Git -e --source winget")
        print("       或到 https://git-scm.com/download/win 下載安裝（裝完要關掉這個視窗重開）。")
        return 1
    if not (ROOT / ".git").is_dir():
        print(f"[失敗] {ROOT} 不是 Git 專案資料夾（找不到 .git）。")
        return 1

    out_dir = (args.out_dir or ROOT.parent).resolve()
    if is_inside(out_dir, ROOT):
        print(f"[失敗] 輸出資料夾 {out_dir} 在專案資料夾裡面，zip 可能被誤加入版控。請換到專案外。")
        return 1

    print(f">> 執行指令：{git} -C \"{ROOT}\" ls-files -z")
    try:
        tracked = git_list(git, ROOT, "ls-files", "-z")
        untracked = git_list(git, ROOT, "ls-files", "-z", "--others", "--exclude-standard")
        dirty = git_lines(git, ROOT, "status", "--porcelain", "--untracked-files=no")
    except (subprocess.CalledProcessError, OSError) as exc:
        print(f"[失敗] 讀取 Git 檔案清單失敗：{exc}")
        return 1

    files, blocked = split_files(tracked)
    print(f"[資訊] 版控內檔案 {len(tracked)} 個，會打包 {len(files)} 個，另加 .git 版本紀錄")
    if blocked:
        print(f"[注意] 以下 {len(blocked)} 個檔案在版控裡，但看起來是金鑰、資料、備份或暫存檔，已排除：")
        for f in blocked:
            print(f"         {f}")
    if untracked:
        print(f"[資訊] 沒進版控、不會打包的檔案 {len(untracked)} 個（要帶走請先 git commit，或另外複製）：")
        for f in untracked[:20]:
            print(f"         {f}")
        if len(untracked) > 20:
            print(f"         ……另外 {len(untracked) - 20} 個")
    if dirty:
        print(f"[注意] 有 {len(dirty)} 個檔案改過但還沒提交，zip 會用工作區目前的內容。")

    if args.dry_run:
        print("[檢查] dry-run 模式，未寫出 zip。")
        return 0

    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    out = out_dir / f"{ROOT.name}_code_{stamp}.zip"
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        print(f">> 寫出：{out}")
        count = build_zip(ROOT, files, out)
        with zipfile.ZipFile(out) as z:
            bad = z.testzip()
            leaked = [n for n in z.namelist()
                      if not n.startswith(f"{ROOT.name}/.git/")
                      and is_sensitive(n.split("/", 1)[1] if "/" in n else n)]
    except OSError as exc:
        print(f"[失敗] 寫出 zip 失敗（磁碟空間不足、沒有權限，或檔案正被其他程式開著？）：{exc}")
        # D-071：不留下寫到一半的 zip，免得之後誤拿去用
        remove_partial_zip(out)
        return 1
    if bad is not None or leaked:
        print(f"[失敗] zip 檢查沒通過（損壞：{bad}；不該出現的檔案：{leaked[:5]}），已刪除。")
        remove_partial_zip(out)
        return 1

    print()
    print(f"[成功] 打包完成：{out}")
    print(f"       {count} 個檔案，{human_size(out.stat().st_size)}，壓縮檔檢查通過")
    print("       新電腦：解壓縮後執行 setup.bat 選 1；API Key 到「金鑰管理」重新輸入。")
    print("==============================================================")
    return 0


if __name__ == "__main__":
    sys.exit(main())
