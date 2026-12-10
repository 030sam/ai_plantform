"""
D-058：一鍵安裝 setup.bat 的輔助腳本（scripts/setup_tasks.py）

只測不碰外部環境的純函式：.env 讀寫、連線字串、密碼規則、版本判斷、MySQL 握手偵測（本機臨時 socket）。
不安裝軟體、不連 MySQL、不呼叫 winget。
"""
import importlib
import socket
import threading

import pytest
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
SCRIPTS_DIR = TESTS_DIR.parent.parent / "scripts"


@pytest.fixture
def tasks(monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS_DIR))
    return importlib.import_module("setup_tasks")


def test_set_env_values_replaces_and_appends(tasks, tmp_path):
    env = tmp_path / ".env"
    env.write_text(
        "# 註解 DATABASE_URL=不要改\nLLM_MODE=mock\nDATABASE_URL=old\nFERNET_MASTER_KEY=abc\n",
        encoding="utf-8",
    )
    tasks.set_env_values({"DATABASE_URL": "new", "TESSERACT_CMD": r"D:\t\tesseract.exe"}, env)
    text = env.read_text(encoding="utf-8")
    assert "# 註解 DATABASE_URL=不要改" in text
    assert "DATABASE_URL=new" in text
    assert "DATABASE_URL=old" not in text
    assert "FERNET_MASTER_KEY=abc" in text
    assert text.rstrip().endswith(r"TESSERACT_CMD=D:\t\tesseract.exe")
    assert tasks.read_env_value("DATABASE_URL", env) == "new"


def test_read_env_value_handles_bom_and_quotes(tasks, tmp_path):
    env = tmp_path / ".env"
    env.write_bytes("\ufeffLLM_MODE='live'\nOCR_LANGS = \"chi_tra+eng\"\n".encode("utf-8"))
    assert tasks.read_env_value("LLM_MODE", env) == "live"
    assert tasks.read_env_value("OCR_LANGS", env) == "chi_tra+eng"
    assert tasks.read_env_value("MISSING", env) == ""


def test_db_url_round_trip_and_mask(tasks):
    url = tasks.build_db_url("ai_platform", "Abc123xyz789", "ai_platform")
    assert url == "mysql+aiomysql://ai_platform:Abc123xyz789@127.0.0.1:3306/ai_platform?charset=utf8mb4"
    parsed = tasks.parse_db_url(url)
    assert parsed["user"] == "ai_platform"
    assert parsed["password"] == "Abc123xyz789"
    assert parsed["port"] == 3306
    assert parsed["db"] == "ai_platform"
    masked = tasks.mask_url(url)
    assert "Abc123xyz789" not in masked
    assert "ai_platform:****@127.0.0.1" in masked


def test_password_rules(tasks):
    assert not tasks.is_safe_password("your_db_password")
    assert not tasks.is_safe_password("short1")
    assert not tasks.is_safe_password("has@symbol123")
    assert tasks.is_safe_password("OnlyLetters123")
    for _ in range(20):
        pw = tasks.generate_password()
        assert len(pw) == 24
        assert tasks.is_safe_password(pw)


def test_version_helpers(tasks):
    assert tasks.parse_version("v20.11.1") == (20, 11, 1)
    assert tasks.parse_version("MySQL Server 8.4") == (8, 4)
    assert tasks.parse_version("") == ()
    assert tasks.python_version_ok((3, 10))
    assert tasks.python_version_ok((3, 13, 1))
    assert not tasks.python_version_ok((3, 9))
    assert not tasks.python_version_ok((3, 14))


def test_service_defaults_file(tasks):
    path_name = '"C:\\Program Files\\MySQL\\MySQL Server 8.4\\bin\\mysqld.exe" --defaults-file="C:\\ProgramData\\MySQL\\MySQL Server 8.4\\my.ini" MySQL84'
    assert tasks.service_defaults_file(path_name) == Path("C:\\ProgramData\\MySQL\\MySQL Server 8.4\\my.ini")
    assert tasks.service_defaults_file("C:\\mysql\\bin\\mysqld.exe MySQL") is None


def _serve_once(payload: bytes):
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]

    def run():
        conn, _ = srv.accept()
        if payload:
            conn.sendall(payload)
        conn.close()
        srv.close()

    threading.Thread(target=run, daemon=True).start()
    return port


def test_probe_mysql_detects_handshake(tasks):
    # 3 位元組長度 + 序號 0 + 協定版本 10 + 版本字串
    port = _serve_once(b"\x4a\x00\x00\x00\x0a8.4.0\x00" + b"\x00" * 20)
    assert tasks.probe_mysql(port) == "mysql"


def test_probe_mysql_other_program(tasks):
    port = _serve_once(b"HTTP/1.1 400 Bad Request\r\n\r\n")
    assert tasks.probe_mysql(port) == "other"


def test_probe_mysql_nothing_listening(tasks):
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    assert tasks.probe_mysql(port) == "none"


