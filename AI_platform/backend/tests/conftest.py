import _thread
import ipaddress
import os
import socket
import sys
import threading
import time
from pathlib import Path
from typing import Any, List, Set

import pytest
from cryptography.fernet import Fernet
from app.core.config import settings

TESTS_DIR = Path(__file__).resolve().parent
BACKEND_DIR = TESTS_DIR.parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from related_selector import (
    DEFAULT_TEST_TIMEOUT_SECONDS,
    find_repo_root,
    format_timeout_error,
    get_git_changed_files,
    select_related_backend_tests,
)

# 依硬性規範 #14：測試環境強制 LLM_MODE=mock
os.environ["LLM_MODE"] = "mock"
settings.LLM_MODE = "mock"

# D-055：測試用的 ASGI 用戶端 Host 是 testserver／test，加進允許清單（必須在匯入 app.main 之前）
settings.TRUSTED_HOSTS = ["127.0.0.1", "localhost", "testserver", "test"]

# 設置測試專用 Fernet 金鑰
test_fernet_key = Fernet.generate_key().decode()
os.environ["FERNET_MASTER_KEY"] = test_fernet_key
settings.FERNET_MASTER_KEY = test_fernet_key

# 依 expected-issues.md E1：停用 LiteLLM 遠端 GitHub 價格表連線，改採本機備援，避免無外網時連線逾時
os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("ai_platform", "AI Platform 測試篩選與超時控制")
    group.addoption(
        "--only-related",
        action="store_true",
        default=False,
        help="只執行與目前變更檔案相關的測試（預設啟用；若要強制全測請加 --all-tests）",
    )
    group.addoption(
        "--all-tests",
        action="store_true",
        default=False,
        help="強制執行全部測試，忽略 --only-related 篩選",
    )
    group.addoption(
        "--changed-file",
        action="append",
        default=[],
        help="明確指定變更檔案路徑，供 --only-related 篩選相關測試",
    )
    group.addoption(
        "--test-timeout",
        action="store",
        type=float,
        default=float(os.environ.get("TEST_TIMEOUT_SECONDS", DEFAULT_TEST_TIMEOUT_SECONDS)),
        help=f"測試執行超時秒數（預設 {DEFAULT_TEST_TIMEOUT_SECONDS} 秒 / 5 分鐘），超過即中止並回傳錯誤訊息",
    )


def _has_explicit_test_targets(invocation_args: List[str]) -> bool:
    """判斷使用者是否在命令列明確指定了特定 test_*.py 檔案或 nodeid。"""
    for arg in invocation_args:
        if arg.startswith("-"):
            continue
        norm = arg.replace("\\", "/")
        if "::" in norm or Path(norm).name.startswith("test_"):
            return True
    return False


def pytest_sessionstart(session: pytest.Session) -> None:
    session._ai_platform_start_time = time.monotonic()
    session._ai_platform_related_skipped_all = False
    session._ai_platform_filter_note = ""


def pytest_collection_modifyitems(
    session: pytest.Session,
    config: pytest.Config,
    items: List[pytest.Item],
) -> None:
    if not items:
        return

    all_tests = bool(config.getoption("--all-tests"))
    only_related = bool(config.getoption("--only-related"))
    explicit_changed: List[str] = list(config.getoption("--changed-file") or [])

    if all_tests or not only_related:
        return

    invocation_args = list(getattr(config.invocation_params, "args", ()) or ())
    if not explicit_changed and _has_explicit_test_targets(invocation_args):
        return

    repo_root = find_repo_root(BACKEND_DIR)
    if explicit_changed:
        changed_files = explicit_changed
        source_label = "cli"
    else:
        changed_files, source_label = get_git_changed_files(repo_root)

    if not changed_files:
        session._ai_platform_filter_note = (
            "[相關測試篩選] 未偵測到任何 Git 變更檔案，維持執行全部收集測試。"
        )
        return

    related_paths: Set[Path] = select_related_backend_tests(
        changed_files=changed_files,
        backend_dir=BACKEND_DIR,
        repo_root=repo_root,
    )

    selected: List[pytest.Item] = []
    deselected: List[pytest.Item] = []
    for item in items:
        item_path = Path(str(item.fspath)).resolve()
        if item_path in related_paths:
            selected.append(item)
        else:
            deselected.append(item)

    if deselected:
        config.hook.pytest_deselected(items=deselected)
        items[:] = selected

    if not selected:
        session._ai_platform_related_skipped_all = True
        session._ai_platform_filter_note = (
            f"[相關測試篩選] 偵測到 {len(changed_files)} 個變更檔案（來源: {source_label}），"
            f"但均不影響後端測試，已略過全部 {len(deselected)} 項後端測試（若需強制全測請加 --all-tests）。"
        )
    else:
        selected_names = sorted({Path(str(i.fspath)).name for i in selected})
        session._ai_platform_filter_note = (
            f"[相關測試篩選] 來源={source_label} | 變更={len(changed_files)} 檔 -> "
            f"僅執行相關測試 {len(selected)} 項（{', '.join(selected_names)}），"
            f"已略過不相關測試 {len(deselected)} 項。"
        )


