"""
智慧測試執行器 (AI_platform/scripts/run_tests.py)

功能：
1. 自動偵測 Git 變更檔案（或接收 --files），只執行與本次異動相關的後端／前端測試。
2. 強制套用 5 分鐘 (300 秒) 超時守護：一旦超過上限立即終止程序樹並回傳錯誤訊息（exit code 124）。
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import List, Optional

BASE_DIR = Path(__file__).resolve().parent.parent
BACKEND_DIR = BASE_DIR / "backend"
FRONTEND_DIR = BASE_DIR / "frontend"
TESTS_DIR = BACKEND_DIR / "tests"

if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from related_selector import (
    DEFAULT_TEST_TIMEOUT_SECONDS,
    find_repo_root,
    format_timeout_error,
    get_git_changed_files,
    select_related_backend_tests,
    select_related_frontend_files,
)


def _kill_proc_tree(pid: int) -> None:
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(pid)],
                capture_output=True,
                timeout=10,
            )
            return
        except Exception:
            pass


def run_command_with_timeout(
    cmd: List[str],
    cwd: Path,
    timeout_seconds: float,
    label: str,
    env: Optional[dict] = None,
) -> int:
    """
    執行指定測試指令並強制在 timeout_seconds（預設 300s / 5 分鐘）內完成；
    超時即終止子程序樹，輸出明確錯誤訊息並回傳 124。
    """
    proc = subprocess.Popen(
        cmd,
        cwd=str(cwd),
        env=env,
    )
    try:
        return proc.wait(timeout=timeout_seconds)
    except subprocess.TimeoutExpired:
        _kill_proc_tree(proc.pid)
        try:
            proc.kill()
            proc.wait(timeout=5)
        except Exception:
            pass
        err_msg = format_timeout_error(timeout_seconds=timeout_seconds, target=label)
        print(f"\n{err_msg}", file=sys.stderr, flush=True)
        return 124


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="AI 平台智慧相關測試執行器")
    parser.add_argument(
        "--all",
        action="store_true",
        help="強制執行所有後端與前端測試",
    )
    parser.add_argument(
        "--files",
        nargs="+",
        default=None,
        help="手動指定變更檔案清單（未指定則自動檢查 Git 變更）",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=float(os.environ.get("TEST_TIMEOUT_SECONDS", DEFAULT_TEST_TIMEOUT_SECONDS)),
        help=f"測試總超時秒數（預設 {DEFAULT_TEST_TIMEOUT_SECONDS} 秒 / 5 分鐘）",
    )
    args = parser.parse_args(argv)

    repo_root = find_repo_root(BASE_DIR)
    venv_python = BASE_DIR / ".venv" / "Scripts" / "python.exe"
    python_exe = str(venv_python) if venv_python.exists() else sys.executable
    npm_exe = "npm.cmd" if os.name == "nt" else "npm"

    deadline = time.monotonic() + args.timeout

    def remaining_timeout() -> float:
        return max(0.01, deadline - time.monotonic())

    if args.all:
        print(f"[全量測試模式] 執行全部後端與前端測試（上限 {args.timeout:g}s / 5 分鐘）")
        rc_be = run_command_with_timeout(
            [python_exe, "-m", "pytest", "--all-tests", f"--test-timeout={args.timeout}"],
            cwd=BACKEND_DIR,
            timeout_seconds=remaining_timeout(),
            label="後端全量測試 (pytest)",
        )
        if rc_be != 0:
            return rc_be
        rc_fe = run_command_with_timeout(
            [npm_exe, "run", "test:all"],
            cwd=FRONTEND_DIR,
            timeout_seconds=remaining_timeout(),
            label="前端全量測試 (vitest)",
        )
        return rc_fe

    if args.files:
        changed_files = args.files
        source_label = "cli"
    else:
        changed_files, source_label = get_git_changed_files(repo_root)

    if not changed_files:
        print("[相關測試模式] 未偵測到任何變更檔案，無需執行測試。")
        return 0

    print(f"[局部相關測試模式（PO 已決定預設）] 變更來源={source_label}，共 {len(changed_files)} 個檔案：")
    for f in changed_files:
        print(f"  - {f}")

    backend_tests = sorted(
        select_related_backend_tests(
            changed_files=changed_files,
            backend_dir=BACKEND_DIR,
            repo_root=repo_root,
        )
    )
    frontend_files = select_related_frontend_files(changed_files)

    if not backend_tests and not frontend_files:
        print("[相關測試模式] 本次變更未涉及可測程式碼（例如純文件修改），略過測試。")
        return 0

    if backend_tests:
        rel_tests = [str(p.relative_to(BACKEND_DIR)) for p in backend_tests]
        print(f"\n>> 執行相關後端測試 ({len(rel_tests)} 檔)：{', '.join(rel_tests)}")
        rc_be = run_command_with_timeout(
            [
                python_exe,
                "-m",
                "pytest",
                *rel_tests,
                f"--test-timeout={args.timeout}",
            ],
            cwd=BACKEND_DIR,
            timeout_seconds=remaining_timeout(),
            label=f"後端相關測試 ({', '.join(rel_tests)})",
        )
        if rc_be != 0:
            return rc_be
    else:
        print("\n>> 本次變更未影響後端邏輯，略過後端測試。")

    if frontend_files:
        rel_fe = [
            f[len("AI_platform/frontend/") :]
            if f.startswith("AI_platform/frontend/")
            else f
            for f in frontend_files
        ]
        print(f"\n>> 執行相關前端測試 ({len(rel_fe)} 檔異動)：{', '.join(rel_fe)}")
        rc_fe = run_command_with_timeout(
            [npm_exe, "exec", "--", "vitest", "related", *rel_fe, "--run", "--passWithNoTests"],
            cwd=FRONTEND_DIR,
            timeout_seconds=remaining_timeout(),
            label=f"前端相關測試 ({', '.join(rel_fe)})",
        )
        if rc_fe != 0:
            return rc_fe
    else:
        print("\n>> 本次變更未影響前端邏輯，略過前端測試。")

    print("\n[OK] 相關測試全數通過。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
