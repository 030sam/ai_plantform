"""
D-058：一鍵安裝（根目錄 setup.bat）的實際工作。

setup.bat 只負責：選單、系統管理員權限、用 winget 安裝軟體、重新讀取 PATH。
其他檢查與設定都在這裡，用子指令呼叫（每個指令執行前都會印出來，#20）：

  need-node / need-vcredist / need-tesseract   需要安裝回傳 1，已就緒回傳 0
  mysql-status   0 已在執行；10 未安裝；11 已安裝但沒有服務；12 服務已停止；13 3306 被其他程式佔用；14 服務在跑但 3306 沒回應
  python-path    檢查 start.bat 用的 python 指令是否可用（只提示）
  longpaths      開啟 Windows 長路徑支援（需系統管理員）
  env            建立 .env 與 Fernet Master Key（沿用 scripts\\init_env.py）
  backend        建立 .venv、安裝後端套件（與 launcher.py 用同一個雜湊檔，start.bat 不會重裝）
  frontend       安裝前端套件（npm.cmd ci / install）
  mysql          啟動或初始化 MySQL 服務、建立資料庫與帳號、寫入 .env（需用 .venv 的 Python 執行）
  migrate        資料庫遷移（沿用 scripts\\migrate_db.py）
  tesseract      補齊 Tesseract 語言檔（預設 chi_tra+eng）
  check          環境健檢（只檢查，不安裝）
  repair         刪除 .venv 與 node_modules（之後由 setup.bat 重裝）
  export         換電腦：匯出資料庫（root）、.env、storage（選用 Embedding 模型）到一個資料夾
  import-prepare 換電腦：選擇匯出資料夾、套用舊 .env（保留這台已設定好的資料庫密碼）
  import-data    換電腦：清空並匯入資料庫、比對筆數、複製 storage 與模型

只用標準函式庫；mysql 子指令另外需要 PyMySQL（aiomysql 的相依套件，裝完後端套件就有）。
密碼一律不印在畫面、不寫進 log。
"""
from __future__ import annotations

import argparse
import datetime
import getpass
import hashlib
import json
import os
import re
import secrets
import shutil
import socket
import string
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Optional

BASE_DIR = Path(__file__).resolve().parent.parent  # AI_platform
ROOT_DIR = BASE_DIR.parent
SCRIPTS_DIR = BASE_DIR / "scripts"
ENV_PATH = BASE_DIR / ".env"
ENV_EXAMPLE_PATH = BASE_DIR / ".env.example"
VENV_DIR = BASE_DIR / ".venv"
VENV_PY = VENV_DIR / "Scripts" / "python.exe"
DEPS_HASH_FILE = VENV_DIR / ".deps.hash"  # 與 launcher.py 相同
REQ_FILE = BASE_DIR / "backend" / "requirements.txt"
CONSTRAINTS_FILE = BASE_DIR / "backend" / "constraints.txt"  # D-071：版本鎖定檔（與 launcher.py 相同）
FRONTEND_DIR = BASE_DIR / "frontend"
PKG_FILE = FRONTEND_DIR / "package.json"
LOCK_FILE = FRONTEND_DIR / "package-lock.json"
FE_HASH_FILE = FRONTEND_DIR / ".npm.hash"  # 與 launcher.py 相同（package.json 的雜湊）
LOGS_DIR = BASE_DIR / "logs"

PY_MIN = (3, 10)
PY_MAX_EXCLUSIVE = (3, 14)
NODE_MIN = 18
NPM_MIN = 9
MIN_FREE_GB = 6

DB_NAME = "ai_platform"
TEST_DB_NAME = "ai_platform_test"
# D-074：模擬模式（start.bat）專用的示範資料庫，和正式庫分開，模擬的假回覆與用量不會寫進正式庫
DEMO_DB_NAME = "ai_platform_demo"
ALL_DB_NAMES = (DB_NAME, TEST_DB_NAME, DEMO_DB_NAME)
ALL_DB_LABEL = f"{DB_NAME}、{TEST_DB_NAME}、{DEMO_DB_NAME}"
DB_USER = "ai_platform"
DB_HOST = "127.0.0.1"
DB_PORT = 3306
PLACEHOLDER_PASSWORD = "your_db_password"
BACKUP_CNF = Path.home() / ".ai_platform_backup.cnf"  # scripts\backup_db.py 讀這個檔

TESSDATA_URL = "https://github.com/tesseract-ocr/tessdata/raw/main/{lang}.traineddata"

PORTS = [
    (3306, "MySQL"),
    (8000, "後端 API"),
    (5173, "前端"),
    (1235, "LM Studio（選用）"),
    (7860, "sd-server 生圖（選用）"),
]

# winget 安裝 ID 與選單對照，只用來在健檢結果提示要選哪一項
MENU_HINT = {
    "python": "選單 2（安裝 Python）",
    "node": "選單 3（安裝 Node.js）",
    "vcredist": "選單 4（安裝 Visual C++）",
    "env": "選單 6（設定檔 .env）",
    "backend": "選單 7（後端套件）",
    "frontend": "選單 8（前端套件）",
    "mysql": "選單 5（安裝 MySQL）",
    "tesseract": "選單 11（Tesseract OCR）",
    "embedding": "選單 12（Embedding 模型）",
}

IS_WINDOWS = os.name == "nt"
NO_WINDOW = int(getattr(subprocess, "CREATE_NO_WINDOW", 0))


# --------------------------------------------------------------------------- 輸出與 log


class _Tee:
    """畫面與 logs\\setup-*.log 同步輸出（不記錄任何密碼）。"""

    def __init__(self, stream, log_file: Path):
        self.stream = stream
        self.log = open(log_file, "a", encoding="utf-8")

    def write(self, message):
        self.stream.write(message)
        self.stream.flush()
        self.log.write(message)
        self.log.flush()

    def flush(self):
        self.stream.flush()
        self.log.flush()


def start_log(command: str) -> None:
    try:
        LOGS_DIR.mkdir(parents=True, exist_ok=True)
        stamp = datetime.datetime.now().strftime("%Y%m%d")
        sys.stdout = _Tee(sys.stdout, LOGS_DIR / f"setup-{stamp}.log")
        print(f"\n----- {datetime.datetime.now():%Y-%m-%d %H:%M:%S} setup_tasks.py {command} -----")
    except Exception:
        pass  # log 開不了不影響安裝


def ok(msg: str) -> None:
    print(f"   [OK] {msg}")


def warn(msg: str) -> None:
    print(f"   [WARN] {msg}")


def fail(msg: str) -> None:
    print(f"   [FAIL] {msg}")


def info(msg: str) -> None:
    print(f"   {msg}")


def show_cmd(cmd, cwd: Optional[Path] = None) -> None:
    text = " ".join(f'"{c}"' if " " in str(c) else str(c) for c in cmd)
    where = f"（於 {cwd}）" if cwd else ""
    print(f">> 指令：{text}{where}")


def run_live(cmd, cwd: Optional[Path] = None, env: Optional[dict] = None) -> int:
    """在同一個視窗執行並直接顯示輸出（pip / npm 的進度條看得到）。"""
    show_cmd(cmd, cwd)
    try:
        return subprocess.call([str(c) for c in cmd], cwd=str(cwd) if cwd else None, env=env)
    except FileNotFoundError:
        fail(f"找不到程式：{cmd[0]}")
        return 127


def run_capture(cmd, cwd: Optional[Path] = None, timeout: int = 120, input_text: Optional[str] = None,
                quiet: bool = False):
    """執行並取回輸出（回傳 returncode, output）。失敗時印出最後 30 行。"""
    if not quiet:
        show_cmd(cmd, cwd)
    try:
        proc = subprocess.run(
            [str(c) for c in cmd],
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            input=input_text,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=NO_WINDOW,
        )
    except FileNotFoundError:
        return 127, f"找不到程式：{cmd[0]}"
    except subprocess.TimeoutExpired:
        return 124, f"逾時（{timeout} 秒）"
    out = (proc.stdout or "") + (proc.stderr or "")
    if proc.returncode != 0 and not quiet:
        tail = out.strip().splitlines()[-30:]
        if tail:
            print("   ---- 最後輸出 ----")
            for line in tail:
                print(f"   | {line}")
    return proc.returncode, out


def ask_yes_no(question: str, default: bool = True) -> bool:
    suffix = "[Y/n]" if default else "[y/N]"
    try:
        ans = input(f"   {question} {suffix}：").strip().lower()
    except EOFError:
        return default
    if not ans:
        return default
    return ans in ("y", "yes", "是")


def pause(msg: str = "按 Enter 繼續...") -> None:
    try:
        input(f"   {msg}")
    except EOFError:
        pass


def file_hash(path: Path) -> str:
    if not path.exists():
        return ""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def deps_hash(req_file: Path = REQ_FILE, constraints_file: Path = CONSTRAINTS_FILE) -> str:
    """D-071：requirements.txt＋constraints.txt 的雜湊，與 launcher.py 的 deps_hash() 算法相同（共用 .deps.hash）。"""
    req = file_hash(req_file)
    if not constraints_file.exists():
        return req
    return hashlib.sha256(f"{req}:{file_hash(constraints_file)}".encode("ascii")).hexdigest()


def installed_deps_hash() -> str:
    return DEPS_HASH_FILE.read_text().strip() if DEPS_HASH_FILE.exists() else ""


def system_busy_ports() -> list:
    """D-071：本專案的後端 8000／前端 5173 有沒有在跑（在跑時 .venv、node_modules 的檔案會被佔用）。"""
    return [port for port in (8000, 5173) if port_open(port)]


def install_running_check(what: str) -> bool:
    """D-071：安裝或刪除套件前，系統還開著就先提醒（Windows 上檔案被佔用會 EPERM／WinError 32）。回傳 True = 可以繼續。"""
    busy = system_busy_ports()
    if not busy:
        return True
    ports = "、".join(str(p) for p in busy)
    warn(f"系統好像還開著（127.0.0.1:{ports} 有回應）。{what}時，執行中的程式會佔住檔案，安裝可能失敗或只裝一半。")
    info("請先關閉 start.bat 的視窗（或在那個視窗按 Ctrl+C），再繼續。")
    return ask_yes_no("已經關閉了，要繼續嗎？", False)


def is_admin() -> bool:
    if not IS_WINDOWS:
        return os.geteuid() == 0 if hasattr(os, "geteuid") else False
    try:
        import ctypes

        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def parse_version(text: str) -> tuple:
    m = re.search(r"(\d+)(?:\.(\d+))?(?:\.(\d+))?", text or "")
    if not m:
        return ()
    return tuple(int(x) for x in m.groups() if x is not None)


def python_version_ok(ver: tuple) -> bool:
    return PY_MIN <= tuple(ver[:2]) < PY_MAX_EXCLUSIVE


# --------------------------------------------------------------------------- .env 讀寫


def read_env_value(name: str, path: Path = ENV_PATH) -> str:
    try:
        for raw in path.read_text(encoding="utf-8-sig").splitlines():
            line = raw.strip()
            if line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            if key.strip() == name:
                return val.strip().strip('"').strip("'")
    except Exception:
        pass
    return ""


def set_env_values(values: dict, path: Path = ENV_PATH) -> None:
    """更新 .env 中指定的鍵（保留其他內容與註解）；沒有的鍵加在檔尾。"""
    text = path.read_text(encoding="utf-8-sig") if path.exists() else ""
    lines = text.splitlines()
    done = set()
    for i, raw in enumerate(lines):
        stripped = raw.strip()
        if stripped.startswith("#") or "=" not in stripped:
            continue
        key = stripped.split("=", 1)[0].strip()
        if key in values and key not in done:
            lines[i] = f"{key}={values[key]}"
            done.add(key)
    for key, val in values.items():
        if key not in done:
            lines.append(f"{key}={val}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def build_db_url(user: str, password: str, db: str, host: str = DB_HOST, port: int = DB_PORT) -> str:
    return (
        f"mysql+aiomysql://{urllib.parse.quote(user, safe='')}:{urllib.parse.quote(password, safe='')}"
        f"@{host}:{port}/{db}?charset=utf8mb4"
    )


def parse_db_url(url: str) -> dict:
    """解析 DATABASE_URL；解析不了回傳空 dict。"""
    if not url:
        return {}
    try:
        parts = urllib.parse.urlsplit(url)
        return {
            "user": urllib.parse.unquote(parts.username or ""),
            "password": urllib.parse.unquote(parts.password or ""),
            "host": parts.hostname or DB_HOST,
            "port": parts.port or DB_PORT,
            "db": (parts.path or "/").lstrip("/"),
        }
    except Exception:
        return {}


def is_safe_password(pw: str) -> bool:
    """連線字串用的密碼只接受英數字（避免 @ : / # ? % 造成解析錯誤，見 mysql-setup-windows.md）。"""
    return bool(pw) and pw != PLACEHOLDER_PASSWORD and bool(re.fullmatch(r"[A-Za-z0-9]{8,64}", pw))


def generate_password(length: int = 24) -> str:
    alphabet = string.ascii_letters + string.digits
    while True:
        pw = "".join(secrets.choice(alphabet) for _ in range(length))
        if any(c.isdigit() for c in pw) and any(c.isupper() for c in pw) and any(c.islower() for c in pw):
            return pw


def mask_url(url: str) -> str:
    return re.sub(r"(//[^:/@]+:)[^@]*@", r"\1****@", url or "")


# --------------------------------------------------------------------------- 連接埠


def port_owners(port: int) -> list:
    """回傳 [(pid, 程式名稱)]，只看 LISTENING。"""
    if not IS_WINDOWS:
        return []
    rc, out = run_capture(["netstat", "-ano", "-p", "TCP"], quiet=True, timeout=20)
    owners = []
    seen = set()
    for line in out.splitlines():
        parts = line.split()
        if len(parts) < 5 or "LISTEN" not in line.upper():
            continue
        if not parts[1].endswith(f":{port}"):
            continue
        pid = parts[-1]
        if not pid.isdigit() or pid in seen or pid == "0":
            continue
        seen.add(pid)
        _, task = run_capture(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"], quiet=True, timeout=20)
        name = "未知"
        m = re.match(r'"([^"]+)"', task.strip())
        if m:
            name = m.group(1)
        owners.append((pid, name))
    return owners


def port_open(port: int, host: str = "127.0.0.1", timeout: float = 1.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def probe_mysql(port: int = DB_PORT) -> str:
    """'none'：沒有程式在聽；'mysql'：MySQL／MariaDB 握手封包；'other'：有程式在聽但不是 MySQL。"""
    # 連線階段的任何錯誤（拒絕、逾時）都代表沒有程式在聽。
    # 注意：Windows 連到沒人在聽的 127.0.0.1 連接埠，會先重試約 2 秒才回「拒絕」，
    # 所以連線逾時不能當成「有其他程式」（2026-12-09 PO 實測：3306 沒人用卻被判成被佔用）。
    try:
        s = socket.create_connection(("127.0.0.1", port), timeout=5)
    except OSError:
        return "none"
    with s:
        s.settimeout(5)
        try:
            data = s.recv(256)
        except OSError:
            data = b""
    # 封包 = 3 位元組長度 + 1 位元組序號 + 內容；內容第一個位元組 10 = 協定版本，0xFF = 錯誤（例如主機被擋）
    if len(data) >= 5 and data[4] in (10, 0xFF):
        return "mysql"
    return "other"


# --------------------------------------------------------------------------- 軟體檢查


def node_status() -> tuple:
    """回傳 (ok, 說明)。"""
    node = shutil.which("node")
    if not node:
        return False, "找不到 Node.js"
    rc, out = run_capture([node, "-v"], quiet=True)
    ver = parse_version(out)
    if rc != 0 or not ver:
        return False, f"Node.js 無法執行（{node}）"
    if ver[0] < NODE_MIN:
        return False, f"Node.js 版本太舊：v{'.'.join(map(str, ver))}（需要 v{NODE_MIN} 以上）"
    npm = shutil.which("npm.cmd") or shutil.which("npm")
    if not npm:
        return False, "找到 Node.js，但找不到 npm"
    rc, out = run_capture([npm, "-v"], quiet=True)
    nver = parse_version(out)
    if rc != 0 or not nver:
        return False, "npm 無法執行"
    if nver[0] < NPM_MIN:
        return False, f"npm 版本太舊：{'.'.join(map(str, nver))}（需要 {NPM_MIN} 以上）"
    return True, f"Node.js v{'.'.join(map(str, ver))}、npm {'.'.join(map(str, nver))}"


def vcredist_status() -> tuple:
    if not IS_WINDOWS:
        return True, "非 Windows，略過"
    try:
        import winreg
    except ImportError:
        return True, "無法讀取登錄檔，略過"
    keys = [
        r"SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\X64",
        r"SOFTWARE\WOW6432Node\Microsoft\VisualStudio\14.0\VC\Runtimes\X64",
    ]
    for key in keys:
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key) as k:
                installed = winreg.QueryValueEx(k, "Installed")[0]
                major = winreg.QueryValueEx(k, "Major")[0]
                minor = winreg.QueryValueEx(k, "Minor")[0]
                if installed == 1 and (major, minor) >= (14, 29):
                    return True, f"Visual C++ 執行階段 {major}.{minor}"
                return False, f"Visual C++ 執行階段版本太舊：{major}.{minor}"
        except OSError:
            continue
    return False, "找不到 Visual C++ 2015-2022 x64 執行階段（torch、MySQL 需要）"


def tesseract_cmd() -> Optional[str]:
    sys.path.insert(0, str(SCRIPTS_DIR))
    try:
        from check_tesseract import resolve_cmd  # 與後端相同的尋找順序

        return resolve_cmd()
    except Exception:
        return shutil.which("tesseract")


def python_on_path_status() -> tuple:
    """start.bat 直接呼叫 python；檢查它是不是真的 Python 3.10 以上（不是 Microsoft Store 的捷徑）。"""
    exe = shutil.which("python")
    if not exe:
        return False, "PATH 上找不到 python 指令（start.bat 需要）"
    rc, out = run_capture([exe, "-c", "import sys;print('%d.%d.%d' % sys.version_info[:3])"], quiet=True, timeout=30)
    if rc != 0:
        if "WindowsApps" in exe:
            return False, f"python 指向 Microsoft Store 捷徑（{exe}），不是真的 Python"
        return False, f"python 無法執行（{exe}）"
    ver = parse_version(out)
    if not python_version_ok(ver):
        return False, f"python 版本 {'.'.join(map(str, ver))} 不在 3.10 ~ 3.13（{exe}）"
    return True, f"python {'.'.join(map(str, ver))}（{exe}）"


# --------------------------------------------------------------------------- MySQL 服務


def mysql_services() -> list:
    """以 PowerShell 列出名稱或執行檔含 mysql / mariadb 的 Windows 服務。"""
    if not IS_WINDOWS:
        return []
    ps = (
        "[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
        "$s=@(Get-CimInstance Win32_Service | Where-Object { $_.Name -match 'mysql|mariadb' -or $_.PathName -match 'mysqld' }"
        " | Select-Object Name,State,StartMode,PathName);"
        "ConvertTo-Json -Compress -InputObject $s"
    )
    rc, out = run_capture(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps], quiet=True, timeout=60)
    if rc != 0 or not out.strip():
        return []
    try:
        data = json.loads(out.strip())
    except ValueError:
        return []
    if isinstance(data, dict):
        data = [data]
    return [d for d in data if isinstance(d, dict) and d.get("Name")]


def mysql_server_dirs() -> list:
    """Program Files\\MySQL\\MySQL Server X.Y\\bin（新版在前）。"""
    roots = [
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "MySQL",
        Path(os.environ.get("ProgramW6432", r"C:\Program Files")) / "MySQL",
    ]
    found = {}
    for root in roots:
        if not root.is_dir():
            continue
        for mysqld in root.glob("MySQL Server*/bin/mysqld.exe"):
            found[str(mysqld.parent.parent).lower()] = mysqld.parent.parent
    return sorted(found.values(), key=lambda p: parse_version(p.name), reverse=True)


def service_defaults_file(path_name: str) -> Optional[Path]:
    m = re.search(r'--defaults-file="?([^"]+?\.ini)"?(?:\s|$)', path_name or "", re.IGNORECASE)
    return Path(m.group(1)) if m else None


def ini_value(ini: Path, key: str) -> str:
    try:
        for raw in ini.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw.strip()
            if "=" in line and line.split("=", 1)[0].strip().lower() == key:
                return line.split("=", 1)[1].strip().strip('"')
    except Exception:
        pass
    return ""


def mysql_status_code(verbose: bool = True) -> int:
    probe = probe_mysql(DB_PORT)
    services = mysql_services()
    if probe == "mysql":
        if verbose:
            ok("127.0.0.1:3306 上的 MySQL 正在執行")
        return 0
    if probe == "other":
        owners = port_owners(DB_PORT)
        if IS_WINDOWS and not owners:
            # netstat 找不到任何程式在聽 3306：當作沒有被佔用
            probe = "none"
        else:
            if verbose:
                fail("3306 被其他程式佔用，而且不是 MySQL")
                for pid, name in owners:
                    info(f"佔用者：{name}（PID {pid}）")
            return 13
    if services:
        stopped = [s for s in services if str(s.get("State", "")).lower() != "running"]
        if stopped:
            if verbose:
                for s in stopped:
                    warn(f"MySQL 服務「{s['Name']}」目前是 {s.get('State')}（啟動類型 {s.get('StartMode')}）")
            return 12
        if verbose:
            for s in services:
                ini = service_defaults_file(s.get("PathName", ""))
                port = ini_value(ini, "port") if ini else ""
                warn(f"MySQL 服務「{s['Name']}」在執行，但 3306 沒有回應（設定的連接埠：{port or '未知'}）")
        return 14
    if mysql_server_dirs():
        if verbose:
            warn("已安裝 MySQL 程式，但還沒有建立 Windows 服務（尚未初始化）")
        return 11
    if verbose:
        warn("這台電腦還沒有安裝 MySQL")
    return 10


def wait_for_port(port: int, timeout: int = 60) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if probe_mysql(port) == "mysql":
            return True
        time.sleep(1)
    return False


def start_service(name: str) -> bool:
    """設為開機自動啟動並啟動服務；以 3306 是否回應 MySQL 握手為準（net start 的訊息會依系統語言不同）。"""
    run_capture(["sc", "config", name, "start=", "auto"])
    run_capture(["net", "start", name], timeout=120)
    return wait_for_port(DB_PORT, 60)


def service_name_free(name: str) -> bool:
    rc, _ = run_capture(["sc", "query", name], quiet=True)
    return rc != 0


def initialize_mysql_server() -> Optional[bool]:
    """
    MySQL 程式已安裝（winget 的 Oracle.MySQL 只放程式檔，不會建服務）時，初始化資料夾並註冊服務。
    回傳 True = 全新初始化（root 沒有密碼，接著要設定）；False = 沿用舊資料夾；None = 失敗。
    """
    if not is_admin():
        fail("初始化 MySQL 需要系統管理員權限，請用 setup.bat 的選單 5（會自動要求權限）。")
        return None
    servers = mysql_server_dirs()
    if not servers:
        fail("找不到 MySQL Server 程式資料夾（C:\\Program Files\\MySQL\\MySQL Server *）")
        return None
    basedir = servers[0]
    mysqld = basedir / "bin" / "mysqld.exe"
    ver = parse_version(basedir.name) or (8, 4)
    program_data = Path(os.environ.get("ProgramData", r"C:\ProgramData"))
    conf_dir = program_data / "MySQL" / basedir.name
    datadir = conf_dir / "Data"
    ini = conf_dir / "my.ini"
    info(f"MySQL 程式：{basedir}")
    info(f"設定檔：{ini}")
    info(f"資料夾：{datadir}")

    fresh = not (datadir.is_dir() and any(datadir.iterdir()))
    conf_dir.mkdir(parents=True, exist_ok=True)
    if not ini.exists():
        ini.write_text(
            "[mysqld]\n"
            f'basedir="{basedir.as_posix()}"\n'
            f'datadir="{datadir.as_posix()}"\n'
            f"port={DB_PORT}\n"
            "# 只允許本機連線（CLAUDE.md #10 的精神）\n"
            "bind-address=127.0.0.1\n"
            "loose-mysqlx-bind-address=127.0.0.1\n"
            "character-set-server=utf8mb4\n"
            "collation-server=utf8mb4_0900_ai_ci\n"
            "\n[client]\n"
            f"port={DB_PORT}\n",
            encoding="utf-8",
        )
        ok("已建立 my.ini")
    else:
        info("my.ini 已存在，沿用")

    if fresh:
        rc, out = run_capture([mysqld, f"--defaults-file={ini}", "--initialize-insecure", "--console"], timeout=600)
        if rc != 0:
            fail("MySQL 初始化失敗（上方是最後輸出）。常見原因：缺少 Visual C++ 執行階段（選單 4）、磁碟空間不足、防毒軟體阻擋。")
            return None
        ok("MySQL 資料夾初始化完成")
    else:
        warn("資料夾已有舊資料，不重新初始化，直接註冊服務（root 密碼沿用舊的）")

    name = f"MySQL{ver[0]}{ver[1] if len(ver) > 1 else ''}"
    if not service_name_free(name):
        name = name + "_AIP"
    rc, out = run_capture([mysqld, "--install", name, f"--defaults-file={ini}"], timeout=120)
    if rc != 0:
        fail(f"註冊 Windows 服務 {name} 失敗")
        return None
    ok(f"已註冊 Windows 服務：{name}（開機自動啟動）")
    if not start_service(name):
        fail(f"MySQL 服務 {name} 啟動失敗或 60 秒內沒有回應。")
        err_logs = sorted(datadir.glob("*.err"), key=lambda p: p.stat().st_mtime, reverse=True)
        if err_logs:
            info(f"錯誤紀錄檔：{err_logs[0]}")
            try:
                for line in err_logs[0].read_text(encoding="utf-8", errors="replace").splitlines()[-15:]:
                    print(f"   | {line}")
            except Exception:
                pass
        return None
    ok("MySQL 服務已啟動（127.0.0.1:3306）")
    return fresh


# --------------------------------------------------------------------------- 子指令


def cmd_need(what: str) -> int:
    if what == "node":
        good, msg = node_status()
    elif what == "vcredist":
        good, msg = vcredist_status()
    elif what == "tesseract":
        cmd = tesseract_cmd()
        good, msg = (bool(cmd), f"Tesseract：{cmd}" if cmd else "找不到 Tesseract OCR")
    elif what == "longpaths":
        good = longpaths_enabled()
        msg = "Windows 長路徑支援已開啟" if good else "Windows 長路徑支援未開啟"
    elif what == "backend":
        current = deps_hash()
        old = installed_deps_hash()
        if not VENV_DIR.exists():
            good, msg = False, "還沒有安裝後端套件（AI_platform\\.venv 不存在）"
        elif not venv_python_ok():
            good, msg = False, "AI_platform\\.venv 已損壞，需要重新安裝後端套件"
        elif current != old:
            good, msg = False, "requirements.txt 或 constraints.txt 有變更，後端套件需要重新安裝"
        else:
            good, msg = True, "後端套件已安裝"
    elif what == "database":
        good, msg = database_ready()
    else:
        print(f"未知項目：{what}")
        return 2
    (ok if good else warn)(msg)
    return 0 if good else 1


def longpaths_enabled() -> bool:
    if not IS_WINDOWS:
        return True
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\FileSystem") as k:
            return winreg.QueryValueEx(k, "LongPathsEnabled")[0] == 1
    except OSError:
        return False


def database_ready() -> tuple:
    """MySQL 在 3306 執行、.env 已設定密碼；有 PyMySQL 時再實際登入。"""
    code = mysql_status_code(verbose=False)
    if code == 10:
        return False, "還沒有安裝 MySQL"
    if code != 0:
        return False, "MySQL 沒有在 127.0.0.1:3306 執行"
    pw = parse_db_url(read_env_value("DATABASE_URL")).get("password", "")
    if not pw or pw == PLACEHOLDER_PASSWORD:
        return False, ".env 的 DATABASE_URL 還是範例密碼（還沒建立資料庫與帳號）"
    try:
        import pymysql
    except ImportError:
        return True, "MySQL 已執行、.env 已設定（未安裝後端套件，略過登入測試）"
    if app_user_works(pymysql, pw):
        return True, f"帳號 {DB_USER} 可以登入 {ALL_DB_LABEL}"
    return False, f"帳號 {DB_USER} 無法用 .env 的密碼登入（密碼不符或資料庫不存在）"


def cmd_python_path() -> int:
    good, msg = python_on_path_status()
    if good:
        ok(msg)
        return 0
    warn(msg)
    info("start.bat 用 python 指令啟動。處理方式（任選一）：")
    info("  1. 設定 → 應用程式 → 進階應用程式設定 → 應用程式執行別名，關閉 python.exe 與 python3.exe")
    info("  2. 重新執行選單 2（會安裝 Python 3.12 並加入 PATH），然後關掉這個視窗重開")
    return 1


def cmd_longpaths() -> int:
    if not IS_WINDOWS:
        return 0
    import winreg

    key = r"SYSTEM\CurrentControlSet\Control\FileSystem"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key) as k:
            if winreg.QueryValueEx(k, "LongPathsEnabled")[0] == 1:
                ok("Windows 長路徑支援已開啟")
                return 0
    except OSError:
        pass
    if not is_admin():
        warn("Windows 長路徑支援未開啟（需要系統管理員權限才能開啟；部分套件路徑很長時會安裝失敗）")
        return 0
    print(r">> 指令：reg add HKLM\SYSTEM\CurrentControlSet\Control\FileSystem /v LongPathsEnabled /t REG_DWORD /d 1 /f")
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key, 0, winreg.KEY_SET_VALUE) as k:
            winreg.SetValueEx(k, "LongPathsEnabled", 0, winreg.REG_DWORD, 1)
        ok("已開啟 Windows 長路徑支援（避免 pip 安裝時路徑過長失敗）")
    except OSError as exc:
        warn(f"無法開啟長路徑支援：{exc}")
    return 0


def cmd_env() -> int:
    print(">> 呼叫檔案：scripts\\init_env.py")
    had_key = bool(read_env_value("FERNET_MASTER_KEY")) if ENV_PATH.exists() else False
    if not ENV_EXAMPLE_PATH.exists() and not ENV_PATH.exists():
        fail("找不到 AI_platform\\.env.example，專案檔案可能不完整，請重新取得專案。")
        return 1
    rc = run_live([sys.executable, SCRIPTS_DIR / "init_env.py"], cwd=BASE_DIR)
    if rc != 0:
        return rc
    for sub in ("storage", "storage/uploads", "storage/images", "logs", "models"):
        (BASE_DIR / sub).mkdir(parents=True, exist_ok=True)
    ok("storage、logs、models 資料夾就緒")
    if not had_key and read_env_value("FERNET_MASTER_KEY"):
        print()
        print("   ★ 請立刻把上面的 Master Key 複製到另一個安全的地方（例如密碼管理器）。")
        print("   ★ 這把金鑰遺失 = 資料庫裡所有 API Key 都無法解密。")
        pause("備份好之後按 Enter 繼續...")
    mode = read_env_value("LLM_MODE") or "mock"
    info(f"LLM_MODE={mode}（start.bat 預設用 mock 試用；正式使用請執行 start-live.bat）")
    return 0


def venv_python_ok() -> bool:
    if not VENV_PY.exists():
        return False
    rc, out = run_capture([VENV_PY, "-c", "import sys;print('%d.%d' % sys.version_info[:2])"], quiet=True, timeout=60)
    return rc == 0 and python_version_ok(parse_version(out))


