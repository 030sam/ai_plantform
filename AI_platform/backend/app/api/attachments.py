"""
PDF 附件管理、預估確認與快速功能目錄 API (P2-03, P2-06, P2-11, P2-16)

端點清單 (依 09-phase2-api-contract.md)：
- POST   /api/conversations/{conv_id}/attachments   上傳 PDF 或圖片（D-046）、驗證、UUID 存檔、sha256 去重；PDF 另做抽取與掃描檔偵測
- GET    /api/conversations/{conv_id}/attachments   列出對話附件（不含伺服器路徑與全文）
- DELETE /api/attachments/{attachment_id}           刪除 DB 列與實檔／sidecar（204）
- GET    /api/attachments/{attachment_id}/content   取得圖片原檔（只限圖片附件，供縮圖顯示，D-046）
- POST   /api/attachments/{attachment_id}/estimate  切塊與 Token／費用預估（不呼叫模型）
- GET    /api/pdf-actions                           取得預設快速功能公開目錄（不含提示詞）
（第三階段 OCR 端點在 api/ocr.py，D-042）
"""

import datetime
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.models.api_keys import APIKey
from app.models.attachments import Attachment
from app.models.conversations import Conversation
from app.services.keys_repository import BaseUrlOverrideError, KeysRepository, resolve_effective_base_url
from app.services.llm import LLMService
from app.services.pdf import (
    PDFEncryptedError,
    PDFError,
    PDFTooManyPagesError,
    PDFUnreadableError,
    analyze_extracted_pages,
    extract_pdf,
)
from app.core.config import settings
from app.services.pdf_actions import (
    ActionNotFoundError,
    ActionParamInvalidError,
    list_public_actions,
)
from app.services.embedding import EmbeddingUnavailableError, embedding_status
from app.services.pdf_chunker import (
    ActionDocTooLongError,
    build_pdf_estimate,
)
from app.services.pdf_index import RetrievalNoMatchError
from app.services.quota import check_projected_quota
from app.services.images import (
    ImageError,
    ImageTooManyPixelsError,
    content_type_matches,
    format_from_extension,
    is_image_filename,
    probe_image_file,
)
from app.services.storage import (
    AttachmentTooLargeError,
    InvalidImageHeaderError,
    InvalidPDFHeaderError,
    StorageService,
)

logger = logging.getLogger("app.api.attachments")

router = APIRouter(prefix="/api", tags=["Attachments"])

ALLOWED_PDF_CONTENT_TYPES = {"application/pdf", "application/x-pdf"}


class AttachmentAnalysisResponse(BaseModel):
    page_count: int
    char_count: int
    avg_chars_per_page: float
    low_text_pages: int
    is_scanned_suspected: bool
    scan_note: Optional[str] = None
    # D-042：OCR 相關（可 OCR 的頁數、已 OCR 頁數、使用的引擎）
    ocr_candidate_pages: int = 0
    ocr_done_pages: int = 0
    ocr_engine: Optional[str] = None


class ImageMetaResponse(BaseModel):
    width: int
    height: int


class AttachmentResponse(BaseModel):
    id: int
    conversation_id: int
    attachment_type: str
    original_filename: str
    mime_type: str
    file_size_bytes: int
    analysis: Optional[AttachmentAnalysisResponse] = None
    # D-046：圖片附件的寬高（PDF 為 null）
    image: Optional[ImageMetaResponse] = None
    created_at: datetime.datetime
    deduplicated: bool = False


class EstimateRequest(BaseModel):
    api_key_id: Optional[int] = None
    model: str = Field(..., min_length=1, max_length=128)
    base_url: Optional[str] = Field(None, max_length=2048)  # D-067：限制長度，避免超長字串撞到資料庫欄位上限變成 500
    action_id: str = "summary"
    params: Optional[Dict[str, Any]] = None
    chunk_target_tokens: Optional[int] = Field(None, ge=50, le=32000)
    chunk_overlap_tokens: Optional[int] = Field(None, ge=0, le=8000)


def _raise_api_error(
    http_status: int,
    code: str,
    message: str,
    details: Optional[Dict[str, Any]] = None,
    **extra_fields: Any,
) -> None:
    payload: Dict[str, Any] = {
        "code": code,
        "http_status": http_status,
        "message": message,
        "details": details or {},
    }
    payload.update(extra_fields)
    raise HTTPException(status_code=http_status, detail={"error": payload})


