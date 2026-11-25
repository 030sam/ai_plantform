import os
import subprocess
import sys
from pathlib import Path

import pytest

TESTS_DIR = Path(__file__).resolve().parent
BACKEND_DIR = TESTS_DIR.parent
PLATFORM_DIR = BACKEND_DIR.parent
REPO_ROOT = PLATFORM_DIR.parent
SCRIPTS_DIR = PLATFORM_DIR / "scripts"

if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from related_selector import (
    DEFAULT_TEST_TIMEOUT_SECONDS,
    format_timeout_error,
    select_related_backend_tests,
    select_related_frontend_files,
)
from run_tests import run_command_with_timeout


def test_default_timeout_is_300_seconds():
    """確認預設測試超時上限為 5 分鐘 (300 秒) 且錯誤訊息格式明確。"""
    assert DEFAULT_TEST_TIMEOUT_SECONDS == 300
    msg = format_timeout_error(DEFAULT_TEST_TIMEOUT_SECONDS, "sample_test")
    assert "5 分鐘" in msg
    assert "300s" in msg
    assert "TEST_TIMEOUT_ERROR" in msg


def test_select_only_related_tests_for_llm_patch():
    """修改 llm_patches.py 時，僅選出相依的串流修補與模型測試，不選無關測試。"""
    selected = select_related_backend_tests(
        changed_files=["AI_platform/backend/app/services/llm_patches.py"],
        backend_dir=BACKEND_DIR,
        repo_root=REPO_ROOT,
    )
    names = {p.name for p in selected}
    assert "test_litellm_gemini_stream_patch.py" in names
    assert "test_model_registry.py" in names
    # 無關模組不應被選入
    assert "test_normalizer.py" not in names
    assert "test_db_version_check.py" not in names
    assert "test_health.py" not in names


def test_select_only_related_tests_for_normalizer():
    """修改 message_normalizer.py 時，僅選出 normalizer 相關測試，排除金鑰與DB檢查測試。"""
    selected = select_related_backend_tests(
        changed_files=["AI_platform/backend/app/normalizer/message_normalizer.py"],
        backend_dir=BACKEND_DIR,
        repo_root=REPO_ROOT,
    )
    names = {p.name for p in selected}
    assert "test_normalizer.py" in names
    assert "test_cross_provider_mock.py" in names
    assert "test_key_security.py" not in names
    assert "test_reference_file.py" not in names


def test_frontend_only_change_selects_zero_backend_tests():
    """僅修改前端檔案時，不挑選後端測試，並正確篩選出前端相關檔案。"""
    changed = ["AI_platform/frontend/src/views/DashboardView.vue"]
    be_selected = select_related_backend_tests(
        changed_files=changed,
        backend_dir=BACKEND_DIR,
        repo_root=REPO_ROOT,
    )
    fe_selected = select_related_frontend_files(changed)
    assert be_selected == set()
    assert fe_selected == ["AI_platform/frontend/src/views/DashboardView.vue"]


def test_run_command_with_timeout_emits_error_when_exceeded(capsys):
    """驗證子程序執行超過超時閾值時立即終止並回傳 124 與錯誤訊息。"""
    rc = run_command_with_timeout(
        [sys.executable, "-c", "import time; time.sleep(10)"],
        cwd=BACKEND_DIR,
        timeout_seconds=0.3,
        label="模擬超時測試",
    )
    captured = capsys.readouterr()
    assert rc == 124
    assert "TEST_TIMEOUT_ERROR" in captured.err
    assert "超過 5 分鐘 (300s)" in captured.err
    assert "模擬超時測試" in captured.err


def test_pytest_hook_aborts_hanging_test_with_timeout_error(tmp_path):
    """驗證 conftest.py 的 --test-timeout 勾點在測試超過時限時中止並輸出錯誤訊息。"""
    real_conftest = TESTS_DIR / "conftest.py"
    (tmp_path / "conftest.py").write_text(
        "import importlib.util\n"
        "import sys\n"
        f"sys.path.insert(0, {repr(str(BACKEND_DIR))})\n"
        f"spec = importlib.util.spec_from_file_location('real_conftest', {repr(str(real_conftest))})\n"
        "mod = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(mod)\n"
        "pytest_addoption = mod.pytest_addoption\n"
        "pytest_sessionstart = mod.pytest_sessionstart\n"
        "pytest_runtest_setup = mod.pytest_runtest_setup\n"
        "pytest_runtest_call = mod.pytest_runtest_call\n"
        "pytest_sessionfinish = mod.pytest_sessionfinish\n"
        "pytest_terminal_summary = mod.pytest_terminal_summary\n",
        encoding="utf-8",
    )
    slow_test = tmp_path / "test_slow_dummy.py"
    slow_test.write_text(
        "import time\n"
        "def test_hang():\n"
        "    for _ in range(100):\n"
        "        time.sleep(0.05)\n",
        encoding="utf-8",
    )

    env = os.environ.copy()
    env["PYTHONPATH"] = str(BACKEND_DIR)
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            str(slow_test),
            "--all-tests",
            "--test-timeout=0.3",
        ],
        cwd=str(tmp_path),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=15,
    )
    combined = proc.stdout + "\n" + proc.stderr
    assert proc.returncode != 0
    assert "TEST_TIMEOUT_ERROR" in combined
    assert "300s" in combined
