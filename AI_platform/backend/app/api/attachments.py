"""
PDF 附件管理、預估確認與快速功能目錄 API (P2-03, P2-06, P2-11, P2-16)

端點清單 (依 09-phase2-api-contract.md)：
- POST   /api/conversations/{conv_id}/attachments   上傳 PDF、驗證、UUID 存檔、sha256 去重、抽取與掃描檔偵測
- GET    /api/conversations/{conv_id}/attachments   列出對話附件（不含伺服器路徑與全文）
- DELETE /api/attachments/{attachment_id}           刪除 DB 列與實檔／sidecar（204）
- POST   /api/attachments/{attachment_id}/estimate  切塊與 Token／費用預估（不呼叫模型）
- GET    /api/pdf-actions                           取得預設快速功能公開目錄（不含提示詞）
"""

import datetime
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.models.api_keys import APIKey
from app.models.attachments import Attachment
from app.models.conversations import Conversation
from app.services.keys_repository import KeysRepository
from app.services.llm import LLMService
from app.services.pdf import (
    PDFEncryptedError,
    PDFError,
    PDFTooManyPagesError,
    PDFUnreadableError,
    extract_pdf,
)
from app.services.pdf_actions import (
    ActionNotFoundError,
    ActionParamInvalidError,
    list_public_actions,
)
from app.services.pdf_chunker import (
    ActionDocTooLongError,
    build_pdf_estimate,
)
from app.services.quota import check_key_quota
from app.services.storage import (
    AttachmentTooLargeError,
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


class AttachmentResponse(BaseModel):
    id: int
    conversation_id: int
    attachment_type: str
    original_filename: str
    mime_type: str
    file_size_bytes: int
    analysis: Optional[AttachmentAnalysisResponse] = None
    created_at: datetime.datetime
    deduplicated: bool = False


class EstimateRequest(BaseModel):
    api_key_id: Optional[int] = None
    model: str = Field(..., min_length=1, max_length=128)
    base_url: Optional[str] = None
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
    )


def _to_attachment_response(
    att: Attachment,
    stats: Optional[Dict[str, Any]],
    deduplicated: bool = False,
) -> AttachmentResponse:
    return AttachmentResponse(
        id=att.id,
        conversation_id=att.conversation_id,
        attachment_type=att.attachment_type,
        original_filename=att.original_filename,
        mime_type=att.mime_type,
        file_size_bytes=int(att.file_size_bytes),
        analysis=_to_analysis_response(stats),
        created_at=att.created_at,
        deduplicated=deduplicated,
    )


async def check_projected_quota(
    db: AsyncSession,
    key_obj: Optional[APIKey],
    model: str,
    projected_tokens_high: int = 0,
    projected_usd_high: Optional[float] = None,
) -> Dict[str, Any]:
    """
    整合 P1-25 check_key_quota 與 P2-06/08「已用量 + 本次預估高值 >= 硬上限」檢查。
    """
    base_res = await check_key_quota(db, key_obj, model)
    if base_res["blocked"]:
        return base_res

    if key_obj is None or (key_obj.billing_mode or "free").lower() != "paid":
        return base_res

    used_tokens = int(base_res.get("used_tokens", 0))
    used_usd = float(base_res.get("used_usd", 0.0))

    if key_obj.hard_limit_tokens is not None and (used_tokens + projected_tokens_high) >= key_obj.hard_limit_tokens:
        return {
            "blocked": True,
            "code": "QUOTA_HARD_LIMIT",
            "http_status": 403,
            "message": (
                f"已用量加上本次預估（{used_tokens:,} + {projected_tokens_high:,}）"
                f"將超過當月 Token 硬上限（{key_obj.hard_limit_tokens:,}），已拒絕執行。"
            ),
            "warnings": [],
            "used_tokens": used_tokens,
            "used_usd": used_usd,
            "details": {
                "limit_type": "tokens",
                "used": used_tokens,
                "projected": projected_tokens_high,
                "limit": key_obj.hard_limit_tokens,
            },
        }

    hard_usd = float(key_obj.hard_limit_usd) if key_obj.hard_limit_usd is not None else None
    if hard_usd is not None and projected_usd_high is not None:
        if (used_usd + float(projected_usd_high)) >= hard_usd:
            return {
                "blocked": True,
                "code": "QUOTA_HARD_LIMIT",
                "http_status": 403,
                "message": (
                    f"已用量加上本次預估費用（${used_usd:.4f} + ${projected_usd_high:.4f}）"
                    f"將超過當月費用硬上限（${hard_usd:.4f} USD），已拒絕執行。"
                ),
                "warnings": [],
                "used_tokens": used_tokens,
                "used_usd": used_usd,
                "details": {
                    "limit_type": "usd",
                    "used": round(used_usd, 6),
                    "projected": round(float(projected_usd_high), 6),
                    "limit": hard_usd,
                },
            }

    return base_res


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
    if not base_name or Path(base_name).suffix.lower() != ".pdf":
        _raise_api_error(
            415,
            "ATTACHMENT_TYPE_UNSUPPORTED",
            "僅支援 .pdf 副檔名的 PDF 檔案",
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
        return _to_attachment_response(existing, sidecar.get("stats"), deduplicated=True)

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
        sidecar = None
        try:
            sidecar = await storage.read_json_sidecar(att.storage_relpath)
        except Exception:
            sidecar = None
        stats = sidecar.get("stats") if isinstance(sidecar, dict) else None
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


@router.post("/attachments/{attachment_id}/estimate")
async def estimate_attachment(
    attachment_id: int,
    req: EstimateRequest,
    db: AsyncSession = Depends(get_db),
):
    att = await db.get(Attachment, attachment_id)
    if not att:
        _raise_api_error(404, "NOT_FOUND", "找不到指定的附件")

    key_obj: Optional[APIKey] = None
    if req.api_key_id is not None:
        key_obj = await KeysRepository(db).get_by_id(req.api_key_id, include_deleted=False)
        if not key_obj:
            _raise_api_error(409, "KEY_UNUSABLE", "此金鑰不存在或已被刪除，無法預估")

    req_base_url = (req.base_url or "").strip() or None
    key_base_url = (key_obj.base_url or "").strip() if key_obj and key_obj.base_url else None
    effective_base_url = req_base_url or key_base_url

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

    stats = sidecar.get("stats") or {}
    if stats.get("is_scanned_suspected"):
        _raise_api_error(
            422,
            "PDF_SCANNED_SUSPECTED",
            stats.get("scan_note") or "偵測為疑似掃描型 PDF，本系統不支援 OCR，無法執行模型處理",
            details={"analysis": stats},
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
    return {"actions": list_public_actions()}
