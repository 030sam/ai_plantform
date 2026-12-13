"""
D-071：新電腦安裝流程的風險修正（只測純函式與檔案內容，不安裝套件、不跑 npm、不連網路）

T-71-01 constraints.txt 只有 ASCII，每一行都是「套件==版本」，沒有重複
T-71-02 requirements.txt 的每個套件在 constraints.txt 都有鎖定版本，而且版本在 requirements 的範圍內
T-71-03 launcher.py 與 setup_tasks.py 的套件雜湊算法相同；改 constraints.txt 會變；沒有 constraints.txt 時等於 requirements.txt 的雜湊
T-71-04 pip 安裝指令有 constraints.txt 時加 -c，沒有時不加
T-71-05 啟動器在安裝套件「之前」就釋放 8000／5173（關掉本專案殘留的前後端）
T-71-06 setup 安裝前端時系統還開著：先詢問，使用者不繼續就不跑 npm
T-71-07 系統沒開著時不詢問
T-71-08 Office 暫存檔（~$ 開頭）不打包；一般 .docx 照常打包
T-71-09 打包寫到一半失敗時，刪掉不完整的 zip
T-71-10 兩個 .gitignore 都擋 ~$*
T-71-11 後端設定只讀 AI_platform/.env（絕對路徑），不再讀上一層、上兩層資料夾的 .env
"""
import importlib
import re
from pathlib import Path

import pytest
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

TESTS_DIR = Path(__file__).resolve().parent
BACKEND_DIR = TESTS_DIR.parent
APP_DIR = BACKEND_DIR.parent
ROOT_DIR = APP_DIR.parent
SCRIPTS_DIR = APP_DIR / "scripts"
REQ_FILE = BACKEND_DIR / "requirements.txt"
CONSTRAINTS_FILE = BACKEND_DIR / "constraints.txt"


def _pins() -> dict:
    pins = {}
    for raw in CONSTRAINTS_FILE.read_text(encoding="ascii").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        name, version = line.split("==", 1)
        pins[canonicalize_name(name)] = version
    return pins


@pytest.fixture
def tasks(monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS_DIR))
    return importlib.import_module("setup_tasks")


@pytest.fixture
def launcher(monkeypatch, tmp_path):
    # launcher.py 匯入時會 os.chdir 到 AI_platform；monkeypatch.chdir 會在測試結束時還原工作目錄
    monkeypatch.chdir(tmp_path)
    monkeypatch.syspath_prepend(str(SCRIPTS_DIR))
    return importlib.import_module("launcher")


@pytest.fixture
def pack(monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS_DIR))
    return importlib.import_module("pack_code")


# T-71-01
def test_t71_01_constraints_format():
    data = CONSTRAINTS_FILE.read_bytes()
    assert all(b < 128 for b in data), "constraints.txt 必須只有 ASCII（pip 在 cp950 環境讀檔）"
    seen = set()
    for raw in data.decode("ascii").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        assert re.fullmatch(r"[A-Za-z0-9._-]+==[A-Za-z0-9.+!-]+", line), line
        name = canonicalize_name(line.split("==", 1)[0])
        assert name not in seen, f"重複：{line}"
        seen.add(name)
    assert len(seen) > 50


# T-71-02
def test_t71_02_every_requirement_pinned_within_range():
    pins = _pins()
    checked = 0
    for raw in REQ_FILE.read_text(encoding="ascii").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        req = Requirement(line)
        name = canonicalize_name(req.name)
        assert name in pins, f"{req.name} 沒有在 constraints.txt 鎖定版本"
        assert req.specifier.contains(pins[name], prereleases=True), (
            f"{req.name}：constraints.txt 鎖的 {pins[name]} 不在 requirements.txt 的範圍 {req.specifier} 內"
        )
        checked += 1
    assert checked >= 20


# T-71-03
def test_t71_03_deps_hash_same_in_launcher_and_setup(launcher, tasks, tmp_path):
    req = tmp_path / "requirements.txt"
    con = tmp_path / "constraints.txt"
    req.write_text("fastapi>=0.115\n", encoding="ascii")
    con.write_text("fastapi==0.115.14\n", encoding="ascii")
    h1 = launcher.deps_hash(req, con)
    assert h1 == tasks.deps_hash(req, con)
    assert h1 != tasks.file_hash(req)

    con.write_text("fastapi==0.115.13\n", encoding="ascii")
    h2 = launcher.deps_hash(req, con)
    assert h2 != h1
    assert h2 == tasks.deps_hash(req, con)

    con.unlink()
    assert launcher.deps_hash(req, con) == tasks.file_hash(req) == tasks.deps_hash(req, con)


