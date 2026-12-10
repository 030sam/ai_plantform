"""
備份腳本與批次檔規範測試 (P1-19 / Windows 編碼與 CRLF 防護)
"""
import importlib.util
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPTS_DIR = Path(__file__).resolve().parents[2] / "scripts"


def _load_backup_module():
    spec = importlib.util.spec_from_file_location("backup_db", SCRIPTS_DIR / "backup_db.py")
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


def test_windows_batch_files_use_crlf_and_backup_bat_is_ascii_safe():
    """確保所有專案 .bat 使用 CRLF，且 backup_db.bat 採純 ASCII 委派，避免 cmd.exe Big5/LF 亂碼或錯把 >> 當重導向。"""
    bat_paths = [
        REPO_ROOT / "start.bat",
        REPO_ROOT / "start-live.bat",
        REPO_ROOT / "test.bat",
        REPO_ROOT / "AI_platform" / "start.bat",
        REPO_ROOT / "AI_platform" / "start-live.bat",
        SCRIPTS_DIR / "backup_db.bat",
    ]
    for path in bat_paths:
        raw = path.read_bytes()
        assert b"\r\n" in raw, f"{path} 必須包含 Windows CRLF 換行"

    backup_bat_text = (SCRIPTS_DIR / "backup_db.bat").read_text(encoding="utf-8")
    assert backup_bat_text.isascii(), "backup_db.bat 應維持純 ASCII 委派至 backup_db.py"
    assert ">>" not in backup_bat_text


def test_backup_db_py_handles_missing_cnf_and_dry_run(tmp_path, capsys):
    """缺憑證檔時乾淨回傳 exit code 1 並印出指南；備齊後 dry-run 回傳 0。"""
    backup_db = _load_backup_module()

    missing_cnf = tmp_path / "missing.cnf"
    rc_missing = backup_db.run_backup(backup_dir=tmp_path / "out", cnf_file=missing_cnf)
    assert rc_missing == 1
    out1 = capsys.readouterr().out
    assert "找不到備份憑證檔" in out1

    dummy_cnf = tmp_path / ".ai_platform_backup.cnf"
    dummy_cnf.write_text("[client]\nuser=ai_platform\npassword=secret\n", encoding="utf-8")
    fake_mysqldump = tmp_path / "mysqldump.exe"
    fake_mysqldump.write_text("mock", encoding="utf-8")

    rc_ok = backup_db.run_backup(
        backup_dir=tmp_path / "backups",
        cnf_file=dummy_cnf,
        mysqldump_path=str(fake_mysqldump),
        dry_run=True,
    )
    assert rc_ok == 0
    out2 = capsys.readouterr().out
    assert "secret" not in out2
    assert "dry-run 模式通過" in out2


# ---- D-063：MySQL 26.10 錯誤 1227 修正 ----

class _FakeProc:
    def __init__(self, returncode: int, stderr: bytes = b""):
        self.returncode = returncode
        self.stderr = stderr
        self.stdout = b""


def _result_file(cmd):
    for part in cmd:
        if str(part).startswith("--result-file="):
            return Path(str(part).split("=", 1)[1])
    raise AssertionError("mysqldump 指令沒有 --result-file")


def _cnf_text(cmd):
    for part in cmd:
        if str(part).startswith("--defaults-extra-file="):
            return Path(str(part).split("=", 1)[1]).read_text(encoding="utf-8")
    raise AssertionError("mysqldump 指令沒有 --defaults-extra-file")


def _setup(tmp_path):
    cnf = tmp_path / ".ai_platform_backup.cnf"
    cnf.write_text("[client]\nuser=ai_platform\npassword=app-secret\nhost=127.0.0.1\nport=3307\n", encoding="utf-8")
    dump = tmp_path / "mysqldump.exe"
    dump.write_text("mock", encoding="utf-8")
    return cnf, dump


