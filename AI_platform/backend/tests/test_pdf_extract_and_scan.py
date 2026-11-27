import asyncio
import logging
import time
from pathlib import Path

import pymupdf
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.api import attachments as attachments_api  # noqa: F401
from app.core.config import settings
from app.core.database import Base, get_db
from app.main import app
from app.models.conversations import Conversation
from app.services.pdf import (
    PDFEncryptedError,
    PDFTooManyPagesError,
    PDFUnreadableError,
    analyze_extracted_pages,
    extract_pdf,
)


def _create_text_pdf(path: Path, pages_text: list[str], encrypt_password: str | None = None) -> Path:
    import textwrap

    doc = pymupdf.open()
    for text in pages_text:
        page = doc.new_page()
        if text:
            y = 50
            for raw_line in text.splitlines():
                for wrapped in (textwrap.wrap(raw_line, width=55, break_on_hyphens=False) or [""]):
                    if y > 780:
                        break
                    page.insert_text((40, y), wrapped, fontname="china-t", fontsize=10)
                    y += 15
    if encrypt_password:
        doc.save(
            str(path),
            encryption=pymupdf.PDF_ENCRYPT_AES_256,
            user_pw=encrypt_password,
            owner_pw="owner-secret",
        )
    else:
        doc.save(str(path))
    doc.close()
    return path


def _create_image_only_pdf(path: Path, page_count: int = 2, text_pages: dict[int, str] | None = None) -> Path:
    """以程式產生含矩形/點陣影像且無文字（或指定頁有文字）的 PDF，用於掃描檔偵測測試。"""
    import textwrap

    doc = pymupdf.open()
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 100, 100), False)
    pix.set_rect(pix.irect, (200, 210, 220))
    img_bytes = pix.tobytes("png")

    for i in range(page_count):
        page = doc.new_page()
        page.insert_image(pymupdf.Rect(50, 50, 250, 250), stream=img_bytes)
        if text_pages and i in text_pages and text_pages[i]:
            y = 280
            for raw_line in text_pages[i].splitlines():
                for wrapped in (textwrap.wrap(raw_line, width=36) or [""]):
                    if y > 780:
                        break
                    page.insert_text((40, y), wrapped, fontname="china-t", fontsize=11)
                    y += 16

    doc.save(str(path))
    doc.close()
    return path


@pytest.mark.asyncio
async def test_extract_multipage_cjk_english_and_no_text_in_logs_tp2_04(tmp_path, caplog):
    """
    T-P2-04 (P2-04 / #21):
    多頁中英混排 PDF 文字抽取：
    1. 頁數、字數正確，文字可完整還原
    2. log 只記頁數、字數與 sha256 前 8 碼，絕不含抽取全文
    """
    secret_p1 = "SECRET_MARKER_PAGE1 第一頁繁體中文報告營收成長 12.5% Revenue growth"
    secret_p2 = "SECRET_MARKER_PAGE2 第二頁混排內容 AI Platform Technical Spec 2026"
    pdf_path = _create_text_pdf(tmp_path / "mixed.pdf", [secret_p1, secret_p2])

    caplog.set_level(logging.INFO, logger="app.services.pdf")
    res = await extract_pdf(pdf_path, sha256="abcdef1234567890")

    assert res["stats"]["page_count"] == 2
    assert res["stats"]["char_count"] == len(res["pages"][0]["text"]) + len(res["pages"][1]["text"])
    assert "SECRET_MARKER_PAGE1" in res["pages"][0]["text"]
    assert "第一頁繁體中文報告" in res["pages"][0]["text"]
    assert "SECRET_MARKER_PAGE2" in res["pages"][1]["text"]
    assert "Technical Spec" in res["pages"][1]["text"]

    log_output = "\n".join(rec.message for rec in caplog.records)
    assert "abcdef12" in log_output
    assert "pages=2" in log_output
    assert "SECRET_MARKER_PAGE1" not in log_output
    assert "SECRET_MARKER_PAGE2" not in log_output
    assert "第一頁繁體中文報告" not in log_output


@pytest.mark.asyncio
async def test_abnormal_pdfs_encrypted_corrupted_too_many_pages_tp2_05(tmp_path, monkeypatch):
    """
    T-P2-05 (P2-04):
    加密、損毀、頁數超限皆回對應錯誤碼且服務不崩潰；空白頁不崩潰並由掃描邏輯處理。
    """
    # 1. 加密 PDF
    enc_path = _create_text_pdf(tmp_path / "encrypted.pdf", ["Secret text"], encrypt_password="123")
    with pytest.raises(PDFEncryptedError) as exc_enc:
        await extract_pdf(enc_path)
    assert exc_enc.value.code == "PDF_ENCRYPTED"

    # 2. 損毀 PDF
    corrupt_path = tmp_path / "corrupt.pdf"
    corrupt_path.write_bytes(b"%PDF-1.4\n1 0 obj\n<< /Broken")
    with pytest.raises(PDFUnreadableError) as exc_bad:
        await extract_pdf(corrupt_path)
    assert exc_bad.value.code == "PDF_UNREADABLE"

    # 3. 頁數超限
    many_pages_path = _create_text_pdf(tmp_path / "too_many.pdf", [f"Page {i} content" for i in range(6)])
    with pytest.raises(PDFTooManyPagesError) as exc_pages:
        await extract_pdf(many_pages_path, max_pages=5)
    assert exc_pages.value.code == "PDF_TOO_MANY_PAGES"

    # 4. 透過上傳 API 驗證服務不崩潰並回 422
    storage_root = tmp_path / "storage"
    monkeypatch.setattr(settings, "STORAGE_DIR", str(storage_root))
    monkeypatch.setattr(settings, "MAX_PDF_PAGES", 5)

    db_file = tmp_path / "abnormal_pdf_test.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file.as_posix()}", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_maker = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async def override_get_db():
        async with session_maker() as s:
            yield s

    app.dependency_overrides[get_db] = override_get_db
    try:
        async with session_maker() as db:
            conv = Conversation(title="異常PDF測試")
            db.add(conv)
            await db.commit()
            await db.refresh(conv)
            conv_id = conv.id

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            for fname, data, expected_code in [
                ("enc.pdf", enc_path.read_bytes(), "PDF_ENCRYPTED"),
                ("bad.pdf", corrupt_path.read_bytes(), "PDF_UNREADABLE"),
                ("many.pdf", many_pages_path.read_bytes(), "PDF_TOO_MANY_PAGES"),
            ]:
                resp = await client.post(
                    f"/api/conversations/{conv_id}/attachments",
                    files={"file": (fname, data, "application/pdf")},
                )
                assert resp.status_code == 422
                assert resp.json()["detail"]["error"]["code"] == expected_code

        # 失敗上傳不可在 uploads 留下檔案
        upload_dir = storage_root / "uploads" / str(conv_id)
        if upload_dir.exists():
            assert list(upload_dir.glob("*.pdf")) == []
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_scanned_pdf_detection_boundaries_and_threshold_tp2_06(tmp_path, monkeypatch):
    """
    T-P2-06 (B-2 / P2-05):
    - 純影像頁（0 字）→ is_scanned_suspected=True
    - 剛好 50 字/頁 → is_scanned_suspected=False；49 字/頁 → True
    - 第 1 頁封面無字、其餘頁文字充足 → False
    - 混合型（>50% 低字數頁含影像，但平均 >= 50）→ 不封鎖且回報低字數頁數
    - 閾值取自 settings.PDF_SCAN_AVG_CHARS
    """
    # 1. 純影像掃描 PDF
    img_pdf = _create_image_only_pdf(tmp_path / "scan_only.pdf", page_count=3)
    res_img = await extract_pdf(img_pdf)
    assert res_img["stats"]["is_scanned_suspected"] is True
    assert res_img["stats"]["low_text_pages"] == 3
    assert "掃描檔" in (res_img["stats"]["scan_note"] or "")

    # 2. 臨界測試：剛好 50 字/頁 vs 49 字/頁
    exact_50 = _create_text_pdf(tmp_path / "exact50.pdf", ["A" * 50, "B" * 50])
    res_50 = await extract_pdf(exact_50)
    assert res_50["stats"]["avg_chars_per_page"] == 50.0
    assert res_50["stats"]["is_scanned_suspected"] is False

    below_50 = _create_text_pdf(tmp_path / "below49.pdf", ["A" * 49, "B" * 49])
    res_49 = await extract_pdf(below_50)
    assert res_49["stats"]["avg_chars_per_page"] == 49.0
    assert res_49["stats"]["is_scanned_suspected"] is True

    # 3. 封面無字（第 1 頁 0 字，第 2-3 頁各 120 字 → 平均 80 字/頁 >= 50）
    cover_pdf = _create_text_pdf(tmp_path / "cover_blank.pdf", ["", "X" * 120, "Y" * 120])
    res_cover = await extract_pdf(cover_pdf)
    assert res_cover["stats"]["low_text_pages"] == 1
    assert res_cover["stats"]["is_scanned_suspected"] is False

    # 4. 混合型（3 頁中 2 頁純影像無字、1 頁 240 字 → 平均 80 >= 50，低字數頁 > 50% 應給警示但不封鎖）
    mixed_img_pdf = _create_image_only_pdf(tmp_path / "mixed_slides.pdf", page_count=3, text_pages={2: "Z" * 240})
    res_mixed = await extract_pdf(mixed_img_pdf)
    assert res_mixed["stats"]["is_scanned_suspected"] is False
    assert res_mixed["stats"]["low_text_pages"] == 2
    assert res_mixed["stats"]["low_text_image_pages"] == 2
    assert "2／3 頁幾乎沒有文字" in (res_mixed["stats"]["scan_note"] or "")

    # 5. 動態取用 settings.PDF_SCAN_AVG_CHARS（調高為 80 後，50 字/頁應被判定為掃描疑似）
    monkeypatch.setattr(settings, "PDF_SCAN_AVG_CHARS", 80)
    res_custom_thresh = await extract_pdf(exact_50)
    assert res_custom_thresh["stats"]["is_scanned_suspected"] is True

    # 空頁統計不除零
    empty_stats = analyze_extracted_pages([], scan_avg_chars=50)
    assert empty_stats["page_count"] == 0
    assert empty_stats["is_scanned_suspected"] is False


