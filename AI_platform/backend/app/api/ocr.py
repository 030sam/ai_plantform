"""
掃描檔 OCR API（第三階段模組 C，P3-11，D-042）

端點：
- GET  /api/ocr/status[?refresh=true]           Tesseract 就緒狀態與 OCR 上限（不執行任何辨識）
- POST /api/attachments/{id}/ocr/estimate       待 OCR 頁數、預估時間；engine=vision 另含 Token、費用與 estimate_digest
- POST /api/attachments/{id}/ocr                執行 OCR（SSE：progress / error / aborted / done），可中止

規則：
- OCR 之前不呼叫任何模型（#23）。Tesseract 完全不呼叫模型；視覺模型必須帶相符的 estimate_digest 才會送出。
- 視覺模型逐頁一次呼叫，沿用 MapReduceEngine 的呼叫前額度檢查、不重試、斷線中止與 usage_logs（#24、#5）。
- 完成後一次寫回抽取 sidecar（暫存檔換名）並刪除舊的檢索索引；Tesseract 中止或失敗不寫回任何東西。
  視覺模型中止或失敗時，已完成（已付費）的頁面會寫回，未完成的頁面之後可再執行。
- 回應與 log 不含 OCR 文字（#22）。
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.attachments import _to_analysis_response
from app.api.chat import sse_format
from app.core.config import settings
from app.core.crypto import get_crypto_service
from app.core.database import get_db
from app.models.api_keys import APIKey
from app.models.attachments import Attachment
from app.services.keys_repository import BaseUrlOverrideError, KeysRepository, resolve_effective_base_url
from app.services.llm import LLMService
from app.services.map_reduce import MapReduceEngine
from app.services.ocr import (
    OCR_ENGINES,
    OcrEngineInvalidError,
    OcrEngineNotReadyError,
    OcrError,
    OcrModelNoVisionError,
    compute_ocr_digest,
    estimate_vision_tokens,
    estimated_seconds,
    merge_ocr_results,
    model_supports_vision,
    run_tesseract_ocr,
    run_vision_ocr,
    select_ocr_pages,
    tesseract_status,
)
from app.services.pdf import PDFError, PDFParserBusyError, extract_pdf
from app.services.quota import check_projected_quota
from app.services.storage import StorageService
from app.services.usage import resolve_model_pricing
from app.services.vision import is_custom_endpoint, resolve_vision_support

logger = logging.getLogger("app.api.ocr")

router = APIRouter(prefix="/api", tags=["OCR"])


class OcrEstimateRequest(BaseModel):
    engine: str = Field("tesseract", max_length=16)
    api_key_id: Optional[int] = None
    model: Optional[str] = Field(None, max_length=128)
    base_url: Optional[str] = Field(None, max_length=2048)  # D-067：限制長度，避免超長字串撞到資料庫欄位上限變成 500


class OcrRunRequest(OcrEstimateRequest):
    estimate_digest: Optional[str] = None
    scenario: Optional[str] = "normal"


def _raise(http_status: int, code: str, message: str, details: Optional[Dict[str, Any]] = None, **extra: Any) -> None:
    payload: Dict[str, Any] = {"code": code, "http_status": http_status, "message": message, "details": details or {}}
    payload.update(extra)
    raise HTTPException(status_code=http_status, detail={"error": payload})


@router.get("/ocr/status")
async def get_ocr_status(refresh: bool = False):
    """供前端掃描提示卡顯示哪些引擎可用（只執行 tesseract --version / --list-langs，不辨識）。
    refresh=true 時略過 60 秒快取（PO 剛安裝完 Tesseract、按「重新檢查」時使用）。"""
    from fastapi.concurrency import run_in_threadpool

    tess = await run_in_threadpool(tesseract_status, refresh)
    return {
        "engines": list(OCR_ENGINES),
        "default_engine": "tesseract",
        "tesseract": tess,
        "max_pages": int(settings.MAX_OCR_PAGES),
        "langs": settings.OCR_LANGS,
    }


async def _load_attachment_and_sidecar(db: AsyncSession, attachment_id: int):
    att = await db.get(Attachment, attachment_id)
    if not att:
        _raise(404, "NOT_FOUND", "找不到指定的附件")
    if att.attachment_type == "image":
        # D-046：OCR 只處理 PDF；圖片請直接附在訊息裡給支援看圖的模型
        _raise(422, "ATTACHMENT_NOT_PDF", "OCR 只支援 PDF 附件")
    storage = StorageService()
    try:
        sidecar = await storage.read_json_sidecar(att.storage_relpath)
        if sidecar is None:
            abs_pdf = storage.resolve_safe_path(att.storage_relpath)
            sidecar = await extract_pdf(abs_pdf, sha256=att.sha256)
            await storage.write_json_sidecar(att.storage_relpath, sidecar)
    except PDFError as exc:
        _raise(422, exc.code, exc.message)
    except Exception:
        _raise(422, "PDF_UNREADABLE", "無法讀取附件解析內容")
    return att, storage, sidecar


async def _build_ocr_estimate(db: AsyncSession, att: Attachment, sidecar: Dict[str, Any], req: OcrEstimateRequest) -> Dict[str, Any]:
    """建立 OCR 預估（不呼叫任何模型）。回傳 {"estimate": 回應, "key_obj", "base_url", "pages", "provider"}。"""
    from fastapi.concurrency import run_in_threadpool

    engine = (req.engine or "tesseract").strip().lower()
    if engine not in OCR_ENGINES:
        raise OcrEngineInvalidError(f"不支援的 OCR 引擎：{engine}（可用：{', '.join(OCR_ENGINES)}）")

    pages = select_ocr_pages(sidecar)
    tess = await run_in_threadpool(tesseract_status)
    base: Dict[str, Any] = {
        "engine": engine,
        "pages": pages,
        "page_count": len(pages),
        "estimated_seconds": estimated_seconds(engine, len(pages)),
        "tesseract": tess,
        "vision": None,
        "requires_confirmation": engine == "vision",
        "warnings": [],
    }

    if engine == "tesseract":
        if not tess["ready"]:
            raise OcrEngineNotReadyError(
                tess.get("hint") or "Tesseract 尚未就緒",
                details={"reason": tess.get("reason"), "missing_langs": tess.get("missing_langs"), "path": tess.get("path")},
            )
        base["estimate_digest"] = compute_ocr_digest(att.sha256 or "", engine, pages, None, None, None)
        return {"estimate": base, "key_obj": None, "base_url": None, "pages": pages, "provider": None}

    # --- 視覺模型 ---
    if not req.model:
        raise OcrModelNoVisionError("視覺模型 OCR 需要先選擇模型")
    key_obj: Optional[APIKey] = None
    if req.api_key_id is not None:
        key_obj = await KeysRepository(db).get_by_id(req.api_key_id, include_deleted=False)
        if not key_obj:
            _raise(409, "KEY_UNUSABLE", "此金鑰不存在或已被刪除，無法執行視覺模型 OCR")
    try:
        effective_base_url = resolve_effective_base_url(key_obj, req.base_url)
    except BaseUrlOverrideError as exc:
        _raise(409, "KEY_UNUSABLE", str(exc))
    if key_obj is None and not effective_base_url:
        _raise(409, "KEY_UNUSABLE", "請先選擇可用 API 金鑰，或設定自架 API 位置")

    info = LLMService().get_model_info(req.model, base_url=effective_base_url)
    provider = str(info.get("provider") or "unknown")
    # D-061：自架端點（LM Studio 等）跟聊天附圖一樣，依使用者勾選的「這個模型支援看圖」（D-046）；
    # 原本只查註冊表與 LiteLLM，自架模型一律被判成不能看圖，視覺模型 OCR 完全不能用。
    if is_custom_endpoint(effective_base_url):
        vision_ok = bool((await resolve_vision_support(req.model, effective_base_url)).get("supports_vision"))
        no_vision_hint = "自架模型請先在輸入框附一張圖片，勾選「這個模型支援看圖」後再試"
    else:
        vision_ok = model_supports_vision(req.model, info.get("litellm_model"))
        no_vision_hint = "請改選可看圖的模型，或在 config/model_registry.json 修改設定"
    if not vision_ok:
        raise OcrModelNoVisionError(
            f"模型 {req.model} 未標記為可看圖（supports_vision），無法做視覺模型 OCR；{no_vision_hint}",
            details={"model": req.model},
        )

    tokens = estimate_vision_tokens(len(pages))
    billing_mode = (key_obj.billing_mode or "free").lower() if key_obj else "free"
    if billing_mode != "paid":
        cost: Dict[str, Any] = {"usd_low": 0.0, "usd_high": 0.0, "reason": None}
    else:
        pricing = await resolve_model_pricing(db, req.model)
        if pricing is None:
            cost = {"usd_low": None, "usd_high": None, "reason": "price_unknown"}
        else:
            in_pm = float(pricing["input_price_per_m"])
            out_pm = float(pricing["output_price_per_m"])
            cost = {
                "usd_low": round(tokens["input_low"] / 1e6 * in_pm + tokens["output_low"] / 1e6 * out_pm, 6),
                "usd_high": round(tokens["input_high"] / 1e6 * in_pm + tokens["output_high"] / 1e6 * out_pm, 6),
                "reason": None,
            }
    warnings: List[str] = ["OCR_IMAGES_SENT"]
    if key_obj is not None and billing_mode == "free":
        warnings.append("FREE_TIER_DATA_POLICY")

    base["vision"] = {
        "model": req.model,
        "provider": provider,
        "api_key_alias": key_obj.alias if key_obj else "自架 API",
        "calls": len(pages),
        "tokens": {**tokens, "is_estimated": True},
        "cost": cost,
        "dpi": int(settings.OCR_VISION_DPI),
    }
    base["warnings"] = warnings
    base["estimate_digest"] = compute_ocr_digest(
        att.sha256 or "", engine, pages, key_obj.id if key_obj else None, req.model, tokens
    )
    return {"estimate": base, "key_obj": key_obj, "base_url": effective_base_url, "pages": pages, "provider": provider}


def _raise_ocr_error(exc: OcrError) -> None:
    _raise(422, exc.code, exc.message, details=exc.details)


@router.post("/attachments/{attachment_id}/ocr/estimate")
async def estimate_ocr(attachment_id: int, req: OcrEstimateRequest, db: AsyncSession = Depends(get_db)):
    att, _storage, sidecar = await _load_attachment_and_sidecar(db, attachment_id)
    try:
        bundle = await _build_ocr_estimate(db, att, sidecar, req)
    except OcrError as exc:
        _raise_ocr_error(exc)
    est = bundle["estimate"]
    if est["engine"] == "vision":
        await _check_vision_quota(db, bundle, req)
    return est


async def _check_vision_quota(db: AsyncSession, bundle: Dict[str, Any], req: OcrEstimateRequest) -> None:
    vision = bundle["estimate"]["vision"]
    quota_res = await check_projected_quota(
        db=db,
        key_obj=bundle["key_obj"],
        model=req.model,
        projected_tokens_high=int(vision["tokens"]["input_high"]) + int(vision["tokens"]["output_high"]),
        projected_usd_high=vision["cost"].get("usd_high"),
    )
    if quota_res["blocked"]:
        _raise(
            quota_res.get("http_status", 403),
            quota_res["code"],
            quota_res["message"],
            details=quota_res.get("details", {}),
            provider=bundle["provider"],
            model=req.model,
            api_key_alias=vision["api_key_alias"],
        )


@router.post("/attachments/{attachment_id}/ocr")
async def run_ocr(attachment_id: int, req: OcrRunRequest, request: Request, db: AsyncSession = Depends(get_db)):
    att, storage, sidecar = await _load_attachment_and_sidecar(db, attachment_id)
    try:
        bundle = await _build_ocr_estimate(db, att, sidecar, req)
    except OcrError as exc:
        _raise_ocr_error(exc)
    est = bundle["estimate"]
    engine = est["engine"]
    pages: List[int] = bundle["pages"]

    decrypted_key = "local-no-key"
    key_obj: Optional[APIKey] = bundle["key_obj"]
    if engine == "vision":
        # #23：視覺模型一定要帶預估卡上的 estimate_digest，且與伺服端重算的一致
        provided = (req.estimate_digest or "").strip()
        if not provided:
            _raise(status.HTTP_409_CONFLICT, "ESTIMATE_NOT_CONFIRMED", "尚未確認視覺模型 OCR 的 Token 與費用預估，請先預估並確認")
        if provided != est["estimate_digest"]:
            _raise(status.HTTP_409_CONFLICT, "ESTIMATE_STALE", "OCR 預估已過期或與目前設定不符，請重新預估後再確認")
        await _check_vision_quota(db, bundle, req)
        if key_obj is not None:
            try:
                decrypted_key = get_crypto_service().decrypt(key_obj.encrypted_key or "")
            except Exception:
                raise HTTPException(status_code=500, detail="金鑰解密失敗，請檢查 Master Key 設定")

    relpath = att.storage_relpath
    abs_pdf = storage.resolve_safe_path(relpath)
    model_name = req.model
    base_url = bundle["base_url"]
    provider = bundle["provider"] or "unknown"
    api_key_id = key_obj.id if key_obj else None
    api_key_alias = key_obj.alias if key_obj else "自架 API"
    api_key_billing = key_obj.billing_mode if key_obj else "free"
    scenario = req.scenario or "normal"

    async def _save(results: Dict[int, Dict[str, Any]]) -> Dict[str, Any]:
        merged = merge_ocr_results(sidecar, results, engine, model=model_name if engine == "vision" else None)
        await storage.replace_json_sidecar(relpath, merged)
        await storage.delete_index_sidecar(relpath)
        return merged

    async def event_generator():
        yield sse_format("meta", {"engine": engine, "total": len(pages), "pages": pages})
        if engine == "tesseract":
            gen = run_tesseract_ocr(abs_pdf, pages, is_disconnected=request.is_disconnected)
        else:
            gen = run_vision_ocr(
                abs_pdf,
                pages,
                engine=MapReduceEngine(),
                model_name=model_name,
                decrypted_key=decrypted_key,
                base_url=base_url,
                api_key_id=api_key_id,
                api_key_alias=api_key_alias,
                api_key_billing=api_key_billing,
                provider=provider,
                scenario=scenario,
                is_disconnected=request.is_disconnected,
            )
        try:
            async for item in gen:
                kind = item.get("kind")
                if kind == "progress":
                    yield sse_format("progress", {k: v for k, v in item.items() if k != "kind"})
                elif kind == "result":
                    merged = await _save(item["results"])
                    analysis = _to_analysis_response(merged.get("stats"))
                    yield sse_format("done", {
                        "engine": engine,
                        "analysis": analysis.model_dump() if analysis else None,
                        "ocr": (merged.get("stats") or {}).get("ocr"),
                    })
                    return
                elif kind == "aborted":
                    saved = 0
                    partial = item.get("results") or {}
                    if engine == "vision" and partial:
                        await _save(partial)
                        saved = len(partial)
                    yield sse_format("aborted", {"engine": engine, "saved_pages": saved})
                    return
                elif kind == "error":
                    saved = 0
                    partial = item.get("results") or {}
                    if partial:
                        await _save(partial)
                        saved = len(partial)
                    yield sse_format("error", {"error": item.get("error"), "page": item.get("page"), "saved_pages": saved})
                    return
        except OcrEngineNotReadyError as exc:
            yield sse_format("error", {"error": {"code": exc.code, "message": exc.message, "details": exc.details}})
        except PDFParserBusyError as exc:
            yield sse_format("error", {"error": {"code": exc.code, "message": exc.message, "details": {}}})
        except Exception as exc:  # 不把例外內容（可能含文件文字）送出
            logger.warning("OCR 執行失敗：%s", type(exc).__name__)
            yield sse_format("error", {"error": {"code": "OCR_FAILED", "message": "OCR 執行失敗，未寫回任何結果", "details": {}}})
        finally:
            try:
                await gen.aclose()
            except Exception:
                pass

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )
