"""
智慧相關測試篩選器與 5 分鐘 (300 秒) 超時守護工具

功能：
1. 依 Git 變更清單（或明確指定的變更檔案）透過 AST 反向相依分析，
   僅挑選與本次修改相關的後端 Pytest 測試檔，避免每次異動都跑完整套測試。
2. 提供統一的 300 秒（5 分鐘）超時錯誤訊息格式與計時防呆。
"""

from __future__ import annotations

import ast
import subprocess
from collections import defaultdict, deque
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set, Tuple

DEFAULT_TEST_TIMEOUT_SECONDS = 300


def format_timeout_error(
    timeout_seconds: float = DEFAULT_TEST_TIMEOUT_SECONDS,
    target: str = "",
) -> str:
    """產生統一的 5 分鐘 (300s) 測試超時錯誤訊息。"""
    target_suffix = f"（目標：{target}）" if target else ""
    return (
        f"[TEST_TIMEOUT_ERROR] 測試執行超時：已超過 5 分鐘 (300s) 上限"
        f"（設定閾值：{timeout_seconds:g}s）{target_suffix}，已強制中止並回傳錯誤！"
    )


def _normalize_rel_path(path_str: str) -> str:
    cleaned = path_str.strip().strip('"').replace("\\", "/")
    if cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return cleaned


def find_repo_root(start: Path) -> Path:
    current = start.resolve()
    for candidate in [current, *current.parents]:
        if (candidate / ".git").exists():
            return candidate
    return start.resolve()