def test_t71_03b_real_files_use_constraints(launcher, tasks):
    assert launcher.CONSTRAINTS_FILE == CONSTRAINTS_FILE
    assert tasks.CONSTRAINTS_FILE == CONSTRAINTS_FILE
    assert launcher.deps_hash() == tasks.deps_hash()


# T-71-04
def test_t71_04_pip_install_cmd(launcher, tmp_path):
    req = tmp_path / "requirements.txt"
    con = tmp_path / "constraints.txt"
    req.write_text("x\n", encoding="ascii")
    assert launcher.pip_install_cmd("pip.exe", req, con) == ["pip.exe", "install", "-r", str(req)]
    con.write_text("x==1\n", encoding="ascii")
    assert launcher.pip_install_cmd("pip.exe", req, con) == ["pip.exe", "install", "-r", str(req), "-c", str(con)]


# T-71-05
def test_t71_05_ports_released_before_installing():
    src = (SCRIPTS_DIR / "launcher.py").read_text(encoding="utf-8")
    main_src = src[src.index("def main():"):]
    first_release = main_src.index("release_port(8000)")
    assert first_release < main_src.index("pip_install_cmd(")
    assert first_release < main_src.index('"npm.cmd", "ci"')


# T-71-06
def test_t71_06_frontend_install_asks_when_system_running(tasks, monkeypatch):
    monkeypatch.setattr(tasks, "node_status", lambda: (True, "Node.js v24、npm 11"))
    monkeypatch.setattr(tasks, "system_busy_ports", lambda: [5173])
    asked = []
    monkeypatch.setattr(tasks, "ask_yes_no", lambda q, default=True: asked.append(q) or False)

    def no_npm(*_a, **_k):
        raise AssertionError("系統還開著、使用者沒有同意時不能跑 npm")

    monkeypatch.setattr(tasks, "run_live", no_npm)
    assert tasks.cmd_frontend(force=True) == 1
    assert asked


# T-71-07
def test_t71_07_no_question_when_system_closed(tasks, monkeypatch):
    monkeypatch.setattr(tasks, "port_open", lambda port, *a, **k: False)

    def no_ask(*_a, **_k):
        raise AssertionError("系統沒開著時不該詢問")

    monkeypatch.setattr(tasks, "ask_yes_no", no_ask)
    assert tasks.system_busy_ports() == []
    assert tasks.install_running_check("安裝前端套件") is True


# T-71-08
@pytest.mark.parametrize("path, blocked", [
    ("期末報告/~$報告_本機多模型AI對話平台.docx", True),
    ("~$notes.xlsx", True),
    ("期末報告/期末報告_本機多模型AI對話平台.docx", False),
    ("docs/guides/setup-windows.md", False),
])
def test_t71_08_office_lock_files_not_packed(pack, path, blocked):
    assert pack.is_sensitive(path) is blocked


# T-71-09
def test_t71_09_partial_zip_removed_on_error(pack, tmp_path, monkeypatch, capsys):
    root = tmp_path / "proj"
    (root / ".git").mkdir(parents=True)
    out_dir = tmp_path / "out"
    monkeypatch.setattr(pack, "ROOT", root)
    monkeypatch.setattr(pack, "find_git", lambda: "git")
    monkeypatch.setattr(pack, "git_list", lambda git, r, *args: [] if "--others" in args else ["a.py"])
    monkeypatch.setattr(pack, "git_lines", lambda git, r, *args: [])

    def broken_zip(_root, _files, out):
        out.write_bytes(b"PK partial")
        raise PermissionError("檔案正被其他程式開著")

    monkeypatch.setattr(pack, "build_zip", broken_zip)
    rc = pack.main(["--out-dir", str(out_dir)])
    assert rc == 1
    assert list(out_dir.glob("*.zip")) == []
    assert "不完整的壓縮檔" in capsys.readouterr().out


def test_t71_09b_git_missing_message_has_install_command(pack, monkeypatch, capsys):
    monkeypatch.setattr(pack, "find_git", lambda: None)
    assert pack.main([]) == 1
    out = capsys.readouterr().out
    assert "winget install --id Git.Git" in out
    assert "setup.bat" not in out  # setup.bat 沒有安裝 Git 的選項


# T-71-10
@pytest.mark.parametrize("gitignore", [ROOT_DIR / ".gitignore", APP_DIR / ".gitignore"])
def test_t71_10_gitignore_blocks_office_lock_files(gitignore):
    lines = [l.strip() for l in gitignore.read_text(encoding="utf-8").splitlines()]
    assert "~$*" in lines, gitignore


# T-71-11
def test_t71_11_settings_read_only_app_env_file():
    from app.core.config import APP_ENV_FILE, Settings

    env_file = Settings.model_config["env_file"]
    assert Path(env_file) == APP_ENV_FILE
    assert APP_ENV_FILE.is_absolute()
    assert APP_ENV_FILE == APP_DIR / ".env"