def remove_tree(path: Path) -> bool:
    def _onerror(func, p, _exc):
        try:
            os.chmod(p, 0o700)
            func(p)
        except Exception:
            pass

    if not path.exists():
        return True
    print(f">> 刪除：{path}")
    shutil.rmtree(path, onerror=_onerror)
    if path.exists():
        fail(f"無法完全刪除 {path}。請先關閉 start.bat 視窗、VS Code／PyCharm 等編輯器後再試。")
        return False
    return True


def cmd_backend(force: bool = False) -> int:
    ver = sys.version_info
    if not python_version_ok((ver.major, ver.minor)):
        fail(f"目前的 Python {ver.major}.{ver.minor} 不在 3.10 ~ 3.13，請先執行選單 2")
        return 1
    if sys.maxsize <= 2 ** 32:
        fail(f"目前的 Python 是 32 位元（{sys.executable}），torch 沒有 32 位元版本。請改裝 Python 3.12 64 位元（選單 2）")
        return 1
    if VENV_DIR.exists() and not venv_python_ok():
        warn(".venv 已損壞（例如專案搬家或 Python 被移除／升級），重新建立")
        if not remove_tree(VENV_DIR):
            return 1
    if not VENV_DIR.exists():
        rc = run_live([sys.executable, "-m", "venv", "--system-site-packages", ".venv"], cwd=BASE_DIR)
        if rc != 0 or not VENV_PY.exists():
            fail("建立 .venv 失敗。若訊息提到 ensurepip，請重新安裝 Python（選單 2）。")
            return 1
        ok(".venv 建立完成")
    else:
        ok(".venv 已存在")

    current = deps_hash()
    old = installed_deps_hash()
    env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8", PIP_DISABLE_PIP_VERSION_CHECK="1")
    if force or current != old:
        if not install_running_check("安裝後端套件"):
            return 1
        run_live([VENV_PY, "-m", "pip", "install", "--upgrade", "pip"], cwd=BASE_DIR, env=env)
        info("安裝後端套件（torch 約 200MB，第一次可能要 5 ~ 15 分鐘）...")
        base = [VENV_PY, "-m", "pip", "install", "--prefer-binary", "-r", REQ_FILE]
        if CONSTRAINTS_FILE.exists():
            # D-071：照 constraints.txt 鎖定的版本安裝（與開發電腦測試通過的版本相同）
            base += ["-c", CONSTRAINTS_FILE]
        rc = run_live(base, cwd=BASE_DIR, env=env)
        if rc != 0:
            warn("第一次安裝失敗，清除快取後再試一次")
            rc = run_live(base + ["--no-cache-dir"], cwd=BASE_DIR, env=env)
        if rc != 0:
            fail("後端套件安裝失敗。請看上方 pip 的錯誤，常見原因：")
            info("- 網路或公司 Proxy：先設定 set HTTPS_PROXY=http://代理位址:埠 再執行")
            info("- 路徑太長：執行選單 13（開啟長路徑支援）後重開機")
            info("- 檔案被佔用：關閉 start.bat 視窗與編輯器，或執行選單 R 修復")
            info("- Python 版本：需要 3.10 ~ 3.13（64 位元）")
            info("- 找不到符合的版本（No matching distribution）：constraints.txt 鎖定的版本可能不支援這版 Python，改用 Python 3.12（選單 2）")
            return rc
        DEPS_HASH_FILE.write_text(current)
        ok("後端套件安裝完成")
    else:
        ok("後端套件與 requirements.txt、constraints.txt 一致，略過安裝（要強制重裝請用選單 R）")

    rc, out = run_capture([VENV_PY, "-m", "pip", "check"], cwd=BASE_DIR, timeout=300)
    if rc != 0:
        warn("pip check 回報套件相依不一致（上方是內容），通常不影響啟動；若啟動失敗請執行選單 R")
    else:
        ok("pip check 通過")
    rc, out = run_capture(
        [VENV_PY, "-c", "import fastapi, uvicorn, litellm, sqlalchemy, aiomysql, pymysql, alembic, fitz, cryptography, torch"],
        cwd=BASE_DIR, timeout=600,
    )
    if rc != 0:
        if "dll" in out.lower():
            fail("載入套件時缺少 DLL：通常是 Visual C++ 執行階段沒有安裝，請執行選單 4 後重試")
            return 31  # setup.bat 看到 31 會詢問要不要安裝 Visual C++
        fail("後端套件無法載入，請執行選單 R 重裝")
        return 1
    ok("後端主要套件可以正常載入")
    return 0


def cmd_frontend(force: bool = False) -> int:
    good, msg = node_status()
    if not good:
        fail(msg + "，請先執行選單 3（安裝 Node.js）")
        return 1
    ok(msg)
    npm = shutil.which("npm.cmd") or "npm.cmd"
    current = file_hash(PKG_FILE)
    old = FE_HASH_FILE.read_text().strip() if FE_HASH_FILE.exists() else ""
    if not force and current == old and (FRONTEND_DIR / "node_modules").is_dir():
        ok("前端套件與 package.json 一致，略過安裝（要強制重裝請用選單 R）")
        return 0
    # D-071：npm ci 會先刪掉整個 node_modules，前端還開著時 esbuild.exe 等檔案被佔用會 EPERM
    if not install_running_check("安裝前端套件"):
        return 1
    rc = 1
    if LOCK_FILE.exists():
        rc = run_live([npm, "ci", "--no-audit", "--no-fund"], cwd=FRONTEND_DIR)
        if rc != 0:
            warn("npm ci 失敗，改用 npm install 再試一次")
    if rc != 0:
        rc = run_live([npm, "install", "--no-audit", "--no-fund"], cwd=FRONTEND_DIR)
    if rc != 0:
        fail("前端套件安裝失敗。常見原因：")
        info("- 網路或公司 Proxy：npm config set proxy http://代理位址:埠 與 npm config set https-proxy 同上")
        info("- EPERM／EBUSY：檔案被佔用，關閉 start.bat、編輯器、防毒即時掃描後執行選單 R")
        info("- 專案放在 OneDrive 同步資料夾：建議搬到 D:\\ 之類的本機資料夾")
        return rc
    FE_HASH_FILE.write_text(current)
    ok("前端套件安裝完成")
    return 0


def _connect(pymysql, user: str, password: str, database: Optional[str] = None):
    return pymysql.connect(
        host=DB_HOST, port=DB_PORT, user=user, password=password, database=database,
        charset="utf8mb4", connect_timeout=5, autocommit=True,
    )


def app_user_works(pymysql, password: str) -> bool:
    try:
        for db in ALL_DB_NAMES:
            conn = _connect(pymysql, DB_USER, password, db)
            conn.close()
        return True
    except Exception:
        return False


def ask_new_password(label: str) -> Optional[str]:
    for _ in range(3):
        pw1 = getpass.getpass(f"   請設定 {label}（只用英文字母與數字，至少 8 個字，輸入時不會顯示）：")
        if not re.fullmatch(r"[A-Za-z0-9]{8,64}", pw1 or ""):
            warn("密碼需為 8 ~ 64 個英文字母或數字")
            continue
        pw2 = getpass.getpass("   請再輸入一次：")
        if pw1 != pw2:
            warn("兩次輸入不一樣")
            continue
        return pw1
    return None


def root_connection(pymysql, fresh: bool):
    if fresh:
        try:
            conn = _connect(pymysql, "root", "")
        except Exception as exc:
            fail(f"無法連線剛初始化的 MySQL：{type(exc).__name__} {exc.args[:1]}")
            return None
        print()
        print("   全新的 MySQL：接下來設定 root（最高權限）密碼。請自己記好，不要貼給 AI。")
        pw = ask_new_password("MySQL root 密碼")
        if not pw:
            fail("沒有設定 root 密碼，停止")
            return None
        cur = conn.cursor()
        print(">> 執行 SQL：ALTER USER 'root'@'localhost' IDENTIFIED BY '****'")
        cur.execute("ALTER USER 'root'@'localhost' IDENTIFIED BY %s", (pw,))
        ok("root 密碼已設定")
        return conn
    print()
    print("   需要 MySQL root 密碼來建立資料庫與帳號（只用這一次，不會儲存）。")
    for attempt in range(3):
        pw = getpass.getpass("   請輸入 MySQL root 密碼（輸入時不會顯示）：")
        try:
            return _connect(pymysql, "root", pw)
        except Exception as exc:
            code = exc.args[0] if getattr(exc, "args", None) else ""
            if code == 1045:
                warn("密碼錯誤（Access denied）")
            else:
                warn(f"無法連線：{type(exc).__name__} {code}")
    fail("無法以 root 登入。忘記 root 密碼可參考 MySQL 官方文件「Resetting the Root Password: Windows Systems」。")
    return None


def setup_database(pymysql, conn, app_password: str) -> bool:
    cur = conn.cursor()
    for db in ALL_DB_NAMES:
        print(f">> 執行 SQL：CREATE DATABASE IF NOT EXISTS {db} CHARACTER SET utf8mb4 ...")
        try:
            cur.execute(f"CREATE DATABASE IF NOT EXISTS `{db}` CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci")
        except pymysql.err.MySQLError as exc:
            if exc.args and exc.args[0] == 1273:  # 不認得 0900 定序（MariaDB／舊版）
                cur.execute(f"CREATE DATABASE IF NOT EXISTS `{db}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci")
            else:
                raise
    # localhost 與 127.0.0.1 都建立，避免 skip-name-resolve 時 127.0.0.1 對不到 localhost
    for host in ("localhost", "127.0.0.1"):
        print(f">> 執行 SQL：CREATE USER IF NOT EXISTS '{DB_USER}'@'{host}' / ALTER USER ... IDENTIFIED BY '****'")
        cur.execute(f"CREATE USER IF NOT EXISTS '{DB_USER}'@'{host}' IDENTIFIED BY %s", (app_password,))
        cur.execute(f"ALTER USER '{DB_USER}'@'{host}' IDENTIFIED BY %s", (app_password,))
        for db in ALL_DB_NAMES:
            cur.execute(f"GRANT ALL PRIVILEGES ON `{db}`.* TO '{DB_USER}'@'{host}'")
    cur.execute("FLUSH PRIVILEGES")
    ok(f"資料庫 {ALL_DB_LABEL} 與帳號 {DB_USER} 已就緒")
    return True


def write_backup_cnf(password: str) -> None:
    if BACKUP_CNF.exists():
        info(f"備份憑證檔已存在，不修改：{BACKUP_CNF}")
        return
    if not ask_yes_no(f"要建立資料庫備份用的憑證檔嗎？（{BACKUP_CNF}，backup_db.bat 會用到）", True):
        return
    BACKUP_CNF.write_text(f"[client]\nuser={DB_USER}\npassword={password}\nhost={DB_HOST}\nport={DB_PORT}\n", encoding="utf-8")
    if IS_WINDOWS:
        user = os.environ.get("USERNAME", "")
        if user:
            run_capture(["icacls", str(BACKUP_CNF), "/inheritance:r", "/grant:r", f"{user}:F"], quiet=True)
    ok(f"已建立備份憑證檔（只有你的帳號可讀）：{BACKUP_CNF}")


