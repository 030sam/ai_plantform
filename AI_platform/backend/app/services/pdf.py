"""
PDF 文字抽取與掃描檔偵測服務 (P2-04, P2-05)

授權與設計備註（依 D-021 / Q25）：
- 本模組封裝 PyMuPDF (`pymupdf`)，未來如需替換解析引擎只需修改本檔。
- PyMuPDF 採 GNU AGPL-3.0 與 Artifex 商業雙授權；本平台為純本機單人自用
  (127.0.0.1)，不對外散布或作為網路服務提供第三方使用。
- 全部抽取流程於 `run_in_threadpool` 執行，並設解析逾時上限，避免阻塞事件迴圈（規範 #3）。
- 硬性規範 #21：抽取全文絕不得寫入 log 或錯誤訊息；log 僅可記錄頁數、字數與 sha256 前 8 碼。
- 依 Q15：不做 OCR。
"""

import asyncio
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

import pymupdf
from fastapi.concurrency import run_in_threadpool

from app.core.config import settings

logger = logging.getLogger("app.services.pdf")


class PDFError(Exception):
    """PDF 解析基礎例外"""

    def __init__(self, code: str, message: str):
        self.code = code
        self.message = message
        super().__init__(message)


class PDFEncryptedError(PDFError):
    def __init__(self, message: str = "此 PDF 受密碼保護，系統不支援加密檔案"):
        super().__init__("PDF_ENCRYPTED", message)


class PDFUnreadableError(PDFError):
    def __init__(self, message: str = "PDF 檔案損毀或無法解析"):
        super().__init__("PDF_UNREADABLE", message)


class PDFTooManyPagesError(PDFError):
    def __init__(self, page_count: int, max_pages: int):
        self.page_count = page_count
        self.max_pages = max_pages
        super().__init__(
            "PDF_TOO_MANY_PAGES",
            f"PDF 頁數（{page_count} 頁）超過上限（{max_pages} 頁）",
        )


def analyze_extracted_pages(pages: List[Dict[str, Any]], scan_avg_chars: int) -> Dict[str, Any]:
    """
    依每頁字數與影像資訊計算掃描檔偵測指標 (P2-05, Q15, 設計文件 §3)：
    - avg_chars_per_page < scan_avg_chars => is_scanned_suspected = True
    - 統計低字數頁 (< 10 字) 占比與影像頁數；若整體未低於閾值但 >50% 頁數幾乎無字，回報警示但不封鎖。
    """
    page_count = len(pages)
    total_chars = sum(int(p.get("char_count", 0)) for p in pages)
    avg_chars = round(total_chars / page_count, 1) if page_count > 0 else 0.0
    low_text_pages = sum(1 for p in pages if int(p.get("char_count", 0)) < 10)
    low_text_image_pages = sum(
        1 for p in pages if int(p.get("char_count", 0)) < 10 and bool(p.get("has_images"))
    )

    is_scanned = page_count > 0 and (avg_chars < float(scan_avg_chars))
    scan_note: Optional[str] = None
    if is_scanned:
        scan_note = f"{low_text_pages}／{page_count} 頁幾乎沒有文字，可能是掃描檔；本系統不支援 OCR"
    elif page_count > 0 and (low_text_pages / page_count) > 0.5:
        scan_note = f"{low_text_pages}／{page_count} 頁幾乎沒有文字（可能含投影片或圖表），部分頁面可能缺少可抽取文字"

    return {
        "page_count": page_count,
        "char_count": total_chars,
        "avg_chars_per_page": avg_chars,
        "low_text_pages": low_text_pages,
        "low_text_image_pages": low_text_image_pages,
        "is_scanned_suspected": is_scanned,
        "scan_note": scan_note,
    }


def extract_pdf_sync(
    file_path: Path,
    max_pages: int = 500,
    scan_avg_chars: int = 50,
) -> Dict[str, Any]:
    """
    同步逐頁抽取 PDF 文字與影像偵測（供 run_in_threadpool 呼叫）。
    回傳：{"pages": [{"n": 1, "text": ..., "char_count": ..., "has_images": ...}, ...], "stats": {...}}
    """
    if not file_path.exists():
        raise PDFUnreadableError("找不到 PDF 實體檔案")

    doc = None
    try:
        try:
            # 讀入記憶體後以 stream 開啟，避免 Windows 上 PyMuPDF 持有檔案鎖定 ([WinError 32])
            pdf_bytes = file_path.read_bytes()
            doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        except Exception as exc:
            raise PDFUnreadableError("PDF 檔案損毀或格式無法開啟") from exc

        if doc.needs_pass or (doc.is_encrypted and not doc.authenticate("")):
            raise PDFEncryptedError()

        page_count = int(doc.page_count)
        if page_count <= 0:
            raise PDFUnreadableError("PDF 檔案沒有任何頁面")
        if page_count > max_pages:
            raise PDFTooManyPagesError(page_count=page_count, max_pages=max_pages)

        pages: List[Dict[str, Any]] = []
        for idx in range(page_count):
            try:
                page = doc.load_page(idx)
                raw_text = page.get_text("text") or ""
                cleaned_text = raw_text.strip()
                has_images = len(page.get_images(full=False)) > 0
            except PDFError:
                raise
            except Exception as exc:
                raise PDFUnreadableError(f"第 {idx + 1} 頁內容損毀或無法解析") from exc

            pages.append(
                {
                    "n": idx + 1,
                    "text": cleaned_text,
                    "char_count": len(cleaned_text),
                    "has_images": has_images,
                }
            )

        stats = analyze_extracted_pages(pages, scan_avg_chars=scan_avg_chars)
        return {"pages": pages, "stats": stats}
    finally:
        if doc is not None:
            try:
                doc.close()
            except Exception:
                pass


async def extract_pdf(
    file_path: Path,
    max_pages: Optional[int] = None,
    scan_avg_chars: Optional[int] = None,
    timeout_seconds: Optional[int] = None,
    sha256: Optional[str] = None,
) -> Dict[str, Any]:
    """
    非同步封裝：於 run_in_threadpool 執行 PDF 解析並加上單次逾時保護。
    硬性規範 #21：log 僅記錄頁數、字數與 sha256 前 8 碼，絕不記錄抽取全文。
    """
    resolved_max_pages = max_pages if max_pages is not None else int(settings.MAX_PDF_PAGES)
    resolved_scan_avg = scan_avg_chars if scan_avg_chars is not None else int(settings.PDF_SCAN_AVG_CHARS)
    resolved_timeout = timeout_seconds if timeout_seconds is not None else int(settings.PDF_PARSE_TIMEOUT_SECONDS)

    try:
        result = await asyncio.wait_for(
            run_in_threadpool(
                extract_pdf_sync,
                file_path,
                resolved_max_pages,
                resolved_scan_avg,
            ),
            timeout=resolved_timeout,
        )
    except asyncio.TimeoutError as exc:
        logger.warning(
            "PDF 解析逾時: sha256=%s timeout=%ss",
            (sha256 or "")[:8],
            resolved_timeout,
        )
        raise PDFUnreadableError("PDF 解析超過時間上限，請確認檔案是否異常") from exc

    stats = result["stats"]
    logger.info(
        "PDF 抽取完成: sha256=%s pages=%d chars=%d scanned=%s",
        (sha256 or "")[:8],
        stats["page_count"],
        stats["char_count"],
        stats["is_scanned_suspected"],
    )
    return result