def test_probe_mysql_connect_timeout_means_nothing_listening(tasks, monkeypatch):
    # Windows 連到沒人在聽的本機連接埠會先重試約 2 秒；連線逾時要當成「沒有程式」，不是「被佔用」
    def fake_connect(*_args, **_kwargs):
        raise socket.timeout("timed out")

    monkeypatch.setattr(tasks.socket, "create_connection", fake_connect)
    assert tasks.probe_mysql(3306) == "none"


# ---------------------------------------------------------------- 換電腦：匯出／匯入（選單 E、I）


def test_option_file_value_quotes_and_escapes(tasks):
    assert tasks.option_file_value("abc123") == '"abc123"'
    assert tasks.option_file_value("a#b") == '"a#b"'
    assert tasks.option_file_value("a\\b") == '"a\\\\b"'
    assert tasks.option_file_value('a"b') == "'a\"b'"
    assert tasks.option_file_value("a'b\"c") is None


def test_temp_client_cnf_is_deleted_after_use(tasks):
    with tasks.TempClientCnf("root", "secret#1") as cnf:
        text = cnf.read_text(encoding="utf-8")
        assert text.startswith("[client]\n")
        assert 'password="secret#1"' in text
        assert "protocol=TCP" in text
    assert not cnf.exists()


def test_parse_count_lines_ignores_warnings(tasks):
    out = "mysql: [Warning] something\nconversations\t12\nmessages\t340\nalembic_version\t1\n"
    assert tasks.parse_count_lines(out) == {"conversations": 12, "messages": 340, "alembic_version": 1}


def test_mysql_error_code(tasks):
    assert tasks.mysql_error_code("ERROR 1045 (28000): Access denied for user 'root'@'localhost'") == 1045
    assert tasks.mysql_error_code("mysqldump: Got error ... (1227)") == 1227
    assert tasks.mysql_error_code("all good") is None


def test_resolve_import_source(tasks, tmp_path):
    folder = tmp_path / "ai_platform_move"
    folder.mkdir()
    assert tasks.resolve_import_source(folder) == (None, None)
    sql = folder / "ai_platform.sql"
    sql.write_text("-- dump", encoding="utf-8")
    assert tasks.resolve_import_source(folder) == (folder, sql)
    loose = tmp_path / "old.sql"
    loose.write_text("-- dump", encoding="utf-8")
    assert tasks.resolve_import_source(loose) == (None, loose)


def test_merge_env_keeps_working_db_url_and_clears_missing_paths(tasks, tmp_path):
    old_env = tmp_path / "old.env"
    old_env.write_text(
        "LLM_MODE=live\n"
        "DATABASE_URL=mysql+aiomysql://ai_platform:OldPass123@127.0.0.1:3306/ai_platform?charset=utf8mb4\n"
        "FERNET_MASTER_KEY=old-key\n"
        "STORAGE_DIR=Z:\\nowhere\\storage\n"
        f"EMBEDDING_DIR={tmp_path}\n",
        encoding="utf-8",
    )
    current = tmp_path / ".env"
    current.write_text(
        "LLM_MODE=mock\n"
        "DATABASE_URL=mysql+aiomysql://ai_platform:NewPass456@127.0.0.1:3306/ai_platform?charset=utf8mb4\n"
        "TEST_DATABASE_URL=mysql+aiomysql://ai_platform:NewPass456@127.0.0.1:3306/ai_platform_test?charset=utf8mb4\n"
        "FERNET_MASTER_KEY=new-key\n",
        encoding="utf-8",
    )
    notes = tasks.merge_env_for_import(old_env, current)
    assert tasks.read_env_value("FERNET_MASTER_KEY", current) == "old-key"
    assert tasks.read_env_value("LLM_MODE", current) == "live"
    assert "NewPass456" in tasks.read_env_value("DATABASE_URL", current)
    assert "NewPass456" in tasks.read_env_value("TEST_DATABASE_URL", current)
    assert tasks.read_env_value("EMBEDDING_DIR", current) == str(tmp_path)
    if Path("Z:\\nowhere\\storage").is_absolute():  # Windows：不存在的絕對路徑會被清空
        assert tasks.read_env_value("STORAGE_DIR", current) == ""
    assert not any("Pass" in n for n in notes)  # 訊息不含密碼


def test_merge_env_uses_old_db_url_when_current_is_placeholder(tasks, tmp_path):
    old_env = tmp_path / "old.env"
    old_env.write_text(
        "DATABASE_URL=mysql+aiomysql://ai_platform:OldPass123@127.0.0.1:3306/ai_platform?charset=utf8mb4\n"
        "FERNET_MASTER_KEY=old-key\n",
        encoding="utf-8",
    )
    current = tmp_path / ".env"
    current.write_text(
        "DATABASE_URL=mysql+aiomysql://ai_platform:your_db_password@127.0.0.1:3306/ai_platform?charset=utf8mb4\n",
        encoding="utf-8",
    )
    tasks.merge_env_for_import(old_env, current)
    assert "OldPass123" in tasks.read_env_value("DATABASE_URL", current)
    assert tasks.read_env_value("FERNET_MASTER_KEY", current) == "old-key"
