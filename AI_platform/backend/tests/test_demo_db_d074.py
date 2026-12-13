"""
D-074：模擬模式（start.bat）改用示範資料庫，不讀寫正式庫（只測純函式與原始碼順序，不連 MySQL、不連網路）

T-74-01 示範資料庫連線字串：只把資料庫名稱換成 ai_platform_demo，帳號、密碼、主機、參數不變
T-74-02 .env 有 DEMO_DATABASE_URL 時直接使用
T-74-03 模擬模式：DATABASE_URL 與 STORAGE_DIR 換成示範用的，並建立 demo 附件資料夾
T-74-04 示範資料庫和正式庫是同一個（或沒有設定）時拒絕啟動，DATABASE_URL 不變
T-74-05 模式判斷：--live／--mock 優先，否則看 LLM_MODE，預設 mock
T-74-06 啟動器在資料庫檢查與遷移「之前」就換成示範資料庫，而且只有模擬模式才換
T-74-07 setup_tasks 建立並授權三個資料庫（含 ai_platform_demo），登入檢查也包含示範資料庫，並寫入 DEMO_DATABASE_URL
"""
import argparse
import importlib
from pathlib import Path

import pytest

TESTS_DIR = Path(__file__).resolve().parent
BACKEND_DIR = TESTS_DIR.parent
APP_DIR = BACKEND_DIR.parent
SCRIPTS_DIR = APP_DIR / "scripts"

REAL_URL = "mysql+aiomysql://ai_platform:Abc123xyz@127.0.0.1:3306/ai_platform?charset=utf8mb4"
DEMO_URL = "mysql+aiomysql://ai_platform:Abc123xyz@127.0.0.1:3306/ai_platform_demo?charset=utf8mb4"


@pytest.fixture
def launcher(monkeypatch, tmp_path):
    # launcher.py 匯入時會 os.chdir 到 AI_platform；monkeypatch.chdir 會在測試結束時還原工作目錄
    monkeypatch.chdir(tmp_path)
    monkeypatch.syspath_prepend(str(SCRIPTS_DIR))
    return importlib.import_module("launcher")


@pytest.fixture
def tasks(monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS_DIR))
    return importlib.import_module("setup_tasks")


def _no_env_file(monkeypatch, launcher, values=None):
    values = values or {}
    monkeypatch.setattr(launcher, "read_env_value", lambda name: values.get(name, ""))


# T-74-01
def test_t74_01_demo_url_only_changes_db_name(launcher):
    assert launcher.demo_database_url(REAL_URL) == DEMO_URL
    assert launcher.db_name_of(DEMO_URL) == "ai_platform_demo"
    assert launcher.demo_database_url("") == ""


# T-74-02
def test_t74_02_explicit_demo_url_wins(launcher):
    custom = "mysql+aiomysql://u:p@127.0.0.1:3306/my_demo?charset=utf8mb4"
    assert launcher.demo_database_url(REAL_URL, custom) == custom


# T-74-03
def test_t74_03_mock_switches_db_and_storage(launcher, monkeypatch, tmp_path):
    real_storage = tmp_path / "storage"
    monkeypatch.setenv("DATABASE_URL", REAL_URL)
    monkeypatch.setenv("STORAGE_DIR", str(real_storage))
    monkeypatch.delenv("DEMO_DATABASE_URL", raising=False)
    monkeypatch.setattr(launcher, "STORAGE_DIR", real_storage)
    _no_env_file(monkeypatch, launcher)

    assert launcher.use_demo_database() is True
    import os
    assert os.environ["DATABASE_URL"] == DEMO_URL
    demo_dir = (real_storage / "demo").resolve()
    assert Path(os.environ["STORAGE_DIR"]) == demo_dir
    assert (demo_dir / "uploads").is_dir() and (demo_dir / "images").is_dir()
    # 正式附件資料夾底下除了 demo 之外什麼都沒建立
    assert [p.name for p in real_storage.iterdir()] == ["demo"]


