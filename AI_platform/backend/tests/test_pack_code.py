"""D-066：pack_code.py 打包程式碼時不得帶出金鑰、資料庫、上傳檔與模型。"""
import importlib.util
import subprocess
import zipfile
from pathlib import Path

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parents[2] / "scripts"


def _load():
    spec = importlib.util.spec_from_file_location("pack_code", SCRIPTS_DIR / "pack_code.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


pack = _load()


@pytest.mark.parametrize("path", [
    "AI_platform/.env",
    ".env",
    "AI_platform/.env.bak-20261210",
    "backup.cnf",
    "ai_platform_move/ai_platform.sql",
    "AI_platform/storage/uploads/a.pdf",
    "AI_platform/models/embedding/model.safetensors",
    "AI_platform/logs/start.log",
    "AI_platform/frontend/node_modules/x/index.js",
    "AI_platform/.venv/Scripts/python.exe",
    "old.zip",
])
def test_T66_01_sensitive_paths_blocked(path):
    assert pack.is_sensitive(path)


@pytest.mark.parametrize("path", [
    "AI_platform/.env.example",
    "AI_platform/backend/app/models/api_keys.py",
    "AI_platform/scripts/backup_db.py",
    "docs/guides/setup-windows.md",
    "setup.bat",
])
def test_T66_02_normal_paths_kept(path):
    # backend/app/models 是程式碼，不能被 AI_platform/models（模型檔）的規則擋下
    assert not pack.is_sensitive(path)


def test_T66_03_split_files_reports_blocked():
    keep, blocked = pack.split_files(["a.py", "AI_platform/.env", "b.sql", "docs/x.md"])
    assert keep == ["a.py", "docs/x.md"]
    assert blocked == ["AI_platform/.env", "b.sql"]


def test_T66_04_build_zip_only_given_files_and_git(tmp_path):
    root = tmp_path / "proj"
    (root / ".git").mkdir(parents=True)
    (root / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    (root / ".git" / "index.lock").write_text("x", encoding="utf-8")
    (root / "a.py").write_text("print(1)\n", encoding="utf-8")
    (root / ".env").write_text("SECRET=1\n", encoding="utf-8")
    out = tmp_path / "out.zip"
    count = pack.build_zip(root, ["a.py", "missing.py"], out)
    with zipfile.ZipFile(out) as z:
        names = set(z.namelist())
    assert names == {"proj/a.py", "proj/.git/HEAD"}
    assert count == 2


def test_T66_05_out_dir_inside_project_refused(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(pack, "ROOT", tmp_path)
    (tmp_path / ".git").mkdir()
    monkeypatch.setattr(pack, "find_git", lambda: "git")
    rc = pack.main(["--out-dir", str(tmp_path / "sub")])
    assert rc == 1
    assert "專案資料夾裡面" in capsys.readouterr().out