def _sidecar_stats(sidecar: Any) -> Optional[Dict[str, Any]]:
    """
    D-042：取出 sidecar 統計。D-042 之前建立的 sidecar 沒有 OCR 欄位（ocr_candidate_pages 等），
    依頁面資料重新計算一次（只在記憶體，不寫回），讓舊附件也能顯示 OCR 按鈕與新的提示文字。
    """
    if not isinstance(sidecar, dict):
        return None
    stats = sidecar.get("stats")
    pages = sidecar.get("pages")
    if isinstance(stats, dict) and "ocr_candidate_pages" not in stats and isinstance(pages, list):
        stats = {**stats, **analyze_extracted_pages(pages, scan_avg_chars=int(settings.PDF_SCAN_AVG_CHARS))}
    return stats


def _to_analysis_response(stats: Optional[Dict[str, Any]]) -> Optional[AttachmentAnalysisResponse]:
    if not stats:
        return None
    return AttachmentAnalysisResponse(
        page_count=int(stats.get("page_count", 0)),
        char_count=int(stats.get("char_count", 0)),
        avg_chars_per_page=float(stats.get("avg_chars_per_page", 0.0)),
        low_text_pages=int(stats.get("low_text_pages", 0)),
        is_scanned_suspected=bool(stats.get("is_scanned_suspected", False)),
        scan_note=stats.get("scan_note"),
        ocr_candidate_pages=int(stats.get("ocr_candidate_pages", 0) or 0),
        ocr_done_pages=int(stats.get("ocr_done_pages", 0) or 0),
        ocr_engine=(stats.get("ocr") or {}).get("engine"),
    )


def _to_attachment_response(
    att: Attachment,
    stats: Optional[Dict[str, Any]],
    deduplicated: bool = False,
    image_meta: Optional[Dict[str, int]] = None,
) -> AttachmentResponse:
    return AttachmentResponse(
        id=att.id,
        conversation_id=att.conversation_id,
        attachment_type=att.attachment_type,
        original_filename=att.original_filename,
        mime_type=att.mime_type,
        file_size_bytes=int(att.file_size_bytes),
        analysis=_to_analysis_response(stats),
        image=ImageMetaResponse(**image_meta) if image_meta else None,
        created_at=att.created_at,
        deduplicated=deduplicated,
    )


async def _probe_stored_image(storage: StorageService, att: Attachment) -> Optional[Dict[str, int]]:
    """讀取已存圖片的寬高（只讀檔頭，放 threadpool，#3）；讀不到時回傳 None，不影響列表。"""
    fmt = format_from_extension(att.storage_relpath)
    if fmt is None:
        return None
    try:
        abs_path = storage.resolve_safe_path(att.storage_relpath)
        info = await run_in_threadpool(probe_image_file, abs_path, fmt[0], int(settings.MAX_IMAGE_PIXELS))
        return {"width": info.width, "height": info.height}
    except Exception:
        return None


async def _upload_image(
    conv_id: int,
    file: UploadFile,
    display_filename: str,
    response: Response,
    db: AsyncSession,
) -> AttachmentResponse:
    """
    D-046（P3-20）：圖片上傳。副檔名、Content-Type、檔頭魔術位元組三者一致，大小邊讀邊檢查，
    再以 Pillow 驗證可解碼與像素上限（#21）。任何一步失敗都會刪除已寫入的檔案。
    """
    ext_fmt = format_from_extension(display_filename)
    assert ext_fmt is not None
    expected_fmt, expected_mime = ext_fmt

    content_type = (file.content_type or "").split(";")[0].strip().lower()
    if not content_type_matches(expected_fmt, content_type):
        _raise_api_error(
            415,
            "ATTACHMENT_TYPE_UNSUPPORTED",
            f"圖片的 Content-Type 必須與副檔名相符（{expected_mime}）",
            details={"content_type": content_type or None},
        )

    storage = StorageService()
    try:
        relpath, sha256_hex, file_size, detected = await storage.stream_save_image(conv_id, file)
    except AttachmentTooLargeError as exc:
        _raise_api_error(
            413,
            "ATTACHMENT_TOO_LARGE",
            f"圖片大小超過上限（{exc.max_bytes // (1024 * 1024)} MB）",
            details={"max_bytes": exc.max_bytes},
        )
    except InvalidImageHeaderError:
        _raise_api_error(415, "ATTACHMENT_TYPE_UNSUPPORTED", "檔案為空或不是有效的 png／jpg／webp 圖片")

    if detected != expected_fmt:
        await storage.delete_file(relpath)
        _raise_api_error(415, "ATTACHMENT_TYPE_UNSUPPORTED", "圖片內容與副檔名不符")

    try:
        info = await run_in_threadpool(
            probe_image_file, storage.resolve_safe_path(relpath), detected, int(settings.MAX_IMAGE_PIXELS)
        )
    except ImageTooManyPixelsError as exc:
        await storage.delete_file(relpath)
        _raise_api_error(
            422,
            exc.code,
            exc.message,
            details={"width": exc.width, "height": exc.height, "max_pixels": exc.max_pixels},
        )
    except ImageError as exc:
        await storage.delete_file(relpath)
        _raise_api_error(422, exc.code, exc.message)

    image_meta = {"width": info.width, "height": info.height}

    # 同對話 sha256 去重
    dup_stmt = (
        select(Attachment)
        .where(
            Attachment.conversation_id == conv_id,
            Attachment.sha256 == sha256_hex,
            Attachment.attachment_type == "image",
        )
        .order_by(Attachment.id.asc())
    )
    existing = (await db.execute(dup_stmt)).scalars().first()
    if existing is not None:
        await storage.delete_file(relpath)
        response.status_code = status.HTTP_200_OK
        return _to_attachment_response(existing, None, deduplicated=True, image_meta=image_meta)

    att = Attachment(
        conversation_id=conv_id,
        message_id=None,
        attachment_type="image",
        original_filename=display_filename,
        mime_type=info.mime_type,
        file_size_bytes=file_size,
        storage_relpath=relpath,
        sha256=sha256_hex,
    )
    db.add(att)
    await db.commit()
    await db.refresh(att)
    return _to_attachment_response(att, None, deduplicated=False, image_meta=image_meta)