def pytest_runtest_setup(item: pytest.Item) -> None:
    timeout_sec = float(item.config.getoption("--test-timeout"))
    if timeout_sec <= 0:
        return
    start_time = getattr(item.session, "_ai_platform_start_time", None)
    if start_time is not None:
        elapsed = time.monotonic() - start_time
        if elapsed > timeout_sec:
            msg = format_timeout_error(timeout_sec, f"整批測試已執行 {elapsed:.1f}s")
            item.session.shouldstop = msg
            pytest.fail(msg, pytrace=False)


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_call(item: pytest.Item):
    timeout_sec = float(item.config.getoption("--test-timeout"))
    if timeout_sec <= 0:
        yield
        return

    timed_out = {"flag": False, "msg": ""}
    start = time.monotonic()
    hard_kill_timer: list = []

    def _hard_exit() -> None:
        sys.stderr.write(f"\n{timed_out['msg']}（無法從阻塞中喚醒，強制終止程序）\n")
        sys.stderr.flush()
        os._exit(124)

    def _on_timeout() -> None:
        timed_out["flag"] = True
        timed_out["msg"] = format_timeout_error(timeout_sec, item.nodeid)
        sys.stderr.write(f"\n{timed_out['msg']}\n")
        sys.stderr.flush()
        _thread.interrupt_main()
        # 若主執行緒卡在無法中斷的 C 層呼叫，5 秒後強制終止程序
        kt = threading.Timer(5.0, _hard_exit)
        kt.daemon = True
        kt.start()
        hard_kill_timer.append(kt)

    timer = threading.Timer(timeout_sec, _on_timeout)
    timer.daemon = True
    timer.start()
    try:
        outcome = yield
    finally:
        timer.cancel()
        for kt in hard_kill_timer:
            kt.cancel()

    elapsed = time.monotonic() - start
    if timed_out["flag"] or elapsed > timeout_sec:
        msg = timed_out["msg"] or format_timeout_error(timeout_sec, item.nodeid)
        outcome.force_exception(TimeoutError(msg))


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    if exitstatus == 5 and getattr(session, "_ai_platform_related_skipped_all", False):
        session.exitstatus = 0


def pytest_terminal_summary(terminalreporter, exitstatus, config) -> None:
    note = getattr(terminalreporter._session, "_ai_platform_filter_note", "")
    if note:
        terminalreporter.write_sep("-", note)


@pytest.fixture(autouse=True)
def guard_test_database_url():
    """
    依硬性規範 #15：測試資料庫隔離
    測試只能使用以 _test 結尾的資料庫名稱，否則拒絕執行。
    """
    db_url = settings.TEST_DATABASE_URL.lower()
    if not (db_url.endswith("_test") or "_test?" in db_url or "_test." in db_url or "ai_platform_test" in db_url):
        pytest.fail(f"安全性防護觸發：測試資料庫名稱必須包含或以 '_test' 結尾！目前設定: {db_url}")


_PRODUCTION_SESSION_MODULES = (
    "app.core.database",
    "app.main",
    "app.api.chat",
    "app.api.pdf_run",
    "app.api.models",
    "app.services.map_reduce",
)


class _ForbiddenProductionSession:
    """
    P-21：測試中若有程式碼路徑在未替換的情況下使用全域 AsyncSessionLocal（連到 DATABASE_URL 正式庫），
    立即失敗並說明原因，避免測試意外讀寫正式資料庫（硬性規範 #15）。
    """

    def __init__(self, module_name: str):
        self.module_name = module_name

    def __call__(self, *args: Any, **kwargs: Any):
        raise RuntimeError(
            f"測試中禁止使用正式資料庫 session（{self.module_name}.AsyncSessionLocal）；"
            "請在測試內以 patch(\"<模組>.AsyncSessionLocal\", side_effect=<測試 session_maker>) 替換，"
            "或以 app.dependency_overrides[get_db] 覆寫。"
        )


