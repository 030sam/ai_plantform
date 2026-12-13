"""
Windows Launcher 主控流程 (scripts/launcher.py)
依據 windows-launcher-spec.md 規格實作：
- 單一視窗彙整所有輸出，標記 [BE] 與 [FE]
- 同步輸出至 logs/start-YYYYMMDD-HHMMSS.log
- 乾淨的程序樹終止，失敗不閃退
- 支援參數：--mock, --live, --check, --no-browser, --reset-deps, --download-embedding-model
- D-074：模擬模式（mock）改用示範資料庫 ai_platform_demo 與 storage\\demo，不碰正式資料
"""
import sys
import os
import subprocess
import time
import argparse
import datetime
import hashlib
import urllib.parse
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
os.chdir(BASE_DIR)

LOGS_DIR = BASE_DIR / "logs"
LOGS_DIR.mkdir(exist_ok=True)

STORAGE_DIR = Path(os.environ.get("STORAGE_DIR") or (BASE_DIR / "storage")).resolve()


def ensure_storage_dirs() -> Path:
    """確保附件儲存根目錄與子目錄存在 (P2-02)"""
    STORAGE_DIR.mkdir(parents=True, exist_ok=True)
    (STORAGE_DIR / "uploads").mkdir(parents=True, exist_ok=True)
    (STORAGE_DIR / "images").mkdir(parents=True, exist_ok=True)
    return STORAGE_DIR

VENV_DIR = BASE_DIR / ".venv"
VENV_PYTHON = VENV_DIR / "Scripts" / "python.exe"
VENV_PIP = VENV_DIR / "Scripts" / "pip.exe"
DEPS_HASH_FILE = VENV_DIR / ".deps.hash"
FE_LOCK_HASH_FILE = BASE_DIR / "frontend" / ".npm.hash"

def get_file_hash(path: Path) -> str:
    if not path.exists():
        return ""
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


REQ_FILE = BASE_DIR / "backend" / "requirements.txt"
# D-071：版本鎖定檔，與 requirements.txt 一起使用（pip install -r requirements.txt -c constraints.txt）
CONSTRAINTS_FILE = BASE_DIR / "backend" / "constraints.txt"


def deps_hash(req_file: Path = REQ_FILE, constraints_file: Path = CONSTRAINTS_FILE) -> str:
    """
    後端套件的雜湊（D-071）：requirements.txt 加上 constraints.txt，任一個改了都會重新安裝。
    沒有 constraints.txt 時只算 requirements.txt（與 D-071 之前相同）。
    setup_tasks.py 用同一個算法、同一個雜湊檔（.venv\\.deps.hash）。
    """
    req = get_file_hash(req_file)
    if not constraints_file.exists():
        return req
    return hashlib.sha256(f"{req}:{get_file_hash(constraints_file)}".encode("ascii")).hexdigest()


def pip_install_cmd(pip: str, req_file: Path = REQ_FILE, constraints_file: Path = CONSTRAINTS_FILE) -> list:
    """D-071：有 constraints.txt 就加 -c，照鎖定的版本安裝（不會抓範圍內更新、還沒測過的版本）。"""
    cmd = [pip, "install", "-r", str(req_file)]
    if constraints_file.exists():
        cmd += ["-c", str(constraints_file)]
    return cmd


class Logger:
    def __init__(self, log_file: Path):
        self.terminal = sys.stdout
        self.log = open(log_file, "a", encoding="utf-8")

    def write(self, message):
        self.terminal.write(message)
        self.terminal.flush()
        self.log.write(message)
        self.log.flush()

    def flush(self):
        self.terminal.flush()
        self.log.flush()

def kill_proc_tree(pid: int):
    """在 Windows 上以 taskkill 終止整個程序樹，避免殘留 uvicorn / node 子程序"""
    try:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True)
    except Exception:
        pass

