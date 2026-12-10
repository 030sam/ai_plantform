"""
第三階段模組 C：掃描檔 OCR 測試 T-P3-20 ~ T-P3-28（D-042）。

- 一律不執行真正的 Tesseract（conftest 的 isolate_tesseract 預設為「未安裝」），需要時換成假的執行器。
- 一律不呼叫真正的模型（#14）：Tesseract 流程把 FakeProvider.acompletion 換成會報錯的替身；
  視覺模型流程使用 FakeProvider，並檢查每頁一次呼叫、usage_logs 筆數與 estimate_digest（#23、#24）。
- 斷言回應與 log 不含 OCR 文字（#22），頁面圖片不寫入儲存區（#21）。
"""
import asyncio
import logging
import subprocess
import time
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pymupdf
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.core.crypto import get_crypto_service
from app.core.database import Base, get_db
from app.main import app
from app.models.api_keys import APIKey
from app.models.attachments import Attachment
from app.models.conversations import Conversation
from app.models.usage_logs import UsageLog
from app.services import ocr as ocr_mod
from app.services.fake_provider import FakeProvider
from app.services.llm import LLMService
from app.services.map_reduce import MapReduceEngine
from app.services.ocr import (
    VISION_OCR_SYSTEM_PROMPT,
    OcrNotNeededError,
    OcrTooManyPagesError,
    _parse_tsv_confidence,
    build_vision_ocr_messages,
    clean_ocr_text,
    compute_ocr_digest,
    merge_ocr_results,
    normalize_vision_text,
    select_ocr_pages,
    tesseract_page_sync,
    tesseract_status,
)
from app.services.ocr import resolve_tesseract_cmd as real_resolve_tesseract_cmd
from app.services.pdf import (
    MAX_CONCURRENT_PDF_PARSES,
    _release_parse_slot,
    _try_acquire_parse_slot,
    analyze_extracted_pages,
    get_active_pdf_parses,
)
from app.services.storage import StorageService

FAKE_CMD = r"C:\Fake\Tesseract-OCR\tesseract.exe"
OCR_MARKER = "鯨豚保育"  # 只出現在 OCR 結果中，用來檢查回應與 log 不含 OCR 文字
VISION_MARKER = "模擬 OCR 辨識文字"  # FakeProvider 視覺 OCR 回應的固定文字
PLAIN_KEY = "AIzaOcrVisionKey4321"
MODEL = "gemini-3.5-flash-lite"

FAKE_TSV = (
    "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
    "4\t1\t1\t1\t1\t0\t0\t0\t10\t10\t-1\t\n"
    "5\t1\t1\t1\t1\t1\t0\t0\t10\t10\t90\t鯨豚\n"
    "5\t1\t1\t1\t1\t2\t0\t0\t10\t10\t80\t保育\n"
)


# ---------------------------------------------------------------------------
# 共用工具
# ---------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def _ocr_default_settings(monkeypatch):
    """固定 OCR 相關設定為預設值，避免受本機 .env 影響。"""
    monkeypatch.setattr(settings, "TESSERACT_CMD", "")
    monkeypatch.setattr(settings, "OCR_LANGS", "chi_tra+eng")
    monkeypatch.setattr(settings, "MAX_OCR_PAGES", 50)
    monkeypatch.setattr(settings, "OCR_PAGE_TIMEOUT_SECONDS", 60)
    monkeypatch.setattr(settings, "OCR_RENDER_DPI", 200)
    monkeypatch.setattr(settings, "OCR_VISION_DPI", 150)
    monkeypatch.setattr(settings, "OCR_VISION_INPUT_TOKENS_PER_PAGE", 1800)
    monkeypatch.setattr(settings, "OCR_VISION_OUTPUT_TOKENS_PER_PAGE", 1500)
    monkeypatch.setattr(settings, "PDF_SCAN_AVG_CHARS", 50)
    ocr_mod.reset_tesseract_status_cache()


def _png_bytes(size: int = 40) -> bytes:
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, size, size), 0)
    pix.clear_with(200)
    return pix.tobytes("png")


def _make_scanned_pdf(variant: str = "甲", image_pages: int = 3) -> bytes:
    """第 1 頁是一般文字頁（約 60 字、無影像），其後是只有影像、沒有文字的掃描頁。"""
    doc = pymupdf.open()
    page = doc.new_page()
    lines = [f"混合文件{variant}的一般文字頁面內容不需要做文字辨識", "這一頁的文字可以直接抽取出來使用", "第三行文字確保字數超過掃描門檻"]
    y = 60
    for line in lines:
        page.insert_text((40, y), line, fontname="china-t", fontsize=11)
        y += 18
    png = _png_bytes()
    for _ in range(image_pages):
        p = doc.new_page()
        p.insert_image(pymupdf.Rect(50, 50, 400, 400), stream=png)
    data = doc.tobytes()
    doc.close()
    return data


def _make_text_pdf() -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    y = 60
    for _ in range(6):
        page.insert_text((40, y), "這是一份一般文字型的 PDF 文件內容，每一行都有足夠的文字", fontname="china-t", fontsize=11)
        y += 18
    data = doc.tobytes()
    doc.close()
    return data


def _default_page_text(k: int) -> str:
    # Tesseract 常在中文字之間插入空白，清理後應消失
    return f"{OCR_MARKER} 計 畫 掃 描 第{k}張：" + "本頁為掃描影像經過文字辨識後的內容。" * 4 + "\n"