def cmd_mysql() -> int:
    try:
        import pymysql  # noqa: F401
    except ImportError:
        fail("找不到 PyMySQL：請用 .venv 的 Python 執行，或先執行選單 7 安裝後端套件")
        return 20
    import pymysql

    if not ENV_PATH.exists():
        rc = cmd_env()
        if rc != 0:
            return rc

    code = mysql_status_code()
    fresh = False
    if code == 10:
        fail("尚未安裝 MySQL。請用 setup.bat 選單 5（會用 winget 安裝 Oracle.MySQL）。")
        return 1
    if code == 13:
        info("請關閉佔用 3306 的程式（或把它改到別的連接埠）後再執行一次。")
        return 1
    if code == 14:
        info("MySQL 不是用 3306：請把 my.ini 的 port 改回 3306 後重新啟動 MySQL 服務，或手動調整 .env 的 DATABASE_URL。")
        return 1
    if code == 12:
        if not is_admin():
            fail("啟動 MySQL 服務需要系統管理員權限，請用 setup.bat 選單 5。")
            return 1
        started = False
        for s in mysql_services():
            if str(s.get("State", "")).lower() != "running":
                print(f">> 啟動 MySQL 服務：{s['Name']}")
                if start_service(s["Name"]):
                    started = True
                    break
        if not started:
            fail("MySQL 服務啟動失敗。請按 Win+R 輸入 eventvwr 查看「Windows 記錄 → 應用程式」中的 MySQL 錯誤。")
            return 1
        ok("MySQL 服務已啟動")
    if code == 11:
        result = initialize_mysql_server()
        if result is None:
            return 1
        fresh = result

    # .env 已有可用的密碼就不用 root
    current = parse_db_url(read_env_value("DATABASE_URL"))
    env_pw = current.get("password", "")
    if not fresh and is_safe_password(env_pw) and app_user_works(pymysql, env_pw):
        ok(f".env 的帳號 {DB_USER} 已能登入 {ALL_DB_LABEL}，不需要變更")
        write_backup_cnf(env_pw)
        return 0

    conn = root_connection(pymysql, fresh)
    if conn is None:
        return 1
    try:
        app_pw = env_pw if is_safe_password(env_pw) else generate_password()
        setup_database(pymysql, conn, app_pw)
        cur = conn.cursor()
        cur.execute("SELECT VERSION()")
        info(f"MySQL 版本：{cur.fetchone()[0]}")
    except Exception as exc:
        fail(f"建立資料庫或帳號失敗：{type(exc).__name__} {exc.args[:1]}")
        return 1
    finally:
        conn.close()

    set_env_values({
        "DATABASE_URL": build_db_url(DB_USER, app_pw, DB_NAME),
        "TEST_DATABASE_URL": build_db_url(DB_USER, app_pw, TEST_DB_NAME),
        "DEMO_DATABASE_URL": build_db_url(DB_USER, app_pw, DEMO_DB_NAME),
    })
    ok(f".env 已寫入 DATABASE_URL：{mask_url(build_db_url(DB_USER, app_pw, DB_NAME))}")
    info("（ai_platform 帳號密碼由系統自動產生，只存在 AI_platform\\.env，不進版控）")
    if not app_user_works(pymysql, app_pw):
        fail(f"用 {DB_USER} 帳號登入失敗，請把上方訊息回報")
        return 1
    ok(f"已確認 {DB_USER} 可以登入三個資料庫")
    write_backup_cnf(app_pw)
    return 0


def cmd_migrate() -> int:
    py = VENV_PY if VENV_PY.exists() else Path(sys.executable)
    print(">> 呼叫檔案：scripts\\migrate_db.py")
    rc = run_live([py, SCRIPTS_DIR / "migrate_db.py"], cwd=BASE_DIR)
    if rc == 2:
        print()
        warn("這是已經有資料、但還沒納入版本控管的舊資料庫。為了安全，先備份再標記基準版本。")
        if ask_yes_no("要現在執行備份（scripts\\backup_db.bat）然後標記基準並升級嗎？", False):
            rc_b = run_live([py, SCRIPTS_DIR / "backup_db.py"], cwd=BASE_DIR)
            if rc_b != 0:
                fail("備份失敗，不進行標記。請先處理備份問題。")
                return rc_b
            rc = run_live([py, SCRIPTS_DIR / "migrate_db.py", "--stamp-baseline"], cwd=BASE_DIR)
    if rc != 0:
        fail("資料庫遷移沒有完成。先確認 MySQL 已啟動、.env 的 DATABASE_URL 正確（選單 5 可重新設定）。")
    return rc


def download(url: str, dest: Path) -> bool:
    tmp = dest.with_suffix(dest.suffix + ".part")
    print(f">> 下載：{url}")
    try:
        with urllib.request.urlopen(url, timeout=60) as resp, open(tmp, "wb") as fh:
            shutil.copyfileobj(resp, fh)
        if tmp.stat().st_size < 1024:
            raise OSError("檔案太小，可能下載失敗")
        os.replace(tmp, dest)
        return True
    except Exception as exc:
        try:
            tmp.unlink()
        except OSError:
            pass
        warn(f"下載失敗：{type(exc).__name__} {exc}")
        curl = shutil.which("curl.exe") or shutil.which("curl")
        if curl:
            rc = run_live([curl, "-L", "--fail", "-o", dest, url])
            return rc == 0 and dest.exists()
        return False


def cmd_tesseract() -> int:
    cmd = tesseract_cmd()
    if not cmd:
        warn("找不到 Tesseract OCR（掃描檔 OCR 只能改用視覺模型，其他功能不受影響）")
        info("手動安裝：docs\\guides\\ocr-setup-windows.md")
        return 0
    tessdata = Path(cmd).parent / "tessdata"
    langs_required = [x.strip() for x in (read_env_value("OCR_LANGS") or "chi_tra+eng").split("+") if x.strip()]
    missing = [lang for lang in langs_required if not (tessdata / f"{lang}.traineddata").exists()]
    if missing:
        if not is_admin():
            warn(f"缺少語言檔 {', '.join(missing)}，寫入 {tessdata} 需要系統管理員權限（選單 11 會自動要求）")
        else:
            for lang in missing:
                if download(TESSDATA_URL.format(lang=lang), tessdata / f"{lang}.traineddata"):
                    ok(f"已補上語言檔 {lang}")
                else:
                    warn(f"{lang} 下載失敗，可手動把 {lang}.traineddata 放進 {tessdata}")
    if not shutil.which("tesseract") and "Program Files" not in cmd and not read_env_value("TESSERACT_CMD"):
        set_env_values({"TESSERACT_CMD": cmd})
        ok(f".env 已寫入 TESSERACT_CMD={cmd}")
    print(">> 呼叫檔案：scripts\\check_tesseract.py")
    return run_live([sys.executable, SCRIPTS_DIR / "check_tesseract.py"], cwd=BASE_DIR)


def cmd_repair() -> int:
    if not install_running_check("刪除 .venv 與 node_modules"):
        return 1
    ok_all = remove_tree(VENV_DIR)
    ok_all = remove_tree(FRONTEND_DIR / "node_modules") and ok_all
    for f in (FE_HASH_FILE,):
        try:
            f.unlink()
        except OSError:
            pass
    if ok_all:
        ok("已清除 .venv 與 node_modules，接著重新安裝")
        return 0
    return 1


def url_reachable(url: str, timeout: float = 6.0) -> bool:
    try:
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "ai-platform-setup"})
        with urllib.request.urlopen(req, timeout=timeout):
            return True
    except urllib.error.HTTPError:
        return True  # 有回應就代表連得到
    except Exception:
        return False


def local_http_ok(url: str) -> bool:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(url, timeout=2):
            return True
    except urllib.error.HTTPError:
        return True
    except Exception:
        return False


def cmd_db_login() -> int:
    """健檢用：用 .env 的帳號試登入（需在 .venv 的 Python 執行）。"""
    try:
        import pymysql
    except ImportError:
        return 20
    pw = parse_db_url(read_env_value("DATABASE_URL")).get("password", "")
    if not pw or pw == PLACEHOLDER_PASSWORD:
        return 21
    return 0 if app_user_works(pymysql, pw) else 22