def get_process_command_line(pid: str) -> str:
    """以 PowerShell 取得指定 PID 的完整命令列（取得失敗回傳空字串）"""
    try:
        res = subprocess.run(
            [
                "powershell", "-NoProfile", "-Command",
                f"(Get-CimInstance Win32_Process -Filter \"ProcessId={int(pid)}\").CommandLine",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
        return (res.stdout or "").strip()
    except Exception:
        return ""


def is_own_project_process(cmdline: str) -> bool:
    """判斷命令列是否屬於本專案的後端 / 前端程序（P-19）"""
    if not cmdline:
        return False
    lowered = cmdline.lower()
    return str(BASE_DIR).lower() in lowered or "app.main:app" in lowered


def release_port(port: int) -> bool:
    """
    檢查指定連接埠是否被佔用（P-19）：
    - 佔用者為本專案殘留的後端 / 前端程序：自動終止以釋放通訊埠
    - 佔用者為其他程式：不強制關閉，印出 PID 與命令列後回傳 False，由使用者自行處理
    回傳 True 表示連接埠可用。
    """
    try:
        res = subprocess.run(
            f'netstat -ano | findstr ":{port} "',
            shell=True,
            capture_output=True,
            text=True
        )
    except Exception:
        return True
    if not res.stdout:
        return True

    port_ok = True
    seen = set()
    for line in res.stdout.strip().splitlines():
        if "LISTENING" not in line:
            continue
        parts = line.split()
        if len(parts) < 2 or not parts[1].endswith(f":{port}"):
            continue
        pid = parts[-1]
        if not pid.isdigit() or int(pid) <= 0 or int(pid) == os.getpid() or pid in seen:
            continue
        seen.add(pid)
        cmdline = get_process_command_line(pid)
        if is_own_project_process(cmdline):
            print(f">> 偵測到連接埠 {port} 被本專案殘留程序 (PID: {pid}) 佔用，正在自動釋放...")
            print(f"   指令：taskkill /F /T /PID {pid}")
            subprocess.run(["taskkill", "/F", "/T", "/PID", pid], capture_output=True)
            time.sleep(0.5)
        else:
            port_ok = False
            shown = cmdline if cmdline else "（無法取得命令列）"
            print(f">> [錯誤] 連接埠 {port} 被其他程式佔用 (PID: {pid})，為避免誤關，啟動器不會強制關閉它。")
            print(f"   命令列：{shown}")
            print(f"   請先自行關閉該程式，或在確認後手動執行：taskkill /PID {pid}")
    return port_ok


BACKEND_HEALTH_URL = "http://127.0.0.1:8000/api/health"
FRONTEND_URL = "http://127.0.0.1:5173"
BROWSER_WAIT_TIMEOUT = 120  # 秒：等待前後端就緒的上限
BROWSER_POLL_INTERVAL = 1.0  # 秒：輪詢間隔


def is_url_responding(url: str, require_ok: bool = False, timeout: float = 2.0) -> bool:
    """
    對本機網址送出 GET（D-056）。
    - require_ok=True：必須回 2xx（後端 /api/health，依 windows-launcher-spec 步驟 8）
    - require_ok=False：只要伺服器有回應 HTTP（不論狀態碼）就視為已啟動（前端 vite）
    """
    import urllib.request
    import urllib.error
    # 不經過系統 Proxy，避免 127.0.0.1 被轉送
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(url, timeout=timeout):
            return True
    except urllib.error.HTTPError:
        return not require_ok
    except Exception:
        return False


def wait_until_ready(targets, timeout: float, procs=(), interval: float = BROWSER_POLL_INTERVAL) -> bool:
    """
    輪詢等待所有目標網址都能回應（D-056）。targets 為 (名稱, 網址, 是否必須 2xx) 的清單。
    - 全部就緒：回傳 True
    - 逾時，或任一子程序已結束：印出原因並回傳 False
    """
    deadline = time.monotonic() + timeout
    pending = list(targets)
    while pending:
        if any(p.poll() is not None for p in procs):
            print("\n>> 後端或前端程序已結束，不自動開啟瀏覽器。")
            return False
        pending = [t for t in pending if not is_url_responding(t[1], require_ok=t[2])]
        if not pending:
            return True
        if time.monotonic() >= deadline:
            names = "、".join(f"{name} ({url})" for name, url, _ in pending)
            print(f"\n>> [注意] 等待 {int(timeout)} 秒後仍未就緒：{names}")
            print(f"   不自動開啟瀏覽器，請確認上方 [BE] / [FE] 輸出，就緒後手動開啟 {FRONTEND_URL}")
            return False
        time.sleep(interval)
    return True


def read_env_llm_mode() -> str:
    """讀取 AI_platform/.env 中的 LLM_MODE（只讀這一個值，不輸出任何其他內容）"""
    env_file = BASE_DIR / ".env"
    try:
        for raw in env_file.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if line.startswith("LLM_MODE") and "=" in line:
                return line.split("=", 1)[1].strip().strip('"').strip("'").lower()
    except Exception:
        pass
    return "mock"


def read_env_value(name: str) -> str:
    """讀取 AI_platform/.env 中指定的一個值（不輸出內容）；沒有就回傳空字串"""
    env_file = BASE_DIR / ".env"
    try:
        for raw in env_file.read_text(encoding="utf-8-sig").splitlines():
            line = raw.strip()
            if line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            if key.strip() == name:
                return val.strip().strip('"').strip("'")
    except Exception:
        pass
    return ""


def resolve_mode(args) -> str:
    """本次啟動的模式：--live / --mock 優先，否則看環境變數或 .env 的 LLM_MODE（預設 mock）"""
    if args.live:
        return "live"
    if args.mock:
        return "mock"
    return (os.environ.get("LLM_MODE") or read_env_llm_mode() or "mock").strip().lower()


# D-074：模擬模式專用的示範資料庫與附件資料夾。
# 原本 mock 只換掉 AI 回覆來源，資料庫仍是正式庫 ai_platform：介面看得到真實對話與金鑰名稱，
# 在模擬模式聊天時，假的回覆與用量紀錄也會寫進正式庫。改成 mock 一律連 ai_platform_demo，
# 附件放 storage\demo（附件路徑依對話編號分資料夾，兩個資料庫的編號會重複，必須分開放）。
DEMO_DB_NAME = "ai_platform_demo"


def db_name_of(url: str) -> str:
    try:
        return urllib.parse.urlsplit(url).path.lstrip("/")
    except Exception:
        return ""


def demo_database_url(real_url: str, demo_url: str = "") -> str:
    """示範資料庫連線字串：.env 有 DEMO_DATABASE_URL 就用它，否則把正式庫連線字串的資料庫名稱換成 ai_platform_demo"""
    if demo_url:
        return demo_url
    if not real_url:
        return ""
    parts = urllib.parse.urlsplit(real_url)
    return urllib.parse.urlunsplit(parts._replace(path="/" + DEMO_DB_NAME))


def demo_storage_dir() -> Path:
    """示範附件資料夾：正式附件資料夾（STORAGE_DIR，預設 AI_platform\\storage）底下的 demo"""
    base = os.environ.get("STORAGE_DIR") or read_env_value("STORAGE_DIR")
    base_path = Path(base) if base else BASE_DIR / "storage"
    if not base_path.is_absolute():
        base_path = BASE_DIR / "backend" / base_path  # 後端在 backend 資料夾執行，相對路徑以它為準
    return (base_path / "demo").resolve()


def use_demo_database() -> bool:
    """
    模擬模式：把 DATABASE_URL、STORAGE_DIR 換成示範用的（寫進環境變數，之後的遷移與後端都會沿用；
    pydantic 設定的環境變數優先於 .env）。.env 本身不修改。
    """
    global STORAGE_DIR
    real_url = os.environ.get("DATABASE_URL") or read_env_value("DATABASE_URL")
    demo_url = demo_database_url(real_url, os.environ.get("DEMO_DATABASE_URL") or read_env_value("DEMO_DATABASE_URL"))
    demo_db = db_name_of(demo_url)
    if not demo_db or demo_db == db_name_of(real_url):
        print("   [FAIL] 找不到可用的示範資料庫設定（DEMO_DATABASE_URL 不能空白，也不能和正式庫 DATABASE_URL 是同一個資料庫）。")
        print("   -> 為了不讓模擬資料寫進正式庫，啟動已停止。請執行 setup.bat 選 5 重新設定資料庫。")
        return False
    os.environ["DATABASE_URL"] = demo_url
    STORAGE_DIR = demo_storage_dir()
    os.environ["STORAGE_DIR"] = str(STORAGE_DIR)
    ensure_storage_dirs()
    print(f"   [OK] 模擬模式使用示範資料庫：{demo_db}（正式庫 {db_name_of(real_url) or '?'} 不會被讀寫）")
    print(f"   [OK] 模擬模式附件資料夾：{STORAGE_DIR}")
    return True


def main():
    parser = argparse.ArgumentParser(description="AI 綜合平台 一鍵啟動器")
    parser.add_argument("--mock", action="store_true", help="強制以 LLM_MODE=mock 啟動 (本機模擬測試)")
    parser.add_argument("--live", action="store_true", help="強制以 LLM_MODE=live 啟動 (真實數據模式，使用真實 API 金鑰)")
    parser.add_argument("--check", action="store_true", help="僅執行環境、設定與資料庫檢查，不安裝或啟動服務")
    parser.add_argument("--no-browser", action="store_true", help="服務啟動後不自動開啟瀏覽器")
    parser.add_argument("--reset-deps", action="store_true", help="忽略快取雜湊，強制重新安裝依賴")
    parser.add_argument(
        "--download-embedding-model",
        action="store_true",
        help="下載本地 Embedding 模型（長文件問答用，只需執行一次；之後離線使用）",
    )
    args = parser.parse_args()

    timestamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    log_file = LOGS_DIR / f"start-{timestamp}.log"
    sys.stdout = Logger(log_file)

    # D-041：只下載 Embedding 模型，不啟動服務（#20：在同一視窗顯示呼叫的檔案與指令）
    if args.download_embedding_model:
        print("=" * 62)
        print("  下載本地 Embedding 模型（長文件問答）")
        print("=" * 62)
        dl_python = str(VENV_PYTHON) if VENV_PYTHON.exists() else sys.executable
        print(f">> 指令：{dl_python} scripts\\download_embedding_model.py")
        return subprocess.call([dl_python, "scripts\\download_embedding_model.py"])

    if args.live:
        mode_label = "真實數據模式 (Live Mode)"
    elif args.mock:
        mode_label = "本機模擬模式 (Mock Mode)"
    else:
        mode_label = "標準啟動"

    print("=" * 62)
    print(f"  AI 平台 一鍵啟動 - {mode_label}")
    print("=" * 62)
    print("本次將依序執行：")
    print("  [1] 環境檢查 (scripts\\check_env.py)")
    print("  [2] 設定檔初始化 (scripts\\init_env.py)")
    print("  [3] 資料庫連線檢查 (scripts\\check_db.py)")
    if not args.check:
        print("  [4] Python 虛擬環境檢查 (.venv)，並關閉本專案殘留的前後端（釋放 8000／5173）")
        print("  [5] 後端依賴安裝 (pip install -r requirements.txt -c constraints.txt)")
        print("  [6] 資料庫結構遷移 (alembic upgrade head)")
        print("  [7] 前端依賴安裝 (npm.cmd ci)")
        print("  [8] 啟動後端 API (http://127.0.0.1:8000)")
        print("  [9] 啟動前端介面 (http://127.0.0.1:5173)")
    print("-" * 62)

    # 步驟 1: 環境檢查
    print("\n[步驟 1] 環境檢查")
    ret = subprocess.call([sys.executable, "scripts\\check_env.py"])
    if ret != 0:
        return ret

    storage_path = ensure_storage_dirs()
    print(f"   [OK] 附件儲存路徑就緒: {storage_path}")
    print(f"        - uploads: {storage_path / 'uploads'}")
    print(f"        - images:  {storage_path / 'images'}")

    # 步驟 2: .env 初始化
    print("\n[步驟 2] 設定檔初始化")
    ret = subprocess.call([sys.executable, "scripts\\init_env.py"])
    if ret != 0:
        return ret

    # 步驟 2.1：選擇資料庫（D-074：模擬模式用示範資料庫，真實模式用正式庫）
    run_mode = resolve_mode(args)
    print("\n[步驟 2.1] 選擇資料庫")
    if run_mode == "mock":
        if not use_demo_database():
            return 1
    else:
        print("   [OK] 真實模式使用正式資料庫（.env 的 DATABASE_URL）。")

    # 步驟 3: 資料庫連線檢查
    print("\n[步驟 3] 資料庫連線檢查")
    ret_db = subprocess.call([sys.executable, "scripts\\check_db.py"])
    if ret_db != 0:
        # D-073：原本這個結果沒有被使用，資料庫沒準備好也照常啟動，介面打開後對話清單是空的、送出也失敗，
        # 使用者看不出原因。仍然繼續啟動（MySQL 之後才開也能用），但把原因與修法說清楚；介面頂端也會顯示提示列。
        print("\n" + "!" * 62)
        print("  [WARN] 資料庫還沒準備好：介面可以打開，但對話、金鑰等功能都無法使用。")
        print("         修正方式：執行 setup.bat 選 C 檢查；MySQL 沒裝或壞了選 5；")
        print("         MySQL 已安裝但沒啟動：按 Win+R 輸入 services.msc，啟動 MySQL 開頭的服務。")
        print("         修好後在介面頂端的提示列按「重新檢查」即可，不用重新啟動。")
        print("!" * 62)

    # 步驟 3.1：本地 Embedding 模型檢查（D-041，未就緒只提示，不中止啟動）
    print("\n[步驟 3.1] 本地 Embedding 模型檢查 (scripts\\check_embedding.py)")
    subprocess.call([sys.executable, "scripts\\check_embedding.py"])

    # 步驟 3.2：Tesseract OCR 檢查（D-042，未安裝只提示，不中止啟動）
    print("\n[步驟 3.2] Tesseract OCR 檢查 (scripts\\check_tesseract.py)")
    subprocess.call([sys.executable, "scripts\\check_tesseract.py"])
    # 若在 check 模式下，即便資料庫未就緒也輸出引導並完成檢查
    if args.check:
        print("\n" + "=" * 62)
        print("  [檢查完成] 環境與腳本結構驗證完成。")
        print("=" * 62)
        return 0

    # 步驟 4: 虛擬環境
    print("\n[步驟 4] 檢查 Python 虛擬環境")
    target_python = str(VENV_PYTHON)
    if not VENV_DIR.exists() or not VENV_PYTHON.exists():
        print(f">> 指令：python -m venv --system-site-packages .venv")
        ret = subprocess.call([sys.executable, "-m", "venv", "--system-site-packages", ".venv"])
        if ret != 0:
            print("[WARN] 建立 .venv 失敗，降級使用目前 Python 執行。")
            target_python = sys.executable
        else:
            print("   [OK] .venv 虛擬環境建立成功。")
    else:
        print("   [OK] .venv 已存在。")

    # D-071：安裝套件前先釋放通訊埠（原本在安裝之後才做）。
    # 本專案殘留的後端／前端還開著時，會佔住 .venv 與 node_modules 裡的檔案，npm ci 刪 node_modules 會 EPERM 失敗。
    # 其他程式佔用時停止啟動（P-19）
    print("\n[步驟 4.1] 檢查通訊埠 8000／5173（關閉本專案殘留的前後端，避免安裝時檔案被佔用）")
    ports_ok = release_port(8000)
    ports_ok = release_port(5173) and ports_ok
    if not ports_ok:
        print("\n>> 啟動中止：通訊埠 8000 / 5173 被其他程式佔用，請處理後再重新執行 start.bat。")
        return 1
    print("   [OK] 通訊埠 8000／5173 可以使用。")

    # 步驟 5: 後端依賴
    print("\n[步驟 5] 檢查後端依賴")
    current_req_hash = deps_hash()
    old_req_hash = DEPS_HASH_FILE.read_text().strip() if DEPS_HASH_FILE.exists() else ""

    if not VENV_PIP.exists():
        # D-071：沒有 .venv 時不能顯示 [OK]（原本會說「無變更，跳過安裝」，之後在遷移步驟才因缺套件失敗）
        print("   [WARN] 找不到 .venv\\Scripts\\pip.exe，無法安裝後端套件。")
        print("          請執行根目錄 setup.bat 選單 7（安裝後端套件），完成後再啟動。")
    elif args.reset_deps or current_req_hash != old_req_hash:
        cmd = pip_install_cmd(str(VENV_PIP))
        print(">> 指令：.venv\\Scripts\\pip install -r backend\\requirements.txt"
              + (" -c backend\\constraints.txt" if CONSTRAINTS_FILE.exists() else ""))
        ret = subprocess.call(cmd)
        if ret != 0:
            print("[FAIL] 後端依賴安裝失敗。")
            print("   若訊息有 Permission denied／WinError 32（檔案被佔用）：關閉 PyCharm／VS Code 等編輯器後再試，")
            print("   或執行 setup.bat 選單 R（修復）。")
            return ret
        DEPS_HASH_FILE.write_text(current_req_hash)
        print("   [OK] 後端依賴安裝完成。")
    else:
        print("   [OK] 後端依賴無變更，跳過安裝。")

    # 步驟 6: Alembic 資料庫遷移 (P1-30)
    print("\n[步驟 6] 執行資料庫遷移 (alembic upgrade head)")
    ret_mig = subprocess.call([target_python, "scripts\\migrate_db.py"])
    if ret_mig != 0:
        print("[FAIL] 資料庫遷移未完成，啟動已停止。")
        if run_mode == "mock":
            print(f"   -> 模擬模式用的是示範資料庫 {DEMO_DB_NAME}。若上方訊息是 Unknown database（1049）或")
            print("      Access denied（1044／1045），代表還沒建立：請執行 setup.bat 選 5（需要 MySQL root 密碼一次）。")
        return ret_mig

    # 步驟 7: 前端依賴
    print("\n[步驟 7] 檢查前端依賴")
    pkg_file = BASE_DIR / "frontend" / "package.json"
    current_pkg_hash = get_file_hash(pkg_file)
    old_pkg_hash = FE_LOCK_HASH_FILE.read_text().strip() if FE_LOCK_HASH_FILE.exists() else ""

    if args.reset_deps or current_pkg_hash != old_pkg_hash or not (BASE_DIR / "frontend" / "node_modules").exists():
        # D-068：有 package-lock.json 時用 npm ci（完全照鎖定版本安裝、不改寫鎖定檔），
        # 避免 npm install 自動換成範圍內較新的套件版本（供應鏈風險）；失敗才退回 npm install（與 setup.bat 相同）
        ret = 1
        if (BASE_DIR / "frontend" / "package-lock.json").exists():
            print(">> 指令：npm.cmd ci (於 frontend 目錄)")
            ret = subprocess.call(["npm.cmd", "ci"], cwd=str(BASE_DIR / "frontend"))
            if ret != 0:
                print("   [WARN] npm ci 失敗，改用 npm install 再試一次。")
        if ret != 0:
            print(">> 指令：npm.cmd install (於 frontend 目錄)")
            ret = subprocess.call(["npm.cmd", "install"], cwd=str(BASE_DIR / "frontend"))
        if ret != 0:
            print("[FAIL] 前端依賴安裝失敗。")
            print("   若訊息有 EPERM／EBUSY（檔案被佔用）：關閉 VS Code／PyCharm、其他開著的 start.bat 視窗，")
            print("   或暫停防毒即時掃描後再試；仍失敗請執行 setup.bat 選單 R（修復）。")
            return ret
        FE_LOCK_HASH_FILE.write_text(current_pkg_hash)
        print("   [OK] 前端依賴安裝完成。")
    else:
        print("   [OK] 前端依賴無變更，跳過安裝。")

    # 啟動後端與前端
    print("\n" + "=" * 62)
    print("  正在啟動服務 (按 Ctrl+C 可停止全部程序)")
    print(f"  日誌檔案: {log_file}")
    print("=" * 62)

    # 通訊埠已在步驟 4.1 釋放（D-071）；安裝期間若又被其他程式佔用，再檢查一次
    ports_ok = release_port(8000)
    ports_ok = release_port(5173) and ports_ok
    if not ports_ok:
        print("\n>> 啟動中止：通訊埠 8000 / 5173 被其他程式佔用，請處理後再重新執行 start.bat。")
        return 1

    env_overrides = os.environ.copy()
    if args.live:
        env_overrides["LLM_MODE"] = "live"
        print(">> 模式通知：已啟用 LLM_MODE=live (正式真實數據呼叫模式)")
    elif args.mock:
        env_overrides["LLM_MODE"] = "mock"
        print(">> 模式通知：已啟用 LLM_MODE=mock (本機模擬測試模式)")

    # D-034：LiteLLM 離線模式（不連外更新價格表、tokenizer 等內附資料）
    env_overrides.setdefault("LITELLM_OFFLINE_MODE", "true")
    if env_overrides.get("LITELLM_OFFLINE_MODE", "").strip().lower() == "true":
        print(">> 離線模式：LITELLM_OFFLINE_MODE=true，不連外更新價格表，使用 LiteLLM 內附資料（模型 API 呼叫不受影響）")
    else:
        print(">> [注意] LITELLM_OFFLINE_MODE 已被設為非 true，LiteLLM 可能連外更新價格表")

    # P-20：真實模式（live）不啟用 --reload，避免程式檔案變動時重啟後端、中斷進行中的串流
    effective_mode = run_mode

    be_cmd = [
        target_python, "-m", "uvicorn", "app.main:app",
        "--host", "127.0.0.1", "--port", "8000",
    ]
    if effective_mode == "mock":
        be_cmd.append("--reload")
    else:
        print(">> 真實模式：後端不啟用 --reload（修改程式後請重新執行啟動腳本）")
    fe_cmd = ["npm.cmd", "run", "dev", "--", "--host", "127.0.0.1"]

    print(f"\n>> 啟動後端：{' '.join(be_cmd)}")
    be_proc = subprocess.Popen(
        be_cmd,
        cwd=str(BASE_DIR / "backend"),
        env=env_overrides,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
        encoding="utf-8",
        errors="replace"
    )

    print(f">> 啟動前端：{' '.join(fe_cmd)}")
    fe_proc = subprocess.Popen(
        fe_cmd,
        cwd=str(BASE_DIR / "frontend"),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
        encoding="utf-8",
        errors="replace"
    )

    import threading

    def stream_output(proc, prefix):
        try:
            for line in iter(proc.stdout.readline, ''):
                if line:
                    sys.stdout.write(f"[{prefix}] {line}")
                    sys.stdout.flush()
        except Exception:
            pass

    t1 = threading.Thread(target=stream_output, args=(be_proc, "BE"), daemon=True)
    t2 = threading.Thread(target=stream_output, args=(fe_proc, "FE"), daemon=True)
    t1.start()
    t2.start()

    # 自動開啟瀏覽器：等後端與前端都能回應後才開啟（輪詢，逾時不開）
    if not args.no_browser:
        def open_browser():
            targets = [("後端", BACKEND_HEALTH_URL, True), ("前端", FRONTEND_URL, False)]
            print(
                f"\n>> 等待系統就緒後再開啟瀏覽器（最多 {BROWSER_WAIT_TIMEOUT} 秒）："
                f"{BACKEND_HEALTH_URL}、{FRONTEND_URL}"
            )
            ready = wait_until_ready(
                targets,
                timeout=BROWSER_WAIT_TIMEOUT,
                procs=[be_proc, fe_proc],
            )
            if not ready:
                return
            import webbrowser
            print(f"\n>> 系統已就緒，正在開啟預設瀏覽器: {FRONTEND_URL}")
            webbrowser.open(FRONTEND_URL)
        threading.Thread(target=open_browser, daemon=True).start()

    try:
        while be_proc.poll() is None and fe_proc.poll() is None:
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("\n\n>> 正在安全終止所有程序...")
    finally:
        kill_proc_tree(be_proc.pid)
        kill_proc_tree(fe_proc.pid)
        print(">> 已完全終止程序：[BE]、[FE]。")

    return 0

if __name__ == "__main__":
    sys.exit(main())