@router.post(
    "/conversations/{conv_id}/attachments",
    response_model=AttachmentResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_attachment(
    conv_id: int,
    response: Response,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
):
    conv = await db.get(Conversation, conv_id)
    if not conv:
        _raise_api_error(404, "NOT_FOUND", "找不到指定的對話室")

    raw_filename = (file.filename or "").strip()
    base_name = Path(raw_filename.replace("\\", "/")).name if raw_filename else ""

    # D-046：圖片（png／jpg／webp）走圖片驗證流程
    if base_name and is_image_filename(base_name):
        suffix = Path(base_name).suffix
        display_name = base_name if len(base_name) <= 255 else f"{Path(base_name).stem[:255 - len(suffix)]}{suffix}"
        return await _upload_image(conv_id, file, display_name, response, db)

    if not base_name or Path(base_name).suffix.lower() != ".pdf":
        _raise_api_error(
            415,
            "ATTACHMENT_TYPE_UNSUPPORTED",
            "僅支援 PDF（.pdf）與圖片（.png、.jpg、.webp）",
        )
    if len(base_name) > 255:
        display_filename = f"{Path(base_name).stem[:251]}.pdf"
    else:
        display_filename = base_name

    content_type = (file.content_type or "").split(";")[0].strip().lower()
    if content_type not in ALLOWED_PDF_CONTENT_TYPES:
        _raise_api_error(
            415,
            "ATTACHMENT_TYPE_UNSUPPORTED",
            "檔案 Content-Type 必須為 application/pdf",
            details={"content_type": content_type or None},
        )

    storage = StorageService()
    try:
        pdf_relpath, sha256_hex, file_size = await storage.stream_save_pdf(conv_id, file)
    except AttachmentTooLargeError as exc:
        _raise_api_error(
            413,
            "ATTACHMENT_TOO_LARGE",
            f"檔案大小超過上傳上限（{exc.max_bytes // (1024 * 1024)} MB）",
            details={"max_bytes": exc.max_bytes},
        )
    except InvalidPDFHeaderError:
        _raise_api_error(
            415,
            "ATTACHMENT_TYPE_UNSUPPORTED",
            "檔案為空或標頭非有效 PDF (%PDF-)",
        )

    # 同對話 sha256 去重
    dup_stmt = (
        select(Attachment)
        .where(
            Attachment.conversation_id == conv_id,
            Attachment.sha256 == sha256_hex,
        )
        .order_by(Attachment.id.asc())
    )
    existing = (await db.execute(dup_stmt)).scalars().first()
    if existing is not None:
        await storage.delete_file(pdf_relpath)
        sidecar = await storage.read_json_sidecar(existing.storage_relpath)
        if sidecar is None:
            existing_abs = storage.resolve_safe_path(existing.storage_relpath)
            sidecar = await extract_pdf(existing_abs, sha256=existing.sha256)
            await storage.write_json_sidecar(existing.storage_relpath, sidecar)
        response.status_code = status.HTTP_200_OK
        return _to_attachment_response(existing, _sidecar_stats(sidecar), deduplicated=True)

    # 抽取文字與掃描檔偵測（若解析失敗須清理實檔）
    abs_pdf = storage.resolve_safe_path(pdf_relpath)
    try:
        extracted = await extract_pdf(abs_pdf, sha256=sha256_hex)
    except PDFEncryptedError as exc:
        await storage.delete_file(pdf_relpath)
        _raise_api_error(422, exc.code, exc.message)
    except PDFTooManyPagesError as exc:
        await storage.delete_file(pdf_relpath)
        _raise_api_error(
            422,
            exc.code,
            exc.message,
            details={"page_count": exc.page_count, "max_pages": exc.max_pages},
        )
    except PDFError as exc:
        await storage.delete_file(pdf_relpath)
        _raise_api_error(422, exc.code, exc.message)

    await storage.write_json_sidecar(pdf_relpath, extracted)

    att = Attachment(
        conversation_id=conv_id,
        message_id=None,
        attachment_type="pdf",
        original_filename=display_filename,
        mime_type="application/pdf",
        file_size_bytes=file_size,
        storage_relpath=pdf_relpath,
        sha256=sha256_hex,
    )
    db.add(att)
    await db.commit()
    await db.refresh(att)

    return _to_attachment_response(att, extracted.get("stats"), deduplicated=False)


@router.get("/conversations/{conv_id}/attachments", response_model=List[AttachmentResponse])
async def list_attachments(conv_id: int, db: AsyncSession = Depends(get_db)):
    conv = await db.get(Conversation, conv_id)
    if not conv:
        _raise_api_error(404, "NOT_FOUND", "找不到指定的對話室")

    stmt = (
        select(Attachment)
        .where(Attachment.conversation_id == conv_id)
        .order_by(Attachment.id.asc())
    )
    rows = (await db.execute(stmt)).scalars().all()
    storage = StorageService()

    items: List[AttachmentResponse] = []
    for att in rows:
        if att.attachment_type == "image":
            items.append(_to_attachment_response(att, None, image_meta=await _probe_stored_image(storage, att)))
            continue
        sidecar = None
        try:
            sidecar = await storage.read_json_sidecar(att.storage_relpath)
        except Exception:
            sidecar = None
        stats = _sidecar_stats(sidecar)
        items.append(_to_attachment_response(att, stats, deduplicated=False))
    return items


@router.delete("/attachments/{attachment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_attachment(attachment_id: int, db: AsyncSession = Depends(get_db)):
    att = await db.get(Attachment, attachment_id)
    if not att:
        _raise_api_error(404, "NOT_FOUND", "找不到指定的附件")

    relpath = att.storage_relpath
    await db.delete(att)
    await db.commit()

    await StorageService().delete_attachment_files(relpath)
    return None


@router.get("/attachments/{attachment_id}/content")
async def get_attachment_content(attachment_id: int, db: AsyncSession = Depends(get_db)):
    """
    D-046：回傳圖片原檔供前端縮圖與檢視。只限圖片附件（PDF 原文不經此端點外流，#22）；
    回應不含伺服器路徑，下載檔名一律用伺服器產生的名稱。
    """
    att = await db.get(Attachment, attachment_id)
    if not att or att.attachment_type != "image":
        _raise_api_error(404, "NOT_FOUND", "找不到指定的圖片")
    storage = StorageService()
    try:
        abs_path = storage.resolve_safe_path(att.storage_relpath)
    except Exception:
        _raise_api_error(404, "NOT_FOUND", "找不到指定的圖片")
    exists = await run_in_threadpool(abs_path.is_file)
    if not exists:
        _raise_api_error(404, "NOT_FOUND", "圖片檔案已不存在")
    return FileResponse(
        abs_path,
        media_type=att.mime_type,
        headers={"Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff"},
    )


@router.post("/attachments/{attachment_id}/estimate")
async def estimate_attachment(
    attachment_id: int,
    req: EstimateRequest,
    db: AsyncSession = Depends(get_db),
):
    att = await db.get(Attachment, attachment_id)
    if not att:
        _raise_api_error(404, "NOT_FOUND", "找不到指定的附件")
    if att.attachment_type == "image":
        _raise_api_error(422, "ATTACHMENT_NOT_PDF", "PDF 功能只支援 PDF 附件；圖片請直接附在訊息裡")

    key_obj: Optional[APIKey] = None
    if req.api_key_id is not None:
        key_obj = await KeysRepository(db).get_by_id(req.api_key_id, include_deleted=False)
        if not key_obj:
            _raise_api_error(409, "KEY_UNUSABLE", "此金鑰不存在或已被刪除，無法預估")

    try:
        effective_base_url = resolve_effective_base_url(key_obj, req.base_url)
    except BaseUrlOverrideError as exc:
        _raise_api_error(409, "KEY_UNUSABLE", str(exc))

    if key_obj is None and not effective_base_url:
        _raise_api_error(409, "KEY_UNUSABLE", "請先選擇可用 API 金鑰，或設定自架 API 位置")

    storage = StorageService()
    try:
        sidecar = await storage.read_json_sidecar(att.storage_relpath)
        if sidecar is None:
            abs_pdf = storage.resolve_safe_path(att.storage_relpath)
            sidecar = await extract_pdf(abs_pdf, sha256=att.sha256)
            await storage.write_json_sidecar(att.storage_relpath, sidecar)
    except PDFError as exc:
        _raise_api_error(422, exc.code, exc.message)
    except Exception:
        _raise_api_error(422, "PDF_UNREADABLE", "無法讀取附件解析內容")

    stats = _sidecar_stats(sidecar) or {}
    if stats.get("is_scanned_suspected"):
        _raise_api_error(
            422,
            "PDF_SCANNED_SUSPECTED",
            stats.get("scan_note") or "偵測為疑似掃描型 PDF，請先執行 OCR 文字辨識",
            details={"analysis": stats, "ocr_available": int(stats.get("ocr_candidate_pages", 0) or 0) > 0},
        )

    try:
        result = await build_pdf_estimate(
            db=db,
            attachment=att,
            sidecar_data=sidecar,
            key_obj=key_obj,
            model=req.model,
            action_id=req.action_id,
            raw_params=req.params,
            chunk_target_tokens=req.chunk_target_tokens,
            chunk_overlap_tokens=req.chunk_overlap_tokens,
            base_url=effective_base_url,
        )
    except ActionNotFoundError as exc:
        _raise_api_error(404, "NOT_FOUND", str(exc))
    except ActionParamInvalidError as exc:
        _raise_api_error(422, "ACTION_PARAM_INVALID", exc.message, details=exc.details)
    except ActionDocTooLongError as exc:
        _raise_api_error(
            422,
            "ACTION_DOC_TOO_LONG",
            str(exc),
            details={"doc_tokens": exc.doc_tokens, "limit_tokens": exc.limit_tokens},
        )
    except EmbeddingUnavailableError as exc:
        # P3-01：本地 Embedding 未就緒時只停用長文件問答，不呼叫模型（#26）
        _raise_api_error(
            422,
            exc.code,
            f"{exc.message}。{exc.hint}",
            details={"reason": exc.reason, "hint": exc.hint},
        )
    except RetrievalNoMatchError as exc:
        # P3-02 / AC-A2：找不到相關段落，不呼叫模型、不扣額度
        _raise_api_error(
            422,
            exc.code,
            exc.message,
            details={
                "best_score": round(exc.best_score, 4) if exc.best_score is not None else None,
                "min_score": exc.min_score,
            },
        )

    est = result["estimate"]
    proj_tokens = int(est["tokens"]["input_high"]) + int(est["tokens"]["output_high"])
    proj_usd = est["cost"].get("usd_high")
    quota_res = await check_projected_quota(
        db=db,
        key_obj=key_obj,
        model=req.model,
        projected_tokens_high=proj_tokens,
        projected_usd_high=proj_usd,
    )
    if quota_res["blocked"]:
        err_provider = LLMService().get_model_info(req.model, base_url=effective_base_url).get("provider", "unknown")
        _raise_api_error(
            quota_res.get("http_status", 403),
            quota_res["code"],
            quota_res["message"],
            details=quota_res.get("details", {}),
            provider=err_provider,
            model=req.model,
            api_key_alias=key_obj.alias if key_obj else "自架 API",
            upstream_message=None,
            retry_after_seconds=None,
            suspected_windows=[],
            local_estimate=None,
        )

    return est


@router.get("/pdf-actions")
async def get_pdf_actions():
    """回傳第一版 PDF 快速功能註冊表的公開欄位（不含提示詞範本）。"""
    actions = list_public_actions()
    # D-073：長文件問答要用本機 Embedding 模型；先把「這台電腦有沒有準備好」一起回傳，
    # 前端在使用者輸入問題之前就能提示怎麼安裝，而不是按下預估才報錯（只檢查檔案，不載入模型）
    emb = embedding_status()
    for action in actions:
        if action.get("retrieval_fallback"):
            action["retrieval_status"] = {
                "ready": bool(emb.get("ready")),
                "reason": emb.get("reason"),
                "hint": emb.get("hint"),
                "model": emb.get("model"),
            }
    return {"actions": actions}