def test_dump_command_has_no_single_transaction_and_mysql26_flags(tmp_path, monkeypatch, capsys):
    backup_db = _load_backup_module()
    cnf, dump = _setup(tmp_path)
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append([str(c) for c in cmd])
        _result_file(cmd).write_text("-- dump\n-- Dump completed on 2026-12-10\n", encoding="utf-8")
        return _FakeProc(0)

    monkeypatch.setattr(backup_db.subprocess, "run", fake_run)
    rc = backup_db.run_backup(backup_dir=tmp_path / "out", cnf_file=cnf, mysqldump_path=str(dump))
    assert rc == 0
    assert len(calls) == 1
    cmd = calls[0]
    assert "--single-transaction" not in cmd
    for flag in ("--no-tablespaces", "--set-gtid-purged=OFF", "--default-character-set=utf8mb4", "--hex-blob"):
        assert flag in cmd
    assert cmd[-1] == "ai_platform"
    out = capsys.readouterr().out
    assert "--single-transaction --quick" not in out
    assert "app-secret" not in out
    assert "備份完成" in out
    assert len(list((tmp_path / "out").glob("ai_platform_*.sql"))) == 1


def test_privilege_error_falls_back_to_root_with_temp_cnf(tmp_path, monkeypatch, capsys):
    backup_db = _load_backup_module()
    cnf, dump = _setup(tmp_path)
    calls = []
    temp_cnf_paths = []

    def fake_run(cmd, **kwargs):
        calls.append([str(c) for c in cmd])
        if len(calls) == 1:
            _result_file(cmd).write_text("-- partial", encoding="utf-8")
            return _FakeProc(2, b"mysqldump: Couldn't execute 'SELECT ... FROM mysql.column_masking_policy': "
                                b"SELECT command denied to user 'ai_platform'@'localhost' (1142)")
        text = _cnf_text(cmd)
        assert "user=root" in text
        assert "port=3307" in text  # 沿用憑證檔的連線設定
        temp_cnf_paths.append(Path(str(cmd[1]).split("=", 1)[1]))
        _result_file(cmd).write_text("-- Dump completed\n", encoding="utf-8")
        return _FakeProc(0)

    monkeypatch.setattr(backup_db.subprocess, "run", fake_run)
    monkeypatch.setattr(backup_db, "ask_root_password", lambda: "root-secret")
    rc = backup_db.run_backup(backup_dir=tmp_path / "out", cnf_file=cnf, mysqldump_path=str(dump))
    assert rc == 0
    assert len(calls) == 2
    assert all("root-secret" not in part for part in calls[1])
    assert temp_cnf_paths and not temp_cnf_paths[0].exists(), "暫存 root 登入檔用完要刪除"
    out = capsys.readouterr().out
    assert "root-secret" not in out
    assert "app-secret" not in out


def test_privilege_error_without_root_password_fails_cleanly(tmp_path, monkeypatch, capsys):
    backup_db = _load_backup_module()
    cnf, dump = _setup(tmp_path)

    def fake_run(cmd, **kwargs):
        _result_file(cmd).write_text("", encoding="utf-8")
        return _FakeProc(2, b"mysqldump: Error: 'Access denied; you need (at least one of) the RELOAD or "
                            b"FLUSH_TABLES privilege(s) for this operation' (1227)")

    monkeypatch.setattr(backup_db.subprocess, "run", fake_run)
    monkeypatch.setattr(backup_db, "ask_root_password", lambda: None)
    rc = backup_db.run_backup(backup_dir=tmp_path / "out", cnf_file=cnf, mysqldump_path=str(dump))
    assert rc == 2
    assert list((tmp_path / "out").glob("*.sql")) == [], "失敗時不留下不完整的備份檔"
    out = capsys.readouterr().out
    assert "--root" in out


def test_non_privilege_error_does_not_ask_root(tmp_path, monkeypatch):
    backup_db = _load_backup_module()
    cnf, dump = _setup(tmp_path)
    asked = []

    def fake_run(cmd, **kwargs):
        return _FakeProc(2, b"mysqldump: Got error: 2003: Can't connect to MySQL server on '127.0.0.1:3307'")

    monkeypatch.setattr(backup_db.subprocess, "run", fake_run)
    monkeypatch.setattr(backup_db, "ask_root_password", lambda: asked.append(1) or "x")
    rc = backup_db.run_backup(backup_dir=tmp_path / "out", cnf_file=cnf, mysqldump_path=str(dump))
    assert rc == 2
    assert asked == []


def test_is_privilege_error_classification():
    backup_db = _load_backup_module()
    assert backup_db.is_privilege_error("... (1227)")
    assert backup_db.is_privilege_error("SELECT command denied to user 'ai_platform'@'localhost' for table 'column_masking_policy'")
    assert not backup_db.is_privilege_error("Got error: 2003: Can't connect")
    assert not backup_db.is_privilege_error("")