def cmd_check() -> int:
    problems = []

    def bad(key: str, msg: str):
        warn(msg)
        problems.append((key, msg))

    print("=" * 62)
    print("  環境健檢（只檢查，不安裝、不修改）")
    print("=" * 62)

    print("\n[1] 作業系統與權限")
    if IS_WINDOWS:
        winver = sys.getwindowsversion()
        info(f"Windows {winver.major}.{winver.minor} build {winver.build}")
        if winver.build < 17763:
            bad("os", "Windows 版本太舊（winget 需要 Windows 10 1809 以上）")
    info("目前是系統管理員" if is_admin() else "目前不是系統管理員（安裝類選項會自動要求權限）")

    print("\n[2] 專案位置與磁碟空間")
    path_str = str(ROOT_DIR)
    info(f"專案位置：{path_str}")
    if not path_str.isascii():
        bad("path", "專案路徑含中文或全形字，部分工具可能出錯，建議搬到純英文路徑（例如 D:\\AI_platform）")
    if " " in path_str:
        warn("專案路徑含空格，通常沒問題；若遇到怪錯誤可改放到沒有空格的路徑")
    if "onedrive" in path_str.lower():
        bad("path", "專案在 OneDrive 同步資料夾內，安裝套件時容易檔案被鎖，建議搬到本機資料夾")
    try:
        free_gb = shutil.disk_usage(ROOT_DIR).free / 1024 ** 3
        (ok if free_gb >= MIN_FREE_GB else warn)(f"磁碟可用空間 {free_gb:.1f} GB（建議至少 {MIN_FREE_GB} GB）")
        if free_gb < MIN_FREE_GB:
            problems.append(("disk", "磁碟空間不足"))
    except OSError:
        pass

    print("\n[3] 網路（安裝套件需要）")
    for name, url in (("PyPI", "https://pypi.org/simple/pip/"), ("npm", "https://registry.npmjs.org/vite"),
                      ("GitHub", "https://github.com/")):
        if url_reachable(url):
            ok(f"{name} 連得到")
        else:
            bad("network", f"{name} 連不到（{url}）：檢查網路、防火牆或 Proxy 設定")

    print("\n[4] 基本軟體")
    winget = shutil.which("winget")
    (ok if winget else warn)(f"winget：{winget or '找不到（請從 Microsoft Store 更新「應用程式安裝程式」）'}")
    v = sys.version_info
    ok(f"執行健檢的 Python：{v.major}.{v.minor}.{v.micro}（{sys.executable}）")
    good, msg = python_on_path_status()
    if good:
        ok(msg)
    else:
        bad("python", msg)
    good, msg = vcredist_status()
    if good:
        ok(msg)
    else:
        bad("vcredist", msg)
    good, msg = node_status()
    if good:
        ok(msg)
    else:
        bad("node", msg)
    rc, _ = run_capture(["git", "--version"], quiet=True) if shutil.which("git") else (1, "")
    info("git：已安裝" if rc == 0 else "git：未安裝（執行本系統不需要）")

    print("\n[5] 設定檔 .env")
    if not ENV_PATH.exists():
        bad("env", "AI_platform\\.env 不存在")
    else:
        ok("AI_platform\\.env 存在")
        if read_env_value("FERNET_MASTER_KEY"):
            ok("Master Key 已設定")
        else:
            bad("env", "FERNET_MASTER_KEY 還沒產生")
        url = read_env_value("DATABASE_URL")
        if not url or PLACEHOLDER_PASSWORD in url:
            bad("mysql", "DATABASE_URL 還是範例密碼（選單 5 會自動設定）")
        else:
            ok(f"DATABASE_URL：{mask_url(url)}")
        info(f"LLM_MODE={read_env_value('LLM_MODE') or 'mock'}")

    print("\n[6] MySQL")
    code = mysql_status_code()
    if code != 0:
        problems.append(("mysql", "MySQL 未就緒"))
    elif VENV_PY.exists() and ENV_PATH.exists():
        rc, _ = run_capture([VENV_PY, Path(__file__), "db-login"], cwd=BASE_DIR, quiet=True, timeout=60)
        if rc == 0:
            ok(f"帳號 {DB_USER} 可以登入 {ALL_DB_LABEL}")
        elif rc == 22:
            bad("mysql", f"帳號 {DB_USER} 無法用 .env 的密碼登入（密碼不符或資料庫不存在）")
        elif rc == 20:
            info("後端套件還沒裝，略過登入測試")

    print("\n[7] 後端 Python 環境")
    if not VENV_DIR.exists():
        bad("backend", ".venv 不存在")
    elif not venv_python_ok():
        bad("backend", ".venv 已損壞或 Python 版本不符")
    else:
        ok(".venv 可以正常執行")
        if deps_hash() != installed_deps_hash():
            bad("backend", "requirements.txt 或 constraints.txt 有變更，後端套件需要重新安裝")
        else:
            ok("後端套件與 requirements.txt、constraints.txt 一致")

    print("\n[8] 前端套件")
    if not (FRONTEND_DIR / "node_modules").is_dir():
        bad("frontend", "frontend\\node_modules 不存在")
    elif file_hash(PKG_FILE) != (FE_HASH_FILE.read_text().strip() if FE_HASH_FILE.exists() else ""):
        bad("frontend", "package.json 有變更，前端套件需要重新安裝")
    else:
        ok("前端套件與 package.json 一致")

    print("\n[9] 選用功能")
    print(">> 呼叫檔案：scripts\\check_tesseract.py")
    rc, out = run_capture([sys.executable, SCRIPTS_DIR / "check_tesseract.py"], cwd=BASE_DIR, quiet=True)
    print(out.rstrip())
    if "[OK]" not in out:
        problems.append(("tesseract", "Tesseract OCR 未就緒（選用）"))
    print(">> 呼叫檔案：scripts\\check_embedding.py")
    rc, out = run_capture([sys.executable, SCRIPTS_DIR / "check_embedding.py"], cwd=BASE_DIR, quiet=True)
    print(out.rstrip())
    if "模型已就緒" not in out:
        problems.append(("embedding", "Embedding 模型未下載（選用，長文件問答需要）"))

    print("\n[10] 連接埠")
    for port, label in PORTS:
        if port == DB_PORT:
            continue  # 已在 [6] 檢查
        owners = port_owners(port)
        names = "、".join(f"{n}（PID {p}）" for p, n in owners)
        if port in (8000, 5173):
            if owners:
                warn(f"{port} {label}：已被佔用 → {names}。若不是本系統正在執行，啟動會失敗")
                problems.append(("port", f"{port} 被佔用"))
            else:
                ok(f"{port} {label}：空著，可以啟動")
        else:
            if port == 1235:
                alive = local_http_ok("http://127.0.0.1:1235/v1/models")
            else:
                alive = port_open(port)
            info(f"{port} {label}：{'有程式在執行 ' + names if alive or owners else '沒有在執行（需要時再自行啟動）'}")

    print("\n[11] Windows 長路徑支援")
    if IS_WINDOWS:
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\FileSystem") as k:
                enabled = winreg.QueryValueEx(k, "LongPathsEnabled")[0] == 1
        except OSError:
            enabled = False
        (ok if enabled else warn)("已開啟" if enabled else "未開啟（選單 13 會開啟）")

    print("\n" + "=" * 62)
    if not problems:
        print("  健檢結果：全部就緒，可以執行 start.bat（或選單 S）啟動。")
    else:
        print(f"  健檢結果：有 {len(problems)} 個項目需要處理")
        seen = set()
        for key, msg in problems:
            hint = MENU_HINT.get(key, "")
            line = f"   - {msg}" + (f" → {hint}" if hint else "")
            if line not in seen:
                print(line)
                seen.add(line)
    print("=" * 62)
    return 0


# --------------------------------------------------------------------------- 換電腦：匯出（選單 E）與匯入（選單 I）

MOVE_DIR_NAME = "ai_platform_move"
MOVE_SQL = "ai_platform.sql"
MOVE_INFO = "move.json"
MOVE_ENV = ".env"
MOVE_README = "README.txt"
IMPORT_SOURCE_FILE = LOGS_DIR / "import_source.txt"
# 搬到新電腦後，舊電腦的絕對路徑多半不存在；不存在就清空（= 用預設位置）
ENV_PATH_KEYS = ("STORAGE_DIR", "EMBEDDING_DIR", "TESSERACT_CMD")
DB_URL_KEYS = ("DATABASE_URL", "TEST_DATABASE_URL")


def exe_name(name: str) -> str:
    return f"{name}.exe" if IS_WINDOWS else name


def mysql_client(name: str) -> Optional[Path]:
    """找 mysql.exe／mysqldump.exe：先用正在執行的 MySQL 服務那一版，再找 Program Files，最後找 PATH。"""
    exe = exe_name(name)
    services = sorted(mysql_services(), key=lambda s: str(s.get("State", "")).lower() != "running")
    for s in services:
        m = re.match(r'\s*"?([^"]*?mysqld(?:\.exe)?)"?(?:\s|$)', str(s.get("PathName", "")), re.IGNORECASE)
        if m:
            cand = Path(m.group(1)).parent / exe
            if cand.exists():
                return cand
    for basedir in mysql_server_dirs():
        cand = basedir / "bin" / exe
        if cand.exists():
            return cand
    found = shutil.which(exe)
    return Path(found) if found else None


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

    def __init__(self, user: str, password: str):
        value = option_file_value(password)
        if value is None:
            raise ValueError("密碼同時含有單引號與雙引號")
        self.text = (
            "[client]\n"
            f"user={user}\n"
            f"password={value}\n"
            f"host={DB_HOST}\n"
            f"port={DB_PORT}\n"
            "protocol=TCP\n"
        )
        self.path: Optional[Path] = None

    def __enter__(self) -> Path:
        fd, name = tempfile.mkstemp(prefix="aip_", suffix=".cnf")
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


def mysql_error_code(output: str) -> Optional[int]:
    m = re.search(r"ERROR (\d{4})", output or "")
    if m:
        return int(m.group(1))
    m = re.search(r"\((\d{4})\)", output or "")
    return int(m.group(1)) if m else None


def first_error_line(output: str) -> str:
    for line in (output or "").splitlines():
        if "ERROR" in line or "error" in line.lower():
            return line.strip()
    lines = [l.strip() for l in (output or "").splitlines() if l.strip()]
    return lines[-1] if lines else "沒有訊息"


def mysql_query(client: Path, cnf: Path, sql: str, database: Optional[str] = None):
    cmd = [client, f"--defaults-extra-file={cnf}", "--default-character-set=utf8mb4", "-N", "-B", "-e", sql]
    if database:
        cmd.append(database)
    return run_capture(cmd, quiet=True, timeout=300)


def parse_count_lines(output: str) -> dict:
    """解析「資料表<TAB>筆數」的輸出；其他行（警告訊息）忽略。"""
    counts = {}
    for line in (output or "").splitlines():
        m = re.fullmatch(r"\s*([A-Za-z0-9_]+)\t(\d+)\s*", line)
        if m:
            counts[m.group(1)] = int(m.group(2))
    return counts


def table_counts(client: Path, cnf: Path, database: str = DB_NAME) -> Optional[dict]:
    rc, out = mysql_query(
        client, cnf,
        "SELECT table_name FROM information_schema.tables "
        f"WHERE table_schema='{database}' AND table_type='BASE TABLE' ORDER BY table_name",
    )
    if rc != 0:
        return None
    names = [l.strip() for l in out.splitlines() if re.fullmatch(r"[A-Za-z0-9_]+", l.strip())]
    if not names:
        return {}
    sql = " UNION ALL ".join(f"SELECT '{n}', COUNT(*) FROM `{n}`" for n in names)
    rc, out = mysql_query(client, cnf, sql, database)
    if rc != 0:
        return None
    return parse_count_lines(out)


def mysql_version_text(client: Path, cnf: Path) -> str:
    rc, out = mysql_query(client, cnf, "SELECT VERSION()")
    lines = [l.strip() for l in out.splitlines() if re.match(r"\d+\.\d+", l.strip())]
    return lines[0] if rc == 0 and lines else ""


def ask_mysql_password(client: Path, user: str, why: str) -> Optional[str]:
    """詢問並驗證 MySQL 密碼（不顯示、不儲存）；三次都失敗回傳 None。"""
    print()
    print(f"   {why}")
    print("   密碼只用在這一次，不會顯示、不會寫進 log 或任何檔案。請不要貼給 AI。")
    for _ in range(3):
        pw = getpass.getpass(f"   請輸入 MySQL {user} 密碼（輸入時不會顯示）：")
        if option_file_value(pw) is None:
            fail("密碼同時含有單引號與雙引號，這個工具無法安全處理。請改用說明文件「手動搬移」的指令。")
            return None
        with TempClientCnf(user, pw) as cnf:
            rc, out = mysql_query(client, cnf, "SELECT 1")
        if rc == 0:
            ok(f"{user} 登入成功")
            return pw
        if mysql_error_code(out) == 1045:
            warn("密碼錯誤（Access denied）")
        else:
            warn(f"無法登入：{first_error_line(out)}")
    fail(f"無法以 {user} 登入。忘記 root 密碼可參考 MySQL 官方文件「Resetting the Root Password: Windows Systems」。")
    return None


