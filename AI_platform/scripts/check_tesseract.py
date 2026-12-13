"""
P3-09（D-042）：檢查 Tesseract OCR 是否就緒（只用標準函式庫，不辨識任何檔案、不連網）。
由 scripts\\launcher.py 呼叫（#20）；未安裝只提示，不讓啟動失敗（#26）。
偵測順序與後端 app/services/ocr.py 相同：.env 的 TESSERACT_CMD → PATH → Windows 預設安裝位置。
"""
import shutil
import subprocess
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent  # AI_platform
GUIDE = "docs\\guides\\ocr-setup-windows.md"
WINDOWS_DEFAULT_PATHS = (
    r"C:\Program Files\Tesseract-OCR\tesseract.exe",
    r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
)


def read_env_value(name: str) -> str:
    env_file = BASE_DIR / ".env"
    try:
        for raw in env_file.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if line.startswith(name) and "=" in line and line.split("=", 1)[0].strip() == name:
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    except Exception:
        pass
    return ""


def resolve_cmd():
    configured = read_env_value("TESSERACT_CMD")
    if configured:
        if Path(configured).is_file():
            return configured
        return shutil.which(configured)
    found = shutil.which("tesseract")
    if found:
        return found
    for candidate in WINDOWS_DEFAULT_PATHS:
        if Path(candidate).is_file():
            return candidate
    return None


def run(cmd, args):
    flags = int(getattr(subprocess, "CREATE_NO_WINDOW", 0))
    proc = subprocess.run([cmd, *args], capture_output=True, timeout=10, creationflags=flags)
    return ((proc.stdout or b"") + (proc.stderr or b"")).decode("utf-8", errors="replace")


def main() -> int:
    langs_required = [x.strip() for x in (read_env_value("OCR_LANGS") or "chi_tra+eng").split("+") if x.strip()]
    cmd = resolve_cmd()
    if not cmd:
        print("   [WARN] 找不到 Tesseract OCR，掃描檔 OCR 只能改用視覺模型（其他功能不受影響）。")
        print(f"          安裝方式：setup.bat 選 11（自動安裝，含繁中語言檔），或依 {GUIDE} 手動安裝")
        return 0
    print(f"   Tesseract 路徑：{cmd}")
    try:
        version_lines = run(cmd, ["--version"]).strip().splitlines()
        print(f"   版本：{version_lines[0].strip() if version_lines else '未知'}")
        langs = [ln.strip() for ln in run(cmd, ["--list-langs"]).splitlines()
                 if ln.strip() and not ln.lower().startswith("list of")]
    except Exception as exc:
        print(f"   [WARN] 找到 Tesseract，但無法執行（{type(exc).__name__}）；請用 setup.bat 選 11 重新安裝（或依 {GUIDE}）。")
        return 0
    missing = [lang for lang in langs_required if lang not in langs]
    print(f"   需要的語言檔：{'+'.join(langs_required)}")
    if missing:
        print(f"   [WARN] 缺少語言檔：{', '.join(missing)}；請用 setup.bat 選 11 補裝（或依 {GUIDE}）。")
    else:
        print("   [OK] Tesseract OCR 已就緒")
    return 0


if __name__ == "__main__":
    sys.exit(main())