# T-74-04
@pytest.mark.parametrize("demo", [REAL_URL, "mysql+aiomysql://u:p@127.0.0.1:3306/?charset=utf8mb4"])
def test_t74_04_refuses_same_or_empty_db(launcher, monkeypatch, tmp_path, demo):
    monkeypatch.setenv("DATABASE_URL", REAL_URL)
    monkeypatch.setenv("DEMO_DATABASE_URL", demo)
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path / "storage"))
    monkeypatch.setattr(launcher, "STORAGE_DIR", tmp_path / "storage")
    _no_env_file(monkeypatch, launcher)

    assert launcher.use_demo_database() is False
    import os
    assert os.environ["DATABASE_URL"] == REAL_URL
    assert not (tmp_path / "storage" / "demo").exists()


# T-74-05
def test_t74_05_resolve_mode(launcher, monkeypatch):
    ns = lambda live=False, mock=False: argparse.Namespace(live=live, mock=mock)  # noqa: E731
    monkeypatch.setenv("LLM_MODE", "live")
    assert launcher.resolve_mode(ns(mock=True)) == "mock"
    assert launcher.resolve_mode(ns(live=True)) == "live"
    assert launcher.resolve_mode(ns()) == "live"
    monkeypatch.delenv("LLM_MODE")
    monkeypatch.setattr(launcher, "read_env_llm_mode", lambda: "mock")
    assert launcher.resolve_mode(ns()) == "mock"


# T-74-06
def test_t74_06_switch_happens_before_db_check_and_migration():
    src = (SCRIPTS_DIR / "launcher.py").read_text(encoding="utf-8")
    main_src = src[src.index("def main():"):]
    switch = main_src.index("use_demo_database()")
    assert main_src.index('if run_mode == "mock":') < switch
    assert switch < main_src.index("scripts\\\\check_db.py\"])")
    assert switch < main_src.index("scripts\\\\migrate_db.py\"])")
    assert switch < main_src.index("be_proc = subprocess.Popen(")
    # 後端的環境變數是在切換之後才從 os.environ 複製
    assert switch < main_src.index("env_overrides = os.environ.copy()")


class _FakeCursor:
    def __init__(self):
        self.sql = []

    def execute(self, sql, params=None):
        self.sql.append(sql)


class _FakeConn:
    def __init__(self):
        self.cur = _FakeCursor()

    def cursor(self):
        return self.cur


# T-74-07
def test_t74_07_setup_creates_demo_db(tasks, monkeypatch):
    assert tasks.DEMO_DB_NAME == "ai_platform_demo"
    assert tasks.ALL_DB_NAMES == ("ai_platform", "ai_platform_test", "ai_platform_demo")

    conn = _FakeConn()
    assert tasks.setup_database(object(), conn, "Abc123xyz") is True
    joined = "\n".join(conn.cur.sql)
    assert "CREATE DATABASE IF NOT EXISTS `ai_platform_demo`" in joined
    for host in ("localhost", "127.0.0.1"):
        assert f"GRANT ALL PRIVILEGES ON `ai_platform_demo`.* TO 'ai_platform'@'{host}'" in joined

    tried = []

    class _C:
        def close(self):
            pass

    def fake_connect(pymysql, user, password, db=None):
        tried.append(db)
        if db == "ai_platform_demo":
            raise RuntimeError("Unknown database")
        return _C()

    monkeypatch.setattr(tasks, "_connect", fake_connect)
    # 示範資料庫還沒建立時視為「還不能用」，選單 5 會改用 root 補建
    assert tasks.app_user_works(object(), "Abc123xyz") is False
    assert "ai_platform_demo" in tried

    src = (SCRIPTS_DIR / "setup_tasks.py").read_text(encoding="utf-8")
    assert '"DEMO_DATABASE_URL": build_db_url(DB_USER, app_pw, DEMO_DB_NAME)' in src
