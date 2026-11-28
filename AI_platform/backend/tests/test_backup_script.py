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