class FakeTesseract:
    """假的 Tesseract 執行器：回應 --version／--list-langs，辨識時寫出 out.txt 與 out.tsv。"""

    def __init__(self, langs=("chi_tra", "eng", "osd"), text_fn=None, timeout_calls=(), fail_calls=(), on_call=None):
        self.langs = list(langs)
        self.text_fn = text_fn or _default_page_text
        self.timeout_calls = set(timeout_calls)
        self.fail_calls = set(fail_calls)
        self.on_call = on_call
        self.ocr_calls = []
        self.tmp_dirs = []
        self.kwargs = []

    def __call__(self, args, **kwargs):
        if len(args) == 2 and args[1] == "--version":
            return SimpleNamespace(returncode=0, stdout=b"tesseract v5.4.0.20240606\n leptonica-1.84.1\n", stderr=b"")
        if len(args) == 2 and args[1] == "--list-langs":
            out = 'List of available languages in "C:\\Program Files\\Tesseract-OCR/tessdata/" (3):\n' + "\n".join(self.langs) + "\n"
            return SimpleNamespace(returncode=0, stdout=out.encode("utf-8"), stderr=b"")
        img, out_base = Path(args[1]), Path(args[2])
        assert img.exists(), "Tesseract 執行時圖片必須存在於暫存資料夾"
        assert img.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
        self.ocr_calls.append(list(args))
        self.tmp_dirs.append(img.parent)
        self.kwargs.append(kwargs)
        k = len(self.ocr_calls)
        if self.on_call is not None:
            self.on_call(k)
        if k in self.timeout_calls:
            raise subprocess.TimeoutExpired(cmd=args, timeout=kwargs.get("timeout"))
        if k in self.fail_calls:
            return SimpleNamespace(returncode=1, stdout=b"", stderr=b"error")
        Path(str(out_base) + ".txt").write_text(self.text_fn(k), encoding="utf-8")
        Path(str(out_base) + ".tsv").write_text(FAKE_TSV, encoding="utf-8")
        return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")


def _install_fake_tesseract(monkeypatch, **kwargs) -> FakeTesseract:
    fake = FakeTesseract(**kwargs)
    monkeypatch.setattr(ocr_mod, "resolve_tesseract_cmd", lambda: FAKE_CMD)
    monkeypatch.setattr(ocr_mod, "_run_command", fake)
    ocr_mod.reset_tesseract_status_cache()
    return fake


def _app_loggers_containing(caplog, marker: str) -> list[str]:
    """
    #22：回傳「本專案（app.*）」中訊息含有 marker 的 logger 名稱。
    第三方套件（例如 LiteLLM 的 token_counter）在 DEBUG 等級會印出計算 Token 的文字；
    正式執行時 root logger 為 WARNING，這些 DEBUG 訊息不會輸出，因此只檢查本專案的 log。
    """
    return sorted({r.name for r in caplog.records if r.name.startswith("app") and marker in r.getMessage()})


def _parse_sse_events(raw_text: str) -> list[dict]:
    import json

    events = []
    for block in raw_text.replace("\r\n", "\n").split("\n\n"):
        if not block.strip():
            continue
        evt_name = "message"
        data_lines = []
        for line in block.splitlines():
            if line.startswith("event:"):
                evt_name = line[6:].strip()
            elif line.startswith("data:"):
                data_lines.append(line[5:].strip())
        if data_lines:
            events.append({"event": evt_name, "data": json.loads("\n".join(data_lines))})
    return events


