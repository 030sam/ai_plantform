"""
PDF 文字抽取與掃描檔偵測服務 (P2-04, P2-05)

授權與設計備註（依 D-021 / Q25）：
- 本模組封裝 PyMuPDF (`pymupdf`)，未來如需替換解析引擎只需修改本檔。
- PyMuPDF 採 GNU AGPL-3.0 與 Artifex 商業雙授權；本平台為純本機單人自用
  (127.0.0.1)，不對外散布或作為網路服務提供第三方使用。
- 全部抽取流程於 `run_in_threadpool` 執行，並設解析逾時上限，避免阻塞事件迴圈（規範 #3）。
- 硬性規範 #21：抽取全文絕不得寫入 log 或錯誤訊息；log 僅可記錄頁數、字數與 sha256 前 8 碼。
- 依 Q15：本模組只抽取文字層；第三階段 OCR（D-042）在 services/ocr.py，只處理「低字數且含影像」的頁面。
"""

import asyncio
import logging
import threading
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


class PDFParserBusyError(PDFError):
    def __init__(self, active: int, limit: int):
        self.active = active
        self.limit = limit
        super().__init__(
            "PDF_PARSER_BUSY",
            f"目前已有 {active} 個 PDF 正在解析（上限 {limit} 個），請稍後再試",
        )


# P-18：asyncio.wait_for 逾時後，threadpool 內的 PyMuPDF 執行緒無法被中止，仍會繼續執行。
# 以「仍在執行中的解析數量」計數（含已逾時但尚未結束者），超過上限時直接拒絕新的解析，
# 避免連續上傳異常檔案耗盡執行緒池、拖慢整個後端。
MAX_CONCURRENT_PDF_PARSES = 3
_active_parses_lock = threading.Lock()
_active_parses = 0


def get_active_pdf_parses() -> int:
    with _active_parses_lock:
        return _active_parses


def _try_acquire_parse_slot() -> bool:
    global _active_parses
    with _active_parses_lock:
        if _active_parses >= MAX_CONCURRENT_PDF_PARSES:
            return False
        _active_parses += 1
        return True


def _release_parse_slot() -> None:
    global _active_parses
    with _active_parses_lock:
        _active_parses = max(_active_parses - 1, 0)


def _extract_pdf_sync_with_slot(
    file_path: Path,
    max_pages: int,
    scan_avg_chars: int,
    call_state: Dict[str, bool],
) -> Dict[str, Any]:
    """
    在執行緒內執行抽取；不論成功、失敗或已被呼叫端放棄（逾時），結束時都釋放名額。
    若呼叫端在執行緒真正開始前就已放棄（取消），名額已由呼叫端釋放，這裡直接結束不再解析。
    """
    with _active_parses_lock:
        if call_state.get("abandoned"):
            raise PDFUnreadableError("PDF 解析已被取消")
        call_state["started"] = True
    try:
        return extract_pdf_sync(file_path, max_pages, scan_avg_chars)
    finally:
        _release_parse_slot()


def _release_if_not_started(call_state: Dict[str, bool]) -> None:
    """呼叫端放棄等待時：若執行緒尚未開始，由呼叫端釋放名額（避免名額永久遺失）。"""
    release = False
    with _active_parses_lock:
        if not call_state.get("started"):
            call_state["abandoned"] = True
            release = True
    if release:
        _release_parse_slot()


def is_ocr_candidate(page: Dict[str, Any], scan_avg_chars: int) -> bool:
    """D-042：可做 OCR 的頁面＝字數低於門檻、含影像、且尚未做過 OCR。"""
    return (
        int(page.get("char_count", 0)) < int(scan_avg_chars)
        and bool(page.get("has_images"))
        and page.get("source") != "ocr"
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

    ocr_candidate_pages = sum(1 for p in pages if is_ocr_candidate(p, scan_avg_chars))
    ocr_done_pages = sum(1 for p in pages if p.get("source") == "ocr")

    is_scanned = page_count > 0 and (avg_chars < float(scan_avg_chars))
    scan_note: Optional[str] = None
    if is_scanned and ocr_done_pages > 0:
        scan_note = f"已對 {ocr_done_pages} 頁執行 OCR，但文字仍然過少（{low_text_pages}／{page_count} 頁幾乎沒有文字），無法送出模型處理"
    elif is_scanned:
        scan_note = f"{low_text_pages}／{page_count} 頁幾乎沒有文字，可能是掃描檔；可先執行 OCR 文字辨識"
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
        # D-042：可做 OCR 的頁數與已 OCR 頁數
        "ocr_candidate_pages": ocr_candidate_pages,
        "ocr_done_pages": ocr_done_pages,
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

    if not _try_acquire_parse_slot():
        active = get_active_pdf_parses()
        logger.warning(
            "PDF 解析名額已滿，拒絕新的解析: sha256=%s active=%d limit=%d",
            (sha256 or "")[:8],
            active,
            MAX_CONCURRENT_PDF_PARSES,
        )
        raise PDFParserBusyError(active=active, limit=MAX_CONCURRENT_PDF_PARSES)

    call_state: Dict[str, bool] = {"started": False, "abandoned": False}
    try:
        result = await asyncio.wait_for(
            run_in_threadpool(
                _extract_pdf_sync_with_slot,
                file_path,
                resolved_max_pages,
                resolved_scan_avg,
                call_state,
            ),
            timeout=resolved_timeout,
        )
    except BaseException as exc:
        _release_if_not_started(call_state)
        if not isinstance(exc, asyncio.TimeoutError):
            raise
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