def get_git_changed_files(repo_root: Path) -> Tuple[List[str], str]:
    """
    取得變更檔案清單（相對於 repo_root 的 POSIX 路徑）。
    優先讀取工作區未提交變更（含 staged / unstaged / untracked）；
    若工作區完全乾淨，則退回讀取最近一次 commit (`HEAD`) 的異動檔案。
    """
    changed: List[str] = []
    seen: Set[str] = set()

    try:
        res = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
        if res.returncode == 0 and res.stdout.strip():
            for raw_line in res.stdout.splitlines():
                if not raw_line.strip() or len(raw_line) < 4:
                    continue
                path_part = raw_line[3:].strip()
                if " -> " in path_part:
                    path_part = path_part.split(" -> ", 1)[1].strip()
                norm = _normalize_rel_path(path_part)
                if norm and norm not in seen:
                    seen.add(norm)
                    changed.append(norm)
            if changed:
                return changed, "working_tree"
    except Exception:
        pass

    try:
        res_head = subprocess.run(
            ["git", "diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
        if res_head.returncode == 0 and res_head.stdout.strip():
            for raw_line in res_head.stdout.splitlines():
                norm = _normalize_rel_path(raw_line)
                if norm and norm not in seen:
                    seen.add(norm)
                    changed.append(norm)
            if changed:
                return changed, "HEAD"
    except Exception:
        pass

    return [], "none"


def _extract_imports(py_file: Path) -> Set[str]:
    """以 AST 解析 Python 檔案匯入的所有模組名稱。"""
    imports: Set[str] = set()
    try:
        source = py_file.read_text(encoding="utf-8", errors="replace")
        tree = ast.parse(source, filename=str(py_file))
    except Exception:
        return imports

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                imports.add(node.module)
                for alias in node.names:
                    if alias.name != "*":
                        imports.add(f"{node.module}.{alias.name}")
    return imports


def _path_to_app_module(rel_to_backend: str) -> Optional[str]:
    norm = _normalize_rel_path(rel_to_backend)
    if not norm.startswith("app/") or not norm.endswith(".py"):
        return None
    mod = norm[:-3].replace("/", ".")
    if mod.endswith(".__init__"):
        mod = mod[: -len(".__init__")]
    return mod


def select_related_backend_tests(
    changed_files: Iterable[str],
    backend_dir: Path,
    repo_root: Path,
) -> Set[Path]:
    """
    依變更檔案清單推導所有相關的後端測試檔案路徑。
    - 若變更檔本身是 test_*.py，直接選取。
    - 若變更檔是 app/*.py，透過 AST 反向依賴圖找出直接/間接匯入它的測試檔
      （不穿透 app.main 擴散到無關路由的測試）。
    - 針對特殊設定檔 / 資料檔（如 provider_limits.reference.json、verify_mysql.py 等）套用對應規則。
    """
    backend_dir = backend_dir.resolve()
    repo_root = repo_root.resolve()
    tests_dir = backend_dir / "tests"
    app_dir = backend_dir / "app"

    try:
        backend_prefix = backend_dir.relative_to(repo_root).as_posix().rstrip("/") + "/"
    except ValueError:
        backend_prefix = "AI_platform/backend/"

    # 1. 掃描 app 與 tests 的 Python 檔案與匯入關係
    app_modules: Dict[str, Path] = {}
    module_imports: Dict[str, Set[str]] = {}
    if app_dir.exists():
        for py_file in app_dir.rglob("*.py"):
            rel_b = py_file.relative_to(backend_dir).as_posix()
            mod_name = _path_to_app_module(rel_b)
            if mod_name:
                app_modules[mod_name] = py_file.resolve()
                module_imports[mod_name] = _extract_imports(py_file)

    test_files: Dict[Path, Set[str]] = {}
    if tests_dir.exists():
        for test_file in tests_dir.glob("test_*.py"):
            test_files[test_file.resolve()] = _extract_imports(test_file)

    # 建立 app 模組反向相依圖 (module -> set of app modules that import it)
    reverse_app_graph: Dict[str, Set[str]] = defaultdict(set)
    for mod_name, imported in module_imports.items():
        for imp in imported:
            for candidate_mod in app_modules:
                if imp == candidate_mod or imp.startswith(candidate_mod + "."):
                    reverse_app_graph[candidate_mod].add(mod_name)

    selected_tests: Set[Path] = set()
    seed_modules: Set[str] = set()

    for raw_path in changed_files:
        norm = _normalize_rel_path(raw_path)
        abs_candidate = (repo_root / norm).resolve()

        # 若使用者直接傳入相對於 backend_dir 的路徑也一併兼容
        if not abs_candidate.exists() and (backend_dir / norm).exists():
            abs_candidate = (backend_dir / norm).resolve()

        # A. 本身就是測試檔
        if abs_candidate in test_files:
            selected_tests.add(abs_candidate)
            continue

        # B. backend app 程式碼
        if norm.startswith(backend_prefix + "app/") and norm.endswith(".py"):
            rel_b = norm[len(backend_prefix) :]
            mod_name = _path_to_app_module(rel_b)
            if mod_name:
                seed_modules.add(mod_name)
            continue

        # C. backend 相對路徑 app/...
        if norm.startswith("app/") and norm.endswith(".py"):
            mod_name = _path_to_app_module(norm)
            if mod_name:
                seed_modules.add(mod_name)
            continue

        # D. 特殊設定檔與腳本對應
        if norm.endswith("provider_limits.reference.json"):
            seed_modules.update(
                {
                    "app.services.limit_reference",
                    "app.services.rate_limiter",
                    "app.api.dashboard",
                }
            )
        elif norm.endswith("verify_mysql.py") or norm.endswith("db_version.py"):
            seed_modules.add("app.core.db_version")
        elif norm.endswith("backend/requirements.txt"):
            seed_modules.update({"app.services.llm", "app.services.llm_patches"})
        elif (
            norm.endswith("tests/conftest.py")
            or norm.endswith("tests/related_selector.py")
            or norm.endswith("backend/pytest.ini")
            or norm.endswith("scripts/run_tests.py")
            or norm == "test.bat"
        ):
            runner_test = (tests_dir / "test_test_runner_and_timeout.py").resolve()
            if runner_test in test_files:
                selected_tests.add(runner_test)

    # 2. 沿反向依賴圖擴散（不穿透 app.main 以免牽連全站路由測試）
    affected_modules: Set[str] = set(seed_modules)
    queue: deque[str] = deque(seed_modules)
    while queue:
        cur = queue.popleft()
        for parent_mod in reverse_app_graph.get(cur, ()):
            if parent_mod == "app.main" and "app.main" not in seed_modules:
                continue
            if parent_mod not in affected_modules:
                affected_modules.add(parent_mod)
                queue.append(parent_mod)

    # 3. 挑選匯入了受影響模組的測試檔
    for test_path, imported in test_files.items():
        for aff in affected_modules:
            if any(imp == aff or imp.startswith(aff + ".") for imp in imported):
                selected_tests.add(test_path)
                break

    return selected_tests


def select_related_frontend_files(changed_files: Iterable[str]) -> List[str]:
    """從變更清單篩選出屬於前端原始碼或測試的檔案（不含 dist / node_modules）。"""
    fe_files: List[str] = []
    for raw in changed_files:
        norm = _normalize_rel_path(raw)
        if not norm.startswith("AI_platform/frontend/"):
            continue
        rel = norm[len("AI_platform/frontend/") :]
        if rel.startswith("dist/") or rel.startswith("node_modules/"):
            continue
        if rel.endswith((".vue", ".ts", ".tsx", ".js", ".jsx", ".css")) or rel in (
            "package.json",
            "vite.config.ts",
            "tsconfig.json",
        ):
            fe_files.append(norm)
    return fe_files
