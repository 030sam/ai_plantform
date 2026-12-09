"""
D-056：start.bat 等系統就緒後才開啟瀏覽器（scripts/launcher.py）

只測輪詢邏輯與本機 HTTP 判斷，不啟動真實的後端／前端，也不開瀏覽器。
"""
import importlib
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

TESTS_DIR = Path(__file__).resolve().parent
SCRIPTS_DIR = TESTS_DIR.parent.parent / "scripts"


@pytest.fixture
def launcher(monkeypatch, tmp_path):
    # launcher.py 匯入時會 os.chdir 到 AI_platform；monkeypatch.chdir 會在測試結束時還原工作目錄
    monkeypatch.chdir(tmp_path)
    monkeypatch.syspath_prepend(str(SCRIPTS_DIR))
    module = importlib.import_module("launcher")
    return module


class _FakeProc:
    def __init__(self, exited: bool = False):
        self._exited = exited

    def poll(self):
        return 1 if self._exited else None


def _serve(status: int):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            self.send_response(status)
            self.end_headers()
            self.wfile.write(b"x")

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}/"


def test_t56_01_waits_until_all_targets_ready(launcher, monkeypatch):
    """T-56-01：後端前兩次輪詢未就緒，第三次就緒後才回傳 True。"""
    calls = {"be": 0}

    def fake(url, require_ok=False, timeout=2.0):
        if url == "be":
            calls["be"] += 1
            return calls["be"] >= 3
        return True

    monkeypatch.setattr(launcher, "is_url_responding", fake)
    targets = [("後端", "be", True), ("前端", "fe", False)]
    assert launcher.wait_until_ready(targets, timeout=5, procs=[_FakeProc()], interval=0) is True
    assert calls["be"] == 3


def test_t56_02_timeout_returns_false(launcher, monkeypatch, capsys):
    """T-56-02：逾時仍未就緒時回傳 False，並提示手動開啟網址。"""
    monkeypatch.setattr(launcher, "is_url_responding", lambda url, require_ok=False, timeout=2.0: False)
    targets = [("前端", "fe", False)]
    assert launcher.wait_until_ready(targets, timeout=0, procs=[], interval=0) is False
    out = capsys.readouterr().out
    assert "仍未就緒" in out
    assert launcher.FRONTEND_URL in out


def test_t56_03_process_exited_returns_false(launcher, monkeypatch, capsys):
    """T-56-03：後端或前端程序已結束時不再等待、不開瀏覽器。"""
    monkeypatch.setattr(launcher, "is_url_responding", lambda url, require_ok=False, timeout=2.0: False)
    targets = [("後端", "be", True)]
    assert launcher.wait_until_ready(targets, timeout=60, procs=[_FakeProc(exited=True)], interval=0) is False
    assert "程序已結束" in capsys.readouterr().out


def test_t56_04_is_url_responding_status_rules(launcher):
    """T-56-04：前端任何 HTTP 回應都算就緒；後端健康檢查必須 2xx；連不上算未就緒。"""
    ok_server, ok_url = _serve(200)
    err_server, err_url = _serve(503)
    try:
        assert launcher.is_url_responding(ok_url, require_ok=True) is True
        assert launcher.is_url_responding(err_url, require_ok=False) is True
        assert launcher.is_url_responding(err_url, require_ok=True) is False
    finally:
        for server in (ok_server, err_server):
            server.shutdown()
            server.server_close()
    # 伺服器關閉後同一個埠已無人監聽
    assert launcher.is_url_responding(ok_url, timeout=0.5) is False
