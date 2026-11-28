"""
第二輪健檢修復（P-15 ~ P-21）回歸測試。
依硬性規範 #14：全部使用 Mock，不發出任何真實上游請求。
"""
import asyncio
import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.core.config import settings
from app.services import pdf as pdf_service
from app.services.keys_repository import BaseUrlOverrideError, resolve_effective_base_url
from app.services.rate_limiter import RateLimiterService


# ---------------------------------------------------------------------------
# P-15：自架類型金鑰（custom / openai）未綁定網址時可用請求端 base_url；雲端金鑰仍禁止覆蓋
# ---------------------------------------------------------------------------
def test_self_hosted_key_without_url_accepts_request_base_url_p15():
    key = SimpleNamespace(provider="openai", base_url=None)
    assert resolve_effective_base_url(key, "http://127.0.0.1:1234/v1") == "http://127.0.0.1:1234/v1"


def test_key_with_own_url_ignores_missing_request_url_p15():
    key = SimpleNamespace(provider="openai", base_url="http://127.0.0.1:1234/v1")
    assert resolve_effective_base_url(key, None) == "http://127.0.0.1:1234/v1"
    # 結尾斜線差異視為相同
    assert resolve_effective_base_url(key, "http://127.0.0.1:1234/v1/") == "http://127.0.0.1:1234/v1"


def test_cloud_key_still_rejects_request_base_url_p06_p15():
    key = SimpleNamespace(provider="gemini", base_url=None)
    with pytest.raises(BaseUrlOverrideError):
        resolve_effective_base_url(key, "http://127.0.0.1:1234/v1")


def test_key_with_own_url_rejects_different_request_url_p06_p15():
    key = SimpleNamespace(provider="custom", base_url="http://127.0.0.1:1234/v1")
    with pytest.raises(BaseUrlOverrideError):
        resolve_effective_base_url(key, "http://127.0.0.1:9999/v1")


# ---------------------------------------------------------------------------
# P-16：Live 模式下「測試連線」不得回報 Mock 成功
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_key_test_connection_live_mode_reports_unverified_p16():
    from app.api.keys import test_key_connection

    fake_key = SimpleNamespace(id=1, provider="gemini")

    class _Repo:
        def __init__(self, db):
            pass

        async def get_by_id(self, key_id, include_deleted=False):
            return fake_key

    with patch("app.api.keys.KeysRepository", _Repo), patch.object(settings, "LLM_MODE", "live"):
        res = await test_key_connection(1, db=None)
    assert res["status"] == "unverified"
    assert "不會實際呼叫" in res["message"]


@pytest.mark.asyncio
async def test_key_test_connection_mock_mode_still_ok_p16():
    from app.api.keys import test_key_connection

    fake_key = SimpleNamespace(id=1, provider="gemini")

    class _Repo:
        def __init__(self, db):
            pass

        async def get_by_id(self, key_id, include_deleted=False):
            return fake_key

    with patch("app.api.keys.KeysRepository", _Repo), patch.object(settings, "LLM_MODE", "mock"):
        res = await test_key_connection(1, db=None)
    assert res["status"] == "ok"


# ---------------------------------------------------------------------------
# P-17：429 依錯誤內容判斷視窗，不再一律視為每日額度用完
# ---------------------------------------------------------------------------
NOW = datetime.datetime(2026, 11, 28, 12, 0, 0, tzinfo=datetime.timezone.utc)


def _log(code=None, msg="", seconds_ago=3600):
    return SimpleNamespace(
        error_code=code,
        error_message=msg,
        created_at=NOW - datetime.timedelta(seconds=seconds_ago),
    )


def test_classify_429_per_day_p17():
    log = _log("QUOTA_EXHAUSTED", "quotaId: GenerateRequestsPerDayPerProjectPerModel-FreeTier")
    assert RateLimiterService.classify_429_window(log, NOW) == "rpd"


def test_classify_429_per_minute_even_if_quota_code_p17():
    log = _log("QUOTA_EXHAUSTED", "quotaId: GenerateRequestsPerMinutePerProjectPerModel-FreeTier")
    assert RateLimiterService.classify_429_window(log, NOW) == "rpm"


def test_classify_429_tokens_per_minute_p17():
    log = _log("RATE_LIMITED", "Rate limit: input tokens per minute exceeded")
    assert RateLimiterService.classify_429_window(log, NOW) == "tpm"


def test_classify_429_unknown_old_event_is_ignored_p17():
    log = _log("RATE_LIMITED", "429 Too Many Requests", seconds_ago=3600)
    assert RateLimiterService.classify_429_window(log, NOW) is None


def test_classify_429_unknown_recent_event_is_rpm_p17():
    log = _log("RATE_LIMITED", "429 Too Many Requests", seconds_ago=10)
    assert RateLimiterService.classify_429_window(log, NOW) == "rpm"


# ---------------------------------------------------------------------------
# P-18：仍在執行中的 PDF 解析數量達上限時拒絕新的解析，且名額會正確釋放
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_pdf_parser_busy_rejects_and_releases_slots_p18(tmp_path):
    fake_pdf = tmp_path / "x.pdf"
    fake_pdf.write_bytes(b"%PDF-1.4\n")

    def fake_extract(file_path: Path, max_pages: int, scan_avg_chars: int):
        return {"pages": [], "stats": {"page_count": 0, "char_count": 0, "is_scanned_suspected": False}}

    with patch.object(pdf_service, "_active_parses", pdf_service.MAX_CONCURRENT_PDF_PARSES):
        with pytest.raises(pdf_service.PDFParserBusyError):
            await pdf_service.extract_pdf(fake_pdf)

    # 名額未滿時可正常解析，且結束後名額歸還
    with patch.object(pdf_service, "extract_pdf_sync", fake_extract):
        before = pdf_service.get_active_pdf_parses()
        await pdf_service.extract_pdf(fake_pdf)
        assert pdf_service.get_active_pdf_parses() == before


@pytest.mark.asyncio
async def test_pdf_timeout_keeps_slot_until_thread_finishes_p18(tmp_path):
    fake_pdf = tmp_path / "slow.pdf"
    fake_pdf.write_bytes(b"%PDF-1.4\n")
    import threading

    gate = threading.Event()

    def slow_extract(file_path: Path, max_pages: int, scan_avg_chars: int):
        gate.wait(timeout=5)
        return {"pages": [], "stats": {"page_count": 0, "char_count": 0, "is_scanned_suspected": False}}

    before = pdf_service.get_active_pdf_parses()
    with patch.object(pdf_service, "extract_pdf_sync", slow_extract):
        with pytest.raises(pdf_service.PDFUnreadableError):
            await pdf_service.extract_pdf(fake_pdf, timeout_seconds=0.2)
        # 逾時後執行緒仍在跑，名額尚未歸還
        assert pdf_service.get_active_pdf_parses() == before + 1
        gate.set()
        for _ in range(50):
            if pdf_service.get_active_pdf_parses() == before:
                break
            await asyncio.sleep(0.05)
    assert pdf_service.get_active_pdf_parses() == before


# ---------------------------------------------------------------------------
# P-21：測試中未替換的全域正式資料庫 session 一律被封鎖
# ---------------------------------------------------------------------------
def test_production_db_session_is_blocked_in_tests_p21():
    import app.api.chat as chat_module
    import app.core.database as database_module

    for module in (chat_module, database_module):
        with pytest.raises(RuntimeError, match="禁止使用正式資料庫"):
            module.AsyncSessionLocal()