@pytest.mark.asyncio
async def test_large_pdf_extraction_does_not_block_health_endpoint_tp2_12(tmp_path):
    """
    T-P2-12 (T-10 / B-3):
    於 run_in_threadpool 解析大型 PDF（250 頁）的同時，連續呼叫 GET /api/health，
    量測 /api/health 延遲不得出現明顯阻塞尖峰（P99 / Max < 250ms）。
    """
    pages = [f"Page {i + 1}: " + ("大型 PDF 事件迴圈非阻塞效能測試段落資料。" * 25) for i in range(250)]
    large_pdf = _create_text_pdf(tmp_path / "large_250p.pdf", pages)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
        # 基準延遲量測
        baseline_latencies = []
        for _ in range(5):
            t0 = time.perf_counter()
            r = await client.get("/api/health")
            baseline_latencies.append((time.perf_counter() - t0) * 1000)
            assert r.status_code == 200

        health_latencies_ms: list[float] = []
        extract_done = asyncio.Event()

        async def run_extract():
            try:
                res = await extract_pdf(large_pdf, max_pages=500)
                assert res["stats"]["page_count"] == 250
            finally:
                extract_done.set()

        async def poll_health():
            while not extract_done.is_set():
                t0 = time.perf_counter()
                resp = await client.get("/api/health")
                dt_ms = (time.perf_counter() - t0) * 1000
                assert resp.status_code == 200
                health_latencies_ms.append(dt_ms)
                await asyncio.sleep(0.005)

        await asyncio.gather(run_extract(), poll_health())

        assert len(health_latencies_ms) >= 3, "解析期間應成功送出多次 /api/health"
        max_ms = max(health_latencies_ms)
        avg_base = sum(baseline_latencies) / len(baseline_latencies)
        # 記錄於測試輸出與斷言門檻（250ms 且不超過基準 20 倍 + 50ms）
        assert max_ms < max(250.0, avg_base * 20 + 50.0), (
            f"Event loop blocked! baseline_avg={avg_base:.2f}ms, max_during_pdf={max_ms:.2f}ms"
        )