@pytest.fixture(autouse=True)
def forbid_production_db_sessions(monkeypatch):
    """P-21：所有測試預設封鎖全域正式資料庫 session；測試內的 patch(...) 仍可在區塊內覆寫。"""
    import importlib

    for module_name in _PRODUCTION_SESSION_MODULES:
        try:
            module = importlib.import_module(module_name)
        except Exception:
            continue
        if hasattr(module, "AsyncSessionLocal"):
            monkeypatch.setattr(module, "AsyncSessionLocal", _ForbiddenProductionSession(module_name))
    yield


def _is_loopback_host(host: Any) -> bool:
    if host is None:
        return True
    if isinstance(host, bytes):
        host = host.decode("ascii", errors="ignore")
    host_str = str(host).strip().lower()
    if host_str in ("", "localhost", "127.0.0.1", "::1"):
        return True
    if "%" in host_str:
        host_str = host_str.split("%", 1)[0]
    try:
        return ipaddress.ip_address(host_str).is_loopback
    except ValueError:
        return False


@pytest.fixture(autouse=True)
def block_external_network(monkeypatch):
    """
    依硬性規範 #14：測試環境必須封鎖對外網路（只允許 localhost / loopback 與 socketpair）。
    """
    orig_connect = socket.socket.connect
    orig_connect_ex = socket.socket.connect_ex
    orig_getaddrinfo = socket.getaddrinfo

    def _guard_address(sock: socket.socket, address: Any) -> None:
        if sock.family in (socket.AF_INET, socket.AF_INET6) and isinstance(address, tuple) and address:
            host = address[0]
            if not _is_loopback_host(host):
                raise RuntimeError(f"安全性防護觸發（硬性規範 #14）：測試期間嚴禁連線至外部網路 {address!r}")

    def guarded_connect(self: socket.socket, address: Any):
        _guard_address(self, address)
        return orig_connect(self, address)

    def guarded_connect_ex(self: socket.socket, address: Any):
        _guard_address(self, address)
        return orig_connect_ex(self, address)

    def guarded_getaddrinfo(host: Any, port: Any, *args: Any, **kwargs: Any):
        if host is not None and not _is_loopback_host(host):
            raise RuntimeError(f"安全性防護觸發（硬性規範 #14）：測試期間嚴禁解析外部主機 {host!r}")
        return orig_getaddrinfo(host, port, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", guarded_connect_ex)
    monkeypatch.setattr(socket, "getaddrinfo", guarded_getaddrinfo)


@pytest.fixture(autouse=True)
def use_fake_embedder(monkeypatch, tmp_path):
    """
    P3-01 / #26：測試一律使用 FakeEmbedder（雜湊向量），絕不載入真正的模型或 PyTorch。
    EMBEDDING_DIR 指向暫存目錄，避免讀到本機已下載的模型。
    """
    from app.services import embedding as embedding_mod

    monkeypatch.setattr(settings, "EMBEDDING_BACKEND", "fake")
    monkeypatch.setattr(settings, "EMBEDDING_DIR", str(tmp_path / "embedding-models"))
    embedding_mod.reset_embedder_cache()
    yield
    embedding_mod.reset_embedder_cache()


@pytest.fixture(autouse=True)
def reset_active_turns():
    """D-055：「進行中的回答」登記在記憶體，每個測試前後清空，避免上一個測試留下的登記擋住下一個。"""
    from app.services import active_turns

    active_turns.reset()
    yield
    active_turns.reset()


@pytest.fixture(autouse=True)
def isolate_tesseract(monkeypatch):
    """
    P3-09 / #26：測試一律不執行本機真正的 Tesseract（即使 PO 電腦已安裝）。
    預設視為「未安裝」，並把外部程式呼叫換成會報錯的替身；需要 Tesseract 的測試自行換成假的執行器。
    """
    from app.services import ocr as ocr_mod

    def _forbidden_run(*args, **kwargs):
        raise AssertionError("測試期間不可執行外部 Tesseract 程式（請改用假的執行器）")

    monkeypatch.setattr(ocr_mod, "resolve_tesseract_cmd", lambda: None)
    monkeypatch.setattr(ocr_mod, "_run_command", _forbidden_run)
    ocr_mod.reset_tesseract_status_cache()
    yield
    ocr_mod.reset_tesseract_status_cache()