def folder_stats(path: Path) -> tuple:
    files, size = 0, 0
    if path.is_dir():
        for p in path.rglob("*"):
            if p.is_file():
                files += 1
                try:
                    size += p.stat().st_size
                except OSError:
                    pass
    return files, size


def human_size(size: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


def configured_dir(key: str, default: Path, env_path: Path = ENV_PATH) -> Path:
    raw = read_env_value(key, env_path)
    if not raw:
        return default
    p = Path(raw)
    return p if p.is_absolute() else (BASE_DIR / p)


def copy_folder(src: Path, dst: Path, label: str) -> bool:
    files, size = folder_stats(src)
    print(f">> 複製{label}：{src} → {dst}（{files} 個檔案，{human_size(size)}）")
    try:
        shutil.copytree(src, dst, dirs_exist_ok=True)
    except (OSError, shutil.Error) as exc:
        fail(f"複製{label}失敗：{type(exc).__name__} {exc}")
        return False
    got, _ = folder_stats(dst)
    if got < files:
        fail(f"複製{label}後檔案數不符（來源 {files}，目的地 {got}）")
        return False
    ok(f"{label}已複製（{files} 個檔案）")
    return True


def default_export_dir() -> Path:
    if IS_WINDOWS and Path("D:\\").is_dir():
        return Path("D:\\") / MOVE_DIR_NAME
    desktop = Path.home() / "Desktop"
    return (desktop if desktop.is_dir() else Path.home()) / MOVE_DIR_NAME


def find_move_dirs() -> list:
    """找各磁碟根目錄（含隨身碟）與桌面上的 ai_platform_move。"""
    cands = []
    if IS_WINDOWS:
        for letter in "CDEFGHIJKLMNOPQRSTUVWXYZ":
            cands.append(Path(f"{letter}:\\") / MOVE_DIR_NAME)
    cands.append(Path.home() / "Desktop" / MOVE_DIR_NAME)
    cands.append(Path.home() / "Downloads" / MOVE_DIR_NAME)
    found = []
    for c in cands:
        try:
            if (c / MOVE_SQL).is_file():
                found.append(c)
        except OSError:
            continue
    return found


def ask_path(question: str, default: Optional[Path]) -> Optional[Path]:
    print(f"   {question}")
    if default:
        print(f"   直接按 Enter 使用：{default}")
    try:
        ans = input("   > ").strip().strip('"')
    except EOFError:
        ans = ""
    if not ans:
        return default
    return Path(ans)


def system_running_check() -> bool:
    """後端 8000 還在跑時提醒先關掉 start.bat；回傳 True = 可以繼續。"""
    if not port_open(8000):
        return True
    warn("系統好像還開著（127.0.0.1:8000 有回應）。搬資料時還在使用，新的資料可能沒搬到或被覆蓋。")
    return ask_yes_no("已經關閉 start.bat 的視窗（或確定現在沒人在用），要繼續嗎？", False)


def cmd_export() -> int:
    print("[匯出] 把這台電腦的資料庫、設定檔與上傳檔整理到一個資料夾，帶到新電腦用選單 I 匯入")
    if not system_running_check():
        return 1
    if mysql_status_code() != 0:
        fail("MySQL 沒有在 127.0.0.1:3306 執行，無法匯出。請先啟動 MySQL 服務（選單 5 會幫你啟動）。")
        return 1
    dump = mysql_client("mysqldump")
    client = mysql_client("mysql")
    if not dump or not client:
        fail("找不到 mysqldump.exe 或 mysql.exe（C:\\Program Files\\MySQL\\MySQL Server *\\bin）。")
        return 1
    info(f"mysqldump：{dump}")

    print()
    dest = ask_path("要把資料放在哪個資料夾？（可以直接打隨身碟路徑，例如 E:\\ai_platform_move）", default_export_dir())
    if dest is None:
        return 1
    if (dest / MOVE_SQL).exists():
        if not ask_yes_no(f"{dest} 裡已經有上次匯出的資料，要覆蓋嗎？", False):
            return 1
    try:
        dest.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        fail(f"無法建立資料夾 {dest}：{exc}")
        return 1

    pw = ask_mysql_password(
        client, "root",
        "匯出要用 MySQL 的 root 帳號：MySQL 26 的 mysqldump 會讀取系統的遮罩規則表，ai_platform 帳號沒有權限。",
    )
    if pw is None:
        return 1

    sql_path = dest / MOVE_SQL
    with TempClientCnf("root", pw) as cnf:
        version = mysql_version_text(client, cnf)
        counts = table_counts(client, cnf)
        if counts is None:
            fail(f"讀不到資料庫 {DB_NAME} 的資料表（資料庫不存在？）")
            return 1
        # 不加 --single-transaction：會要求 RELOAD 權限（錯誤 1227）；請先關閉系統再匯出
        cmd = [
            dump, f"--defaults-extra-file={cnf}",
            "--no-tablespaces", "--set-gtid-purged=OFF", "--default-character-set=utf8mb4",
            "--hex-blob", f"--result-file={sql_path}", DB_NAME,
        ]
        rc, out = run_capture(cmd, timeout=7200)
    if rc != 0:
        fail("mysqldump 匯出失敗（上方是最後輸出）")
        if "1227" in out:
            info("錯誤 1227 是權限不足，請確認上面輸入的是 root 密碼。")
        return 1
    try:
        with open(sql_path, "rb") as fh:
            fh.seek(max(0, sql_path.stat().st_size - 300))
            tail = fh.read()
    except OSError:
        tail = b""
    if b"Dump completed" not in tail:
        warn("匯出檔結尾沒有「Dump completed」，檔案可能不完整（磁碟空間不足？）")
    ok(f"資料庫已匯出：{sql_path}（{human_size(sql_path.stat().st_size)}）")
    info(f"MySQL 版本：{version or '未知'}；資料表 {len(counts)} 個")
    for name, n in sorted(counts.items()):
        info(f"  {name:<28} {n} 筆")

    has_env = ENV_PATH.exists()
    if has_env:
        shutil.copy2(ENV_PATH, dest / MOVE_ENV)
        ok("已複製設定檔 .env（含 Fernet Master Key，舊的 API Key 要靠它解密）")
    else:
        warn("找不到 AI_platform\\.env，沒有複製。新電腦會產生新的 Master Key，舊的 API Key 將無法解密。")

    storage_src = configured_dir("STORAGE_DIR", BASE_DIR / "storage")
    has_storage = False
    if storage_src.is_dir():
        if (dest / "storage").exists():
            remove_tree(dest / "storage")
        has_storage = copy_folder(storage_src, dest / "storage", "上傳檔與圖片（storage）")
        if not has_storage:
            return 1
    else:
        info(f"沒有上傳檔資料夾（{storage_src}），略過")

    has_models = False
    emb_src = configured_dir("EMBEDDING_DIR", BASE_DIR / "models" / "embedding")
    if emb_src.is_dir() and any(emb_src.iterdir()):
        _, size = folder_stats(emb_src)
        if ask_yes_no(f"要一起複製長文件問答的 Embedding 模型嗎？（{human_size(size)}；不複製的話新電腦可選 12 重新下載）", False):
            if (dest / "models").exists():
                remove_tree(dest / "models")
            has_models = copy_folder(emb_src, dest / "models" / "embedding", "Embedding 模型")

    meta = {
        "exported_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "mysql_version": version,
        "database": DB_NAME,
        "counts": counts,
        "env": has_env,
        "storage": has_storage,
        "models": has_models,
    }
    (dest / MOVE_INFO).write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    (dest / MOVE_README).write_text(
        "AI 平台搬家資料（setup.bat 選單 E 匯出）\r\n"
        "\r\n"
        "到新電腦：把整個資料夾複製過去（或直接插隨身碟），執行 setup.bat 選 I 匯入。\r\n"
        "\r\n"
        "注意：這個資料夾裡的 .env 含有 Fernet Master Key，等同 API Key 的鑰匙。\r\n"
        "新電腦確認可以正常使用後，請把這個資料夾刪除（隨身碟上的也要刪）。\r\n",
        encoding="utf-8",
    )
    print()
    print("=" * 62)
    ok(f"匯出完成：{dest}")
    info("下一步：")
    info(f"  1. 把整個 {dest} 資料夾複製到新電腦（隨身碟、外接硬碟或網路磁碟都可以）")
    info("  2. 新電腦的專案資料夾要有最新的 setup.bat 與 AI_platform\\scripts\\setup_tasks.py")
    info("  3. 新電腦執行 setup.bat，選 I（匯入）")
    warn("資料夾裡的 .env 含 Master Key，搬完確認沒問題後請刪除這個資料夾")
    info("生圖用的 sd-master-* 資料夾、LM Studio 不在這裡，需要的話另外複製或安裝")
    print("=" * 62)
    return 0


def resolve_import_source(path: Path) -> tuple:
    """使用者可以給資料夾（裡面有 ai_platform.sql）或直接給 .sql 檔；回傳 (資料夾或 None, sql 檔或 None)。"""
    if path.is_file() and path.suffix.lower() == ".sql":
        return None, path
    if path.is_dir() and (path / MOVE_SQL).is_file():
        return path, path / MOVE_SQL
    return None, None


def merge_env_for_import(old_env: Path, current_env: Path) -> list:
    """
    用舊電腦的 .env 取代目前的 .env，但：
    - 目前 .env 的資料庫連線若已設定好（不是範例密碼），保留目前的（新電腦的 ai_platform 密碼）
    - STORAGE_DIR／EMBEDDING_DIR／TESSERACT_CMD 是這台電腦不存在的絕對路徑時清空（改用預設位置）
    回傳說明訊息（不含任何密碼）。
    """
    notes = []
    keep = {}
    if current_env.exists():
        for key in DB_URL_KEYS:
            val = read_env_value(key, current_env)
            pw = parse_db_url(val).get("password", "")
            if val and pw and pw != PLACEHOLDER_PASSWORD:
                keep[key] = val
    shutil.copyfile(old_env, current_env)
    notes.append("已套用舊電腦的 .env（Master Key、模式與其他設定）")
    if keep:
        set_env_values(keep, current_env)
        notes.append("資料庫連線保留這台電腦已設定好的帳號密碼")
    else:
        notes.append("資料庫連線沿用舊電腦的設定（接著建立資料庫時會用同一組密碼）")
    cleared = {}
    for key in ENV_PATH_KEYS:
        val = read_env_value(key, current_env)
        if val and Path(val).is_absolute() and not Path(val).exists():
            cleared[key] = ""
            notes.append(f"{key} 指向這台電腦不存在的路徑（{val}），已清空改用預設位置")
    if cleared:
        set_env_values(cleared, current_env)
    return notes


def cmd_import_prepare() -> int:
    print("[匯入 1/3] 選擇舊電腦匯出的資料、套用設定檔")
    if not system_running_check():
        return 1
    found = find_move_dirs()
    if found:
        for f in found:
            info(f"找到匯出資料：{f}")
    else:
        info("沒有在各磁碟根目錄或桌面找到 ai_platform_move 資料夾，請輸入位置。")
    src = ask_path("舊電腦匯出的資料夾在哪裡？（也可以直接輸入 .sql 檔的完整路徑）", found[0] if found else None)
    if src is None:
        fail("沒有指定資料夾")
        return 1
    folder, sql = resolve_import_source(src)
    if sql is None:
        fail(f"{src} 不是匯出資料夾（裡面要有 {MOVE_SQL}），也不是 .sql 檔")
        return 1
    ok(f"資料庫匯出檔：{sql}（{human_size(sql.stat().st_size)}）")

    old_env = folder / MOVE_ENV if folder else None
    if old_env and old_env.is_file():
        if ENV_PATH.exists():
            backup = ENV_PATH.with_name(f".env.bak-{datetime.datetime.now():%Y%m%d-%H%M%S}")
            shutil.copy2(ENV_PATH, backup)
            info(f"這台電腦原本的 .env 已備份為：{backup.name}")
        for note in merge_env_for_import(old_env, ENV_PATH):
            ok(note)
    else:
        warn("匯出資料裡沒有 .env：舊電腦存的 API Key 需要舊的 FERNET_MASTER_KEY 才能解密。")
        info("請把舊電腦 AI_platform\\.env 的 FERNET_MASTER_KEY 那一行複製到這台電腦的 .env，")
        info("否則匯入後要到「金鑰管理」把 API Key 重新輸入一次。")
        if not ask_yes_no("先不管金鑰，繼續匯入嗎？", False):
            return 1

    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    IMPORT_SOURCE_FILE.write_text(str(sql), encoding="utf-8")
    info("接下來確認 MySQL、資料庫與帳號（等同選單 5），然後匯入資料")
    return 0


def cmd_import_data() -> int:
    print("[匯入 3/3] 把舊電腦的資料庫匯入、複製上傳檔")
    try:
        sql = Path(IMPORT_SOURCE_FILE.read_text(encoding="utf-8").strip())
    except OSError:
        fail("不知道要匯入哪個檔案，請從 setup.bat 選單 I 重新開始")
        return 1
    if not sql.is_file():
        fail(f"找不到匯出檔：{sql}")
        return 1
    folder = sql.parent if sql.name == MOVE_SQL else None
    meta = {}
    if folder and (folder / MOVE_INFO).is_file():
        try:
            meta = json.loads((folder / MOVE_INFO).read_text(encoding="utf-8"))
        except ValueError:
            meta = {}

    client = mysql_client("mysql")
    if not client:
        fail("找不到 mysql.exe（C:\\Program Files\\MySQL\\MySQL Server *\\bin）")
        return 1
    db = parse_db_url(read_env_value("DATABASE_URL"))
    user, pw = db.get("user") or DB_USER, db.get("password", "")
    if not pw or pw == PLACEHOLDER_PASSWORD:
        fail(".env 的 DATABASE_URL 還沒設定好，請先執行選單 5")
        return 1

    with TempClientCnf(user, pw) as cnf:
        new_version = mysql_version_text(client, cnf)
        old_version = str(meta.get("mysql_version", ""))
        if old_version and new_version:
            info(f"舊電腦 MySQL {old_version} → 這台 MySQL {new_version}")
            if parse_version(new_version)[:2] < parse_version(old_version)[:2]:
                warn("這台的 MySQL 版本比舊電腦舊，若匯入出現語法或定序（collation）錯誤，請在這台安裝與舊電腦相同或更新的版本。")

        before = table_counts(client, cnf)
        if before is None:
            fail(f"用 .env 的帳號 {user} 讀不到資料庫 {DB_NAME}，請先執行選單 5")
            return 1
        existing = sum(n for t, n in before.items() if t != "alembic_version")
        if existing:
            warn(f"這台電腦的資料庫 {DB_NAME} 已經有 {existing} 筆資料，匯入會用舊電腦的資料整個取代。")
            if not ask_yes_no("確定要取代嗎？", False):
                return 1
        if before:
            # 先清空：匯出檔沒有的資料表（例如較新版本才有的）留著會讓之後的遷移失敗
            names = ", ".join(f"`{t}`" for t in sorted(before))
            print(f">> 執行 SQL：DROP TABLE（清空 {DB_NAME} 的 {len(before)} 個資料表，準備匯入）")
            rc, out = mysql_query(client, cnf, f"SET FOREIGN_KEY_CHECKS=0; DROP TABLE IF EXISTS {names}; SET FOREIGN_KEY_CHECKS=1;", DB_NAME)
            if rc != 0:
                fail(f"清空資料表失敗：{first_error_line(out)}")
                return 1

        rc, out = import_sql(client, cnf, sql)
    if rc != 0:
        code = mysql_error_code(out)
        if code in (1044, 1142, 1227, 1370):
            warn(f"帳號 {user} 權限不足（錯誤 {code}），改用 root 再試一次。")
            root_pw = ask_mysql_password(client, "root", "匯入需要較高權限，請輸入這台電腦的 MySQL root 密碼。")
            if root_pw is None:
                return 1
            with TempClientCnf("root", root_pw) as cnf:
                rc, out = import_sql(client, cnf, sql)
        if rc != 0:
            fail(f"匯入失敗：{first_error_line(out)}")
            if mysql_error_code(out) == 1273:
                info("錯誤 1273 是這台 MySQL 不認得舊電腦的定序，請安裝與舊電腦相同或更新版本的 MySQL。")
            return 1
    ok("資料庫匯入完成")

    with TempClientCnf(user, pw) as cnf:
        after = table_counts(client, cnf) or {}
    expected = meta.get("counts") or {}
    mismatch = 0
    for name in sorted(set(after) | set(expected)):
        got = after.get(name)
        want = expected.get(name)
        if want is None:
            info(f"  {name:<28} {got} 筆")
        elif got == want:
            info(f"  {name:<28} {got} 筆（與舊電腦相同）")
        else:
            mismatch += 1
            warn(f"  {name:<28} {got} 筆，舊電腦是 {want} 筆")
    if mismatch:
        fail("有資料表的筆數和舊電腦不一樣，請把上面的訊息回報")
        return 1
    if expected:
        ok("每個資料表的筆數都與舊電腦相同")

    if folder and (folder / "storage").is_dir():
        target = configured_dir("STORAGE_DIR", BASE_DIR / "storage")
        if not copy_folder(folder / "storage", target, "上傳檔與圖片（storage）"):
            return 1
    elif folder:
        info("匯出資料裡沒有 storage 資料夾（舊電腦沒有上傳檔），略過")
    else:
        warn("只匯入了 .sql：請記得把舊電腦的 AI_platform\\storage 整個複製過來，否則舊的 PDF 與圖片打不開")

    if folder and (folder / "models" / "embedding").is_dir():
        target = configured_dir("EMBEDDING_DIR", BASE_DIR / "models" / "embedding")
        if target.is_dir() and any(target.iterdir()):
            info(f"這台已經有 Embedding 模型（{target}），不覆蓋")
        else:
            copy_folder(folder / "models" / "embedding", target, "Embedding 模型")
    return 0


def import_sql(client: Path, cnf: Path, sql: Path):
    cmd = [client, f"--defaults-extra-file={cnf}", "--default-character-set=utf8mb4", DB_NAME]
    show_cmd(cmd + ["<", sql])
    info(f"匯入中（{human_size(sql.stat().st_size)}，資料多時要幾分鐘）...")
    try:
        with open(sql, "rb") as fh:
            proc = subprocess.run(
                [str(c) for c in cmd], stdin=fh, capture_output=True, timeout=7200, creationflags=NO_WINDOW,
            )
    except FileNotFoundError:
        return 127, f"找不到程式：{client}"
    except subprocess.TimeoutExpired:
        return 124, "逾時（2 小時）"
    out = (proc.stdout + proc.stderr).decode("utf-8", errors="replace")
    if proc.returncode != 0:
        for line in out.strip().splitlines()[-15:]:
            print(f"   | {line}")
    return proc.returncode, out


GUIDE = "docs\\guides\\setup-windows.md"
GUIDE_SECTION = {
    "env": "選單 6",
    "backend": "選單 7",
    "frontend": "選單 8",
    "mysql": "選單 5",
    "migrate": "選單 9",
    "tesseract": "選單 11",
    "repair": "選單 R",
    "export": "選單 E",
    "import-prepare": "選單 I",
    "import-data": "選單 I",
}


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    rc = _dispatch(argv)
    command = argv[0] if argv else ""
    if rc not in (0, None) and command in GUIDE_SECTION:
        print(f"   → 常見問題與解法：{GUIDE}「{GUIDE_SECTION[command]}」一節（setup.bat 選單 H 可直接打開）")
    return rc


def _dispatch(argv=None) -> int:
    parser = argparse.ArgumentParser(description="AI 平台一鍵安裝工具（由 setup.bat 呼叫）")
    parser.add_argument("command")
    parser.add_argument("target", nargs="?")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)
    os.chdir(BASE_DIR)
    if args.command not in ("need", "mysql-status", "db-login"):
        start_log(f"{args.command} {args.target or ''}".strip())
    cmd = args.command
    if cmd == "need":
        return cmd_need(args.target or "")
    if cmd == "mysql-status":
        return mysql_status_code()
    if cmd == "python-path":
        return cmd_python_path()
    if cmd == "longpaths":
        return cmd_longpaths()
    if cmd == "env":
        return cmd_env()
    if cmd == "backend":
        return cmd_backend(args.force)
    if cmd == "frontend":
        return cmd_frontend(args.force)
    if cmd == "mysql":
        return cmd_mysql()
    if cmd == "migrate":
        return cmd_migrate()
    if cmd == "tesseract":
        return cmd_tesseract()
    if cmd == "repair":
        return cmd_repair()
    if cmd == "check":
        return cmd_check()
    if cmd == "db-login":
        return cmd_db_login()
    if cmd == "export":
        return cmd_export()
    if cmd == "import-prepare":
        return cmd_import_prepare()
    if cmd == "import-data":
        return cmd_import_data()
    print(f"未知的子指令：{cmd}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