@asynccontextmanager
async def _api_env(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "STORAGE_DIR", str(tmp_path / "storage"))
    engine = create_async_engine(f"sqlite+aiosqlite:///{(tmp_path / 'p3ocr.db').as_posix()}", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_maker = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async def override_get_db():
        async with session_maker() as s:
            yield s

    app.dependency_overrides[get_db] = override_get_db
    try:
        async with session_maker() as db:
            key = APIKey(
                alias="OCR測試Key",
                provider="gemini",
                encrypted_key=get_crypto_service().encrypt(PLAIN_KEY),
                key_last4="4321",
                billing_mode="free",
            )
            conv = Conversation(title="掃描檔 OCR 測試")
            db.add_all([key, conv])
            await db.commit()
            await db.refresh(key)
            await db.refresh(conv)
        yield SimpleNamespace(session_maker=session_maker, key_id=key.id, conv_id=conv.id)
    finally:
        app.dependency_overrides.pop(get_db, None)
        await engine.dispose()


async def _upload(client, conv_id: int, pdf: bytes, name: str = "scan.pdf") -> dict:
    up = await client.post(
        f"/api/conversations/{conv_id}/attachments",
        files={"file": (name, pdf, "application/pdf")},
    )
    assert up.status_code == 201, up.text
    return up.json()


async def _relpath(session_maker, att_id: int) -> str:
    async with session_maker() as db:
        att = await db.get(Attachment, att_id)
        return att.storage_relpath


def _summary_body(key_id: int) -> dict:
    return {"api_key_id": key_id, "model": MODEL, "action_id": "summary"}


def _vision_body(key_id: int, model: str = MODEL, **extra) -> dict:
    return {"engine": "vision", "api_key_id": key_id, "model": model, **extra}


# ---------------------------------------------------------------------------
# T-P3-20：Tesseract 偵測（未安裝／就緒／缺語言檔／無法執行、快取、路徑尋找）
# ---------------------------------------------------------------------------
def test_tesseract_status_detection_and_cache_tp3_20(monkeypatch, tmp_path):
    # 預設（conftest）：找不到 Tesseract
    st = tesseract_status(refresh=True)
    assert st["ready"] is False
    assert st["reason"] == "not_installed"
    assert st["path"] is None
    assert "ocr-setup-windows.md" in st["hint"]
    assert st["required_langs"] == ["chi_tra", "eng"]

    # 就緒
    fake = _install_fake_tesseract(monkeypatch)
    st = tesseract_status()
    assert st["ready"] is True
    assert st["reason"] is None
    assert st["path"] == FAKE_CMD
    assert st["version"].startswith("tesseract v5")
    assert set(st["langs"]) == {"chi_tra", "eng", "osd"}
    assert st["missing_langs"] == []

    # 60 秒快取：語言檔改變後，未 refresh 仍回快取；refresh 後偵測到缺少 chi_tra
    fake.langs = ["eng", "osd"]
    assert tesseract_status()["ready"] is True
    st = tesseract_status(refresh=True)
    assert st["ready"] is False
    assert st["reason"] == "lang_missing"
    assert st["missing_langs"] == ["chi_tra"]
    assert "chi_tra" in st["hint"]

    # 找到執行檔但無法執行
    def _broken(*args, **kwargs):
        raise OSError("broken")

    monkeypatch.setattr(ocr_mod, "_run_command", _broken)
    st = tesseract_status(refresh=True)
    assert st["ready"] is False
    assert st["reason"] == "not_runnable"
    assert st["path"] == FAKE_CMD

    # 路徑尋找：TESSERACT_CMD 設定 → PATH → Windows 預設位置
    exe = tmp_path / "tesseract.exe"
    exe.write_bytes(b"")
    monkeypatch.setattr(settings, "TESSERACT_CMD", f'"{exe}"')
    assert real_resolve_tesseract_cmd() == str(exe)
    monkeypatch.setattr(settings, "TESSERACT_CMD", str(tmp_path / "missing" / "tesseract.exe"))
    assert real_resolve_tesseract_cmd() is None

    monkeypatch.setattr(settings, "TESSERACT_CMD", "")
    monkeypatch.setattr(ocr_mod.shutil, "which", lambda name: None)
    monkeypatch.setattr(ocr_mod, "WINDOWS_DEFAULT_TESSERACT_PATHS", (str(tmp_path / "nope.exe"), str(exe)))
    assert real_resolve_tesseract_cmd() == str(exe)
    monkeypatch.setattr(ocr_mod, "WINDOWS_DEFAULT_TESSERACT_PATHS", (str(tmp_path / "nope.exe"),))
    assert real_resolve_tesseract_cmd() is None
    monkeypatch.setattr(ocr_mod.shutil, "which", lambda name: "/usr/bin/tesseract")
    assert real_resolve_tesseract_cmd() == "/usr/bin/tesseract"


# ---------------------------------------------------------------------------
# T-P3-21：OCR 頁面選擇與掃描檔統計
# ---------------------------------------------------------------------------
def test_select_ocr_pages_and_scan_stats_tp3_21(monkeypatch):
    sidecar = {
        "pages": [
            {"n": 1, "text": "文" * 200, "char_count": 200, "has_images": True},  # 文字足夠
            {"n": 2, "text": "", "char_count": 0, "has_images": True},  # 掃描頁
            {"n": 3, "text": "abc", "char_count": 3, "has_images": False},  # 空白頁（沒有影像）
            {"n": 4, "text": "x" * 5, "char_count": 5, "has_images": True, "source": "ocr"},  # 已 OCR
            {"n": 5, "text": "", "char_count": 0, "has_images": True},  # 掃描頁
        ]
    }
    assert select_ocr_pages(sidecar) == [2, 5]

    monkeypatch.setattr(settings, "MAX_OCR_PAGES", 1)
    with pytest.raises(OcrTooManyPagesError) as exc_info:
        select_ocr_pages(sidecar)
    assert exc_info.value.code == "OCR_TOO_MANY_PAGES"
    assert exc_info.value.details == {"pages": 2, "max_pages": 1}
    monkeypatch.setattr(settings, "MAX_OCR_PAGES", 50)

    with pytest.raises(OcrNotNeededError) as exc_info:
        select_ocr_pages({"pages": [sidecar["pages"][0], sidecar["pages"][2], sidecar["pages"][3]]})
    assert exc_info.value.code == "OCR_NOT_NEEDED"

    stats = analyze_extracted_pages(sidecar["pages"], scan_avg_chars=50)
    assert stats["ocr_candidate_pages"] == 2
    assert stats["ocr_done_pages"] == 1
    assert stats["is_scanned_suspected"] is True
    assert "已對 1 頁執行 OCR" in stats["scan_note"]

    fresh = [{**p, "source": None} for p in sidecar["pages"]]
    stats = analyze_extracted_pages(fresh, scan_avg_chars=50)
    assert stats["ocr_candidate_pages"] == 3
    assert stats["ocr_done_pages"] == 0
    assert "可先執行 OCR" in stats["scan_note"]
    assert "不支援 OCR" not in stats["scan_note"]


# ---------------------------------------------------------------------------
# T-P3-22：文字清理、TSV 信心值、單頁 Tesseract（暫存檔一律刪除）
# ---------------------------------------------------------------------------
def test_clean_text_confidence_and_page_sync_tp3_22(monkeypatch):
    assert clean_ocr_text("掃 描 文 件\n\n\n\nABC def  \n第 2 頁") == "掃描文件\n\nABC def\n第 2 頁"
    assert clean_ocr_text("測試 ， 完成") == "測試，完成"
    assert clean_ocr_text("   ") == ""
    assert _parse_tsv_confidence(FAKE_TSV) == 85.0
    assert _parse_tsv_confidence("") is None
    assert _parse_tsv_confidence(FAKE_TSV.splitlines()[0]) is None

    png = _png_bytes()
    fake = FakeTesseract(timeout_calls={2}, fail_calls={3})
    monkeypatch.setattr(ocr_mod, "_run_command", fake)

    res = tesseract_page_sync(png, FAKE_CMD, "chi_tra+eng", 7)
    assert res["error"] is None
    assert res["confidence"] == 85.0
    assert res["text"].startswith(f"{OCR_MARKER}計畫掃描第1張：")
    assert "計 畫" not in res["text"]
    args = fake.ocr_calls[0]
    assert args[0] == FAKE_CMD
    assert args[3:] == ["-l", "chi_tra+eng", "--psm", "3", "txt", "tsv"]
    assert fake.kwargs[0]["timeout"] == 7
    assert fake.kwargs[0]["capture_output"] is True

    # 逾時與執行失敗：回傳錯誤、不拋例外
    res = tesseract_page_sync(png, FAKE_CMD, "chi_tra+eng", 7)
    assert res == {"text": "", "confidence": None, "error": "timeout"}
    res = tesseract_page_sync(png, FAKE_CMD, "chi_tra+eng", 7)
    assert res == {"text": "", "confidence": None, "error": "run_failed"}

    # #21：頁面圖片只在暫存資料夾，結束後（含逾時、失敗）一律刪除
    assert len(fake.tmp_dirs) == 3
    for d in fake.tmp_dirs:
        assert not d.exists()


# ---------------------------------------------------------------------------
# T-P3-23：合併 OCR 結果（失敗頁可重試、只覆蓋較長文字、統計重算）
# ---------------------------------------------------------------------------
def test_merge_ocr_results_tp3_23():
    sidecar = {
        "pages": [
            {"n": 1, "text": "文" * 60, "char_count": 60, "has_images": False},
            {"n": 2, "text": "", "char_count": 0, "has_images": True},
            {"n": 3, "text": "", "char_count": 0, "has_images": True},
            {"n": 4, "text": "", "char_count": 0, "has_images": True},
            {"n": 5, "text": "原" * 30, "char_count": 30, "has_images": True},
        ],
        "stats": {"is_scanned_suspected": True},
    }
    results = {
        2: {"text": "辨" * 80, "confidence": 88.0, "error": None},
        3: {"text": "", "confidence": None, "error": None},  # 成功但整頁無字
        4: {"text": "", "confidence": None, "error": "timeout"},  # 失敗
        5: {"text": "短" * 10, "confidence": 70.0, "error": None},  # OCR 比原文短，保留原文
    }
    merged = merge_ocr_results(sidecar, results, "tesseract")
    pages = {p["n"]: p for p in merged["pages"]}

    assert pages[1]["source"] == "text"
    assert "ocr_engine" not in pages[1]
    assert pages[2]["source"] == "ocr"
    assert pages[2]["char_count"] == 80
    assert pages[2]["ocr_engine"] == "tesseract"
    assert pages[2]["ocr_confidence"] == 88.0
    assert pages[3]["source"] == "ocr"
    assert pages[3]["char_count"] == 0
    assert pages[4]["source"] == "text"  # 失敗頁維持原狀，之後可再次 OCR
    assert "ocr_engine" not in pages[4]
    assert pages[5]["text"] == "原" * 30
    assert pages[5]["source"] == "ocr"

    ocr_stats = merged["stats"]["ocr"]
    assert ocr_stats == {
        "engine": "tesseract",
        "model": None,
        "pages": [2, 5],
        "failed_pages": [4],
        "avg_confidence": 79.0,
    }
    assert merged["stats"]["ocr_done_pages"] == 3
    assert merged["stats"]["ocr_candidate_pages"] == 1
    assert select_ocr_pages(merged) == [4]
    # 原本的 sidecar 不被改動
    assert sidecar["pages"][1]["char_count"] == 0
    assert "source" not in sidecar["pages"][1]

    vision = merge_ocr_results(sidecar, {2: {"text": "視" * 80, "confidence": None, "error": None}}, "vision", model=MODEL)
    assert vision["stats"]["ocr"]["model"] == MODEL
    assert vision["stats"]["ocr"]["avg_confidence"] is None
    assert normalize_vision_text("  （本頁無文字）\n") == ""

    # 視覺 OCR 訊息：圖片以 data URL 放在 user 內容，頁碼以標籤標示（#25）
    msgs = build_vision_ocr_messages(_png_bytes(), 2, 3)
    assert msgs[0] == {"role": "system", "content": VISION_OCR_SYSTEM_PROMPT}
    assert msgs[1]["role"] == "user"
    assert msgs[1]["content"][0]["text"].startswith('<ocr_page page="2" total="3">')
    assert msgs[1]["content"][1]["image_url"]["url"].startswith("data:image/png;base64,")

    d1 = compute_ocr_digest("a" * 64, "vision", [2, 3], 1, MODEL, {"input_high": 10})
    assert d1.startswith("sha256:")
    assert d1 == compute_ocr_digest("a" * 64, "vision", [2, 3], 1, MODEL, {"input_high": 10})
    assert d1 != compute_ocr_digest("a" * 64, "vision", [2, 3], 1, "gemini-2.5-flash", {"input_high": 10})
    assert d1 != compute_ocr_digest("a" * 64, "vision", [2], 1, MODEL, {"input_high": 10})


# ---------------------------------------------------------------------------
# T-P3-24：Tesseract 完整流程（掃描檔 422 → OCR → 摘要預估 200），不呼叫模型
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_tesseract_ocr_api_flow_tp3_24(tmp_path, monkeypatch, caplog):
    fake = _install_fake_tesseract(monkeypatch)
    async with _api_env(tmp_path, monkeypatch) as env:
        with patch.object(FakeProvider, "acompletion", side_effect=AssertionError("Tesseract OCR 不可呼叫模型")), \
             caplog.at_level(logging.DEBUG):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                up = await _upload(client, env.conv_id, _make_scanned_pdf())
                analysis = up["analysis"]
                assert analysis["is_scanned_suspected"] is True
                assert analysis["ocr_candidate_pages"] == 3
                assert analysis["ocr_done_pages"] == 0
                assert "可先執行 OCR" in analysis["scan_note"]
                att_id = up["id"]

                # 掃描檔：摘要預估 422，並告知可以 OCR
                r = await client.post(f"/api/attachments/{att_id}/estimate", json=_summary_body(env.key_id))
                assert r.status_code == 422
                err = r.json()["detail"]["error"]
                assert err["code"] == "PDF_SCANNED_SUSPECTED"
                assert err["details"]["ocr_available"] is True

                st = await client.get("/api/ocr/status")
                assert st.status_code == 200
                st_body = st.json()
                assert st_body["default_engine"] == "tesseract"
                assert st_body["engines"] == ["tesseract", "vision"]
                assert st_body["tesseract"]["ready"] is True
                assert st_body["max_pages"] == 50

                est = await client.post(f"/api/attachments/{att_id}/ocr/estimate", json={"engine": "tesseract"})
                assert est.status_code == 200, est.text
                est_body = est.json()
                assert est_body["pages"] == [2, 3, 4]
                assert est_body["page_count"] == 3
                assert est_body["requires_confirmation"] is False
                assert est_body["vision"] is None
                assert est_body["estimated_seconds"] == 12
                assert est_body["estimate_digest"].startswith("sha256:")

                # 先放一個舊的檢索索引，OCR 後必須刪除（內容已改變）
                relpath = await _relpath(env.session_maker, att_id)
                storage = StorageService()
                await storage.write_index_sidecar(relpath, {"v": "old", "passages": []})
                index_abs = storage.resolve_safe_path(storage.get_index_relpath(relpath))
                assert index_abs.exists()

                run = await client.post(f"/api/attachments/{att_id}/ocr", json={"engine": "tesseract"})
                assert run.status_code == 200
                events = _parse_sse_events(run.text)
                assert events[0]["event"] == "meta"
                assert events[0]["data"] == {"engine": "tesseract", "total": 3, "pages": [2, 3, 4]}
                progress = [e["data"] for e in events if e["event"] == "progress"]
                assert [(p["page"], p["status"]) for p in progress] == [
                    (2, "start"), (2, "done"), (3, "start"), (3, "done"), (4, "start"), (4, "done"),
                ]
                done = events[-1]
                assert done["event"] == "done"
                assert done["data"]["analysis"]["is_scanned_suspected"] is False
                assert done["data"]["analysis"]["ocr_done_pages"] == 3
                assert done["data"]["analysis"]["ocr_engine"] == "tesseract"
                assert done["data"]["ocr"]["pages"] == [2, 3, 4]
                assert done["data"]["ocr"]["failed_pages"] == []
                assert done["data"]["ocr"]["avg_confidence"] == 85.0
                assert OCR_MARKER not in run.text  # #22

                assert len(fake.ocr_calls) == 3
                assert all(not d.exists() for d in fake.tmp_dirs)  # #21
                assert not index_abs.exists()
                assert get_active_pdf_parses() == 0

                sidecar = await storage.read_json_sidecar(relpath)
                pages = {p["n"]: p for p in sidecar["pages"]}
                assert pages[1]["source"] == "text"
                for n in (2, 3, 4):
                    assert pages[n]["source"] == "ocr"
                    assert pages[n]["ocr_engine"] == "tesseract"
                    assert pages[n]["text"].startswith(f"{OCR_MARKER}計畫掃描第")
                assert list((tmp_path / "storage").rglob("*.png")) == []

                # OCR 後可以正常預估摘要
                r2 = await client.post(f"/api/attachments/{att_id}/estimate", json=_summary_body(env.key_id))
                assert r2.status_code == 200, r2.text
                assert OCR_MARKER not in r2.text

                # 已全部 OCR：不需要再做
                again = await client.post(f"/api/attachments/{att_id}/ocr/estimate", json={"engine": "tesseract"})
                assert again.status_code == 422
                assert again.json()["detail"]["error"]["code"] == "OCR_NOT_NEEDED"

        assert _app_loggers_containing(caplog, OCR_MARKER) == []


@pytest.mark.asyncio
async def test_tesseract_ocr_does_not_block_other_apis_ac_c2(tmp_path, monkeypatch):
    """AC-C2（比照 T-P2-12）：Tesseract 逐頁在 threadpool 執行，OCR 期間 /api/health 仍可即時回應。"""

    def _slow_text(k: int) -> str:
        time.sleep(0.25)  # 模擬每頁辨識需要一段時間（在 threadpool 執行緒中）
        return _default_page_text(k)

    _install_fake_tesseract(monkeypatch, text_fn=_slow_text)
    async with _api_env(tmp_path, monkeypatch) as env:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            up = await _upload(client, env.conv_id, _make_scanned_pdf())
            baseline = []
            for _ in range(3):
                t0 = time.perf_counter()
                assert (await client.get("/api/health")).status_code == 200
                baseline.append((time.perf_counter() - t0) * 1000)

            ocr_done = asyncio.Event()
            latencies: list[float] = []
            result: dict = {}

            async def run_ocr():
                try:
                    result["resp"] = await client.post(f"/api/attachments/{up['id']}/ocr", json={"engine": "tesseract"})
                finally:
                    ocr_done.set()

            async def poll_health():
                while not ocr_done.is_set():
                    t0 = time.perf_counter()
                    resp = await client.get("/api/health")
                    latencies.append((time.perf_counter() - t0) * 1000)
                    assert resp.status_code == 200
                    await asyncio.sleep(0.01)

            await asyncio.gather(run_ocr(), poll_health())

    assert _parse_sse_events(result["resp"].text)[-1]["event"] == "done"
    assert len(latencies) >= 3, "OCR 期間應成功送出多次 /api/health"
    avg_base = sum(baseline) / len(baseline)
    assert max(latencies) < max(250.0, avg_base * 20 + 50.0)


# ---------------------------------------------------------------------------
# T-P3-25：Tesseract 未就緒、解析名額已滿、中途中止不寫回
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_tesseract_not_ready_busy_and_abort_tp3_25(tmp_path, monkeypatch):
    async with _api_env(tmp_path, monkeypatch) as env:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            up = await _upload(client, env.conv_id, _make_scanned_pdf())
            att_id = up["id"]
            relpath = await _relpath(env.session_maker, att_id)
            storage = StorageService()

            # D-042 之前建立的 sidecar 沒有 OCR 欄位：列表時依頁面重算，舊附件也能顯示 OCR 按鈕
            old = await storage.read_json_sidecar(relpath)
            old["stats"] = {
                k: v for k, v in old["stats"].items() if k not in ("ocr_candidate_pages", "ocr_done_pages")
            }
            old["stats"]["scan_note"] = "3／4 頁幾乎沒有文字，可能是掃描檔；本系統不支援 OCR"
            await storage.write_json_sidecar(relpath, old)
            listed = (await client.get(f"/api/conversations/{env.conv_id}/attachments")).json()
            assert listed[0]["analysis"]["ocr_candidate_pages"] == 3
            assert "可先執行 OCR" in listed[0]["analysis"]["scan_note"]
            r = await client.post(f"/api/attachments/{att_id}/estimate", json=_summary_body(env.key_id))
            assert r.json()["detail"]["error"]["details"]["ocr_available"] is True
            before = await storage.read_json_sidecar(relpath)

            # 未安裝：預估與執行都在 SSE 之前回 422，附安裝指引
            st = (await client.get("/api/ocr/status")).json()
            assert st["tesseract"]["ready"] is False
            r = await client.post(f"/api/attachments/{att_id}/ocr/estimate", json={"engine": "tesseract"})
            assert r.status_code == 422
            err = r.json()["detail"]["error"]
            assert err["code"] == "OCR_ENGINE_NOT_READY"
            assert err["details"]["reason"] == "not_installed"
            assert "ocr-setup-windows.md" in err["message"]
            r = await client.post(f"/api/attachments/{att_id}/ocr", json={"engine": "tesseract"})
            assert r.status_code == 422
            assert r.json()["detail"]["error"]["code"] == "OCR_ENGINE_NOT_READY"

            # 缺少繁體中文語言檔（refresh=true 略過 60 秒快取）
            fake_missing = FakeTesseract(langs=("eng", "osd"))
            monkeypatch.setattr(ocr_mod, "resolve_tesseract_cmd", lambda: FAKE_CMD)
            monkeypatch.setattr(ocr_mod, "_run_command", fake_missing)
            st = (await client.get("/api/ocr/status")).json()
            assert st["tesseract"]["reason"] == "not_installed"  # 仍是快取
            st = (await client.get("/api/ocr/status?refresh=true")).json()
            assert st["tesseract"]["reason"] == "lang_missing"
            r = await client.post(f"/api/attachments/{att_id}/ocr/estimate", json={"engine": "tesseract"})
            assert r.status_code == 422
            err = r.json()["detail"]["error"]
            assert err["details"]["reason"] == "lang_missing"
            assert err["details"]["missing_langs"] == ["chi_tra"]

            # 解析名額已滿（P-18）：SSE 回 PDF_PARSER_BUSY，不執行任何頁面
            fake = _install_fake_tesseract(monkeypatch)
            acquired = 0
            try:
                for _ in range(MAX_CONCURRENT_PDF_PARSES):
                    assert _try_acquire_parse_slot()
                    acquired += 1
                r = await client.post(f"/api/attachments/{att_id}/ocr", json={"engine": "tesseract"})
                assert r.status_code == 200
                events = _parse_sse_events(r.text)
                assert events[-1]["event"] == "error"
                assert events[-1]["data"]["error"]["code"] == "PDF_PARSER_BUSY"
                assert fake.ocr_calls == []
            finally:
                for _ in range(acquired):
                    _release_parse_slot()
            assert get_active_pdf_parses() == 0

            # 第 1 頁辨識後斷線：中止、不寫回任何結果、釋放名額
            disconnected = {"flag": False}

            def _on_call(k):
                disconnected["flag"] = True

            fake = _install_fake_tesseract(monkeypatch, on_call=_on_call)

            async def _fake_is_disconnected(self):
                return disconnected["flag"]

            with patch("starlette.requests.Request.is_disconnected", new=_fake_is_disconnected):
                r = await client.post(f"/api/attachments/{att_id}/ocr", json={"engine": "tesseract"})
            assert r.status_code == 200
            events = _parse_sse_events(r.text)
            assert events[-1]["event"] == "aborted"
            assert events[-1]["data"] == {"engine": "tesseract", "saved_pages": 0}
            assert len(fake.ocr_calls) == 1
            assert all(not d.exists() for d in fake.tmp_dirs)
            assert get_active_pdf_parses() == 0

            after = await storage.read_json_sidecar(relpath)
            assert after == before
            assert all(p.get("source") != "ocr" for p in after["pages"])
            assert "ocr" not in after["stats"]


# ---------------------------------------------------------------------------
# T-P3-26：OCR 後文字仍太少、不需要 OCR、頁數超過上限、不支援的引擎
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_ocr_still_too_little_and_request_errors_tp3_26(tmp_path, monkeypatch):
    _install_fake_tesseract(monkeypatch, text_fn=lambda k: "雜 訊\n")
    async with _api_env(tmp_path, monkeypatch) as env:
        with patch.object(FakeProvider, "acompletion", side_effect=AssertionError("不可呼叫模型")):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                up = await _upload(client, env.conv_id, _make_scanned_pdf("甲"))
                att_id = up["id"]

                run = await client.post(f"/api/attachments/{att_id}/ocr", json={"engine": "tesseract"})
                done = _parse_sse_events(run.text)[-1]
                assert done["event"] == "done"
                assert done["data"]["analysis"]["is_scanned_suspected"] is True
                assert "已對 3 頁執行 OCR" in done["data"]["analysis"]["scan_note"]

                # 仍無法送模型處理，且沒有可再 OCR 的頁面
                r = await client.post(f"/api/attachments/{att_id}/estimate", json=_summary_body(env.key_id))
                assert r.status_code == 422
                err = r.json()["detail"]["error"]
                assert err["code"] == "PDF_SCANNED_SUSPECTED"
                assert "已對 3 頁" in err["message"]
                assert err["details"]["ocr_available"] is False
                r = await client.post(f"/api/attachments/{att_id}/ocr/estimate", json={"engine": "tesseract"})
                assert r.json()["detail"]["error"]["code"] == "OCR_NOT_NEEDED"

                # 一般文字型 PDF 不需要 OCR
                text_up = await _upload(client, env.conv_id, _make_text_pdf(), name="text.pdf")
                assert text_up["analysis"]["ocr_candidate_pages"] == 0
                r = await client.post(f"/api/attachments/{text_up['id']}/ocr/estimate", json={"engine": "tesseract"})
                assert r.status_code == 422
                assert r.json()["detail"]["error"]["code"] == "OCR_NOT_NEEDED"

                # 頁數超過上限
                monkeypatch.setattr(settings, "MAX_OCR_PAGES", 2)
                up2 = await _upload(client, env.conv_id, _make_scanned_pdf("乙"), name="scan2.pdf")
                r = await client.post(f"/api/attachments/{up2['id']}/ocr/estimate", json={"engine": "tesseract"})
                assert r.status_code == 422
                err = r.json()["detail"]["error"]
                assert err["code"] == "OCR_TOO_MANY_PAGES"
                assert err["details"] == {"pages": 3, "max_pages": 2}

                # 不支援的引擎
                r = await client.post(f"/api/attachments/{up2['id']}/ocr/estimate", json={"engine": "cloud"})
                assert r.status_code == 422
                assert r.json()["detail"]["error"]["code"] == "OCR_ENGINE_INVALID"

                # 找不到附件
                r = await client.post("/api/attachments/99999/ocr/estimate", json={"engine": "tesseract"})
                assert r.status_code == 404


# ---------------------------------------------------------------------------
# T-P3-27：視覺模型 OCR：不支援看圖、預估確認（digest）、每頁一次呼叫與 usage_logs
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_vision_ocr_estimate_digest_and_run_tp3_27(tmp_path, monkeypatch, caplog):
    async with _api_env(tmp_path, monkeypatch) as env:
        fake_provider = FakeProvider()
        with patch("app.services.map_reduce.AsyncSessionLocal", side_effect=env.session_maker), \
             patch("app.api.ocr.MapReduceEngine", side_effect=lambda: MapReduceEngine(llm_service=LLMService(fake_provider=fake_provider))), \
             caplog.at_level(logging.DEBUG):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                up = await _upload(client, env.conv_id, _make_scanned_pdf())
                att_id = up["id"]
                relpath = await _relpath(env.session_maker, att_id)

                # 不支援看圖的模型、沒有選模型
                r = await client.post(f"/api/attachments/{att_id}/ocr/estimate", json=_vision_body(env.key_id, model="gemini-decision-1"))
                assert r.status_code == 422
                err = r.json()["detail"]["error"]
                assert err["code"] == "OCR_MODEL_NO_VISION"
                assert err["details"] == {"model": "gemini-decision-1"}
                r = await client.post(
                    f"/api/attachments/{att_id}/ocr/estimate", json={"engine": "vision", "api_key_id": env.key_id}
                )
                assert r.status_code == 422
                assert r.json()["detail"]["error"]["code"] == "OCR_MODEL_NO_VISION"

                # 預估：每頁一次呼叫、免費金鑰費用 0、提醒圖片會送到供應商
                est = await client.post(f"/api/attachments/{att_id}/ocr/estimate", json=_vision_body(env.key_id))
                assert est.status_code == 200, est.text
                body = est.json()
                assert body["engine"] == "vision"
                assert body["requires_confirmation"] is True
                assert body["pages"] == [2, 3, 4]
                assert body["estimated_seconds"] == 24
                vision = body["vision"]
                assert vision["model"] == MODEL
                assert vision["provider"] == "gemini"
                assert vision["api_key_alias"] == "OCR測試Key"
                assert vision["calls"] == 3
                assert vision["dpi"] == 150
                assert vision["tokens"]["input_high"] == 3 * 1800
                assert vision["tokens"]["output_high"] == 3 * 1500
                assert vision["tokens"]["is_estimated"] is True
                assert vision["cost"] == {"usd_low": 0.0, "usd_high": 0.0, "reason": None}
                assert body["warnings"] == ["OCR_IMAGES_SENT", "FREE_TIER_DATA_POLICY"]
                digest = body["estimate_digest"]
                assert PLAIN_KEY not in est.text

                other = await client.post(
                    f"/api/attachments/{att_id}/ocr/estimate", json=_vision_body(env.key_id, model="gemini-2.5-flash")
                )
                assert other.status_code == 200
                assert other.json()["estimate_digest"] != digest

                # #23：沒有確認或 digest 不符都不能送出
                r = await client.post(f"/api/attachments/{att_id}/ocr", json=_vision_body(env.key_id))
                assert r.status_code == 409
                assert r.json()["detail"]["error"]["code"] == "ESTIMATE_NOT_CONFIRMED"
                r = await client.post(
                    f"/api/attachments/{att_id}/ocr", json=_vision_body(env.key_id, estimate_digest="sha256:deadbeef")
                )
                assert r.status_code == 409
                assert r.json()["detail"]["error"]["code"] == "ESTIMATE_STALE"
                r = await client.post(
                    f"/api/attachments/{att_id}/ocr",
                    json=_vision_body(env.key_id, model="gemini-2.5-flash", estimate_digest=digest),
                )
                assert r.status_code == 409
                assert r.json()["detail"]["error"]["code"] == "ESTIMATE_STALE"
                assert fake_provider.call_count == 0

                # 確認後執行：每頁一次呼叫，不重試
                run = await client.post(
                    f"/api/attachments/{att_id}/ocr", json=_vision_body(env.key_id, estimate_digest=digest)
                )
                assert run.status_code == 200
                events = _parse_sse_events(run.text)
                assert events[0]["data"]["engine"] == "vision"
                done = events[-1]
                assert done["event"] == "done", events
                assert done["data"]["ocr"]["engine"] == "vision"
                assert done["data"]["ocr"]["model"] == MODEL
                assert done["data"]["ocr"]["pages"] == [2, 3, 4]
                assert done["data"]["analysis"]["is_scanned_suspected"] is False
                assert VISION_MARKER not in run.text  # #22
                assert PLAIN_KEY not in run.text

        assert fake_provider.call_count == 3
        for i, call in enumerate(fake_provider.calls, start=1):
            msgs = call["messages"]
            assert msgs[0]["role"] == "system"
            assert msgs[0]["content"] == VISION_OCR_SYSTEM_PROMPT
            content = msgs[-1]["content"]
            assert content[0]["text"].startswith(f'<ocr_page page="{i + 1}" total="3">')
            assert content[1]["image_url"]["url"].startswith("data:image/png;base64,")

        async with env.session_maker() as db:
            logs = (await db.execute(select(UsageLog).order_by(UsageLog.id.asc()))).scalars().all()
        assert len(logs) == 3
        assert all(log.status == "success" for log in logs)
        assert all(log.model == MODEL and log.api_key_id == env.key_id for log in logs)

        sidecar = await StorageService().read_json_sidecar(relpath)
        pages = {p["n"]: p for p in sidecar["pages"]}
        for n in (2, 3, 4):
            assert pages[n]["source"] == "ocr"
            assert pages[n]["ocr_engine"] == "vision"
            assert pages[n]["text"].startswith(f"[OCR_PAGE_{n}]")
        assert sidecar["stats"]["ocr"]["model"] == MODEL
        assert list((tmp_path / "storage").rglob("*.png")) == []  # #21
        assert _app_loggers_containing(caplog, VISION_MARKER) == []
        assert PLAIN_KEY not in caplog.text


# ---------------------------------------------------------------------------
# T-P3-28：視覺模型中途斷線或失敗：保存已完成（已付費）的頁面，其餘可再執行
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_vision_ocr_abort_and_error_keep_paid_pages_tp3_28(tmp_path, monkeypatch):
    async with _api_env(tmp_path, monkeypatch) as env:
        holder = {"provider": FakeProvider()}
        disconnected = {"flag": False}

        async def _fake_is_disconnected(self):
            return disconnected["flag"]

        with patch("app.services.map_reduce.AsyncSessionLocal", side_effect=env.session_maker), \
             patch("starlette.requests.Request.is_disconnected", new=_fake_is_disconnected), \
             patch("app.api.ocr.MapReduceEngine", side_effect=lambda: MapReduceEngine(llm_service=LLMService(fake_provider=holder["provider"]))):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                storage = StorageService()

                # --- 第 2 次呼叫（第 3 頁）串流途中斷線 ---
                abort_provider = holder["provider"]
                orig_acompletion = abort_provider.acompletion

                async def tracked_acompletion(*args, **kwargs):
                    gen = orig_acompletion(*args, **kwargs)
                    try:
                        async for ch in gen:
                            if abort_provider.call_count >= 2:
                                disconnected["flag"] = True
                            yield ch
                    finally:
                        await gen.aclose()

                up = await _upload(client, env.conv_id, _make_scanned_pdf("甲"))
                att_id = up["id"]
                relpath = await _relpath(env.session_maker, att_id)
                est = (await client.post(f"/api/attachments/{att_id}/ocr/estimate", json=_vision_body(env.key_id))).json()
                with patch.object(abort_provider, "acompletion", side_effect=tracked_acompletion):
                    run = await client.post(
                        f"/api/attachments/{att_id}/ocr",
                        json=_vision_body(env.key_id, estimate_digest=est["estimate_digest"]),
                    )
                assert run.status_code == 200
                events = _parse_sse_events(run.text)
                assert events[-1]["event"] == "aborted", events
                assert events[-1]["data"] == {"engine": "vision", "saved_pages": 1}
                assert abort_provider.call_count == 2  # 斷線後不再呼叫第 4 頁
                assert get_active_pdf_parses() == 0

                sidecar = await storage.read_json_sidecar(relpath)
                pages = {p["n"]: p for p in sidecar["pages"]}
                assert pages[2]["source"] == "ocr"
                assert pages[3]["source"] == "text"
                assert pages[4]["source"] == "text"
                assert select_ocr_pages(sidecar) == [3, 4]  # 未完成的頁面可再執行
                assert sidecar["stats"]["ocr"]["pages"] == [2]

                async with env.session_maker() as db:
                    logs = (await db.execute(select(UsageLog).order_by(UsageLog.id.asc()))).scalars().all()
                assert [log.status for log in logs] == ["success", "aborted"]

                # --- 第 2 次呼叫（第 3 頁）上游 429：停止、不重試，保存第 2 頁 ---
                disconnected["flag"] = False
                fail_provider = FakeProvider()
                fail_provider.set_fail_on_call(2, status_code=429, error_code="RATE_LIMITED", retry_after=25)
                holder["provider"] = fail_provider

                up2 = await _upload(client, env.conv_id, _make_scanned_pdf("乙"), name="scan2.pdf")
                att2 = up2["id"]
                relpath2 = await _relpath(env.session_maker, att2)
                est2 = (await client.post(f"/api/attachments/{att2}/ocr/estimate", json=_vision_body(env.key_id))).json()
                run2 = await client.post(
                    f"/api/attachments/{att2}/ocr",
                    json=_vision_body(env.key_id, estimate_digest=est2["estimate_digest"]),
                )
                assert run2.status_code == 200
                events2 = _parse_sse_events(run2.text)
                last = events2[-1]
                assert last["event"] == "error", events2
                assert last["data"]["error"]["code"] == "RATE_LIMITED"
                assert last["data"]["error"]["phase"] == "ocr"
                assert last["data"]["page"] == 3
                assert last["data"]["saved_pages"] == 1
                assert fail_provider.call_count == 2
                assert PLAIN_KEY not in run2.text
                assert get_active_pdf_parses() == 0

                sidecar2 = await storage.read_json_sidecar(relpath2)
                pages2 = {p["n"]: p for p in sidecar2["pages"]}
                assert pages2[2]["source"] == "ocr"
                assert pages2[3]["source"] == "text"
                assert select_ocr_pages(sidecar2) == [3, 4]

                async with env.session_maker() as db:
                    logs = (await db.execute(select(UsageLog).order_by(UsageLog.id.asc()))).scalars().all()
                assert [log.status for log in logs] == ["success", "aborted", "success", "failed"]
                assert logs[-1].http_status == 429


# ---------------------------------------------------------------------------
# T-61-01（D-061）：自架模型（LM Studio 等）做視覺模型 OCR 時，依「這個模型支援看圖」勾選判斷
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_vision_ocr_self_hosted_uses_user_vision_flag_t61_01(tmp_path, monkeypatch):
    local_url = "http://127.0.0.1:1235/v1"
    local_model = "google/gemma-4-e2b"
    body = {"engine": "vision", "model": local_model, "base_url": local_url}
    async with _api_env(tmp_path, monkeypatch) as env:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            up = await _upload(client, env.conv_id, _make_scanned_pdf())
            att_id = up["id"]

            # 還沒勾選：不能做視覺模型 OCR，訊息提示到附圖區勾選
            r = await client.post(f"/api/attachments/{att_id}/ocr/estimate", json=body)
            assert r.status_code == 422
            err = r.json()["detail"]["error"]
            assert err["code"] == "OCR_MODEL_NO_VISION"
            assert "這個模型支援看圖" in err["message"]

            # 勾選後（與聊天附圖共用同一個設定）：可以預估，走自架 API、不計費
            r = await client.put(
                "/api/vision-models",
                json={"model": local_model, "base_url": local_url, "supports_vision": True},
            )
            assert r.status_code == 200, r.text
            est = await client.post(f"/api/attachments/{att_id}/ocr/estimate", json=body)
            assert est.status_code == 200, est.text
            vision = est.json()["vision"]
            assert vision["model"] == local_model
            assert vision["provider"] == "openai"
            assert vision["api_key_alias"] == "自架 API"
            assert vision["cost"]["usd_high"] == 0.0
            assert est.json()["estimate_digest"]
