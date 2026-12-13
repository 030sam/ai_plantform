import json
import re
import asyncio
import datetime
import logging
from dataclasses import dataclass, replace as dataclass_replace
from typing import Annotated, Awaitable, Callable, List, Literal, Optional, Dict, Any, Tuple, Union
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel, BeforeValidator, Field
from app.core.database import get_db, AsyncSessionLocal
from app.core.crypto import get_crypto_service, CryptoService
from app.models.conversations import Conversation
from app.models.chat_modes import ChatMode
from app.models.messages import Message
from app.models.api_keys import APIKey
from app.services.keys_repository import BaseUrlOverrideError, KeysRepository, resolve_effective_base_url
from app.services.llm import LLMService
from app.services.usage import UsageService, compute_request_cost, describe_tier_impact, resolve_model_pricing
from app.services.quota import check_projected_quota
from app.services.fake_provider import FakeProviderError
from app.services.web_search import (
    WEB_SEARCH_PROVIDER,
    WEB_SEARCH_USAGE_MODEL,
    SearchOutcome,
    WebSearchError,
    WebSearchService,
    build_query,
    build_query_rewrite_messages,
    inject_search_results,
    mask_upstream_message,
    parse_rewritten_query,
    projected_search_tokens,
)
from app.models.attachments import Attachment
from app.services.reasoning import (
    ReasoningTagSplitter,
    build_reasoning_metadata,
    extract_reasoning_delta,
)
from app.services.thinking_support import resolve_thinking_support, thinking_request_kwargs
from app.services.stream_finalizer import run_cleanup, run_finalizer, run_finalizer_in_finally
from app.services import active_turns
from app.core.config import settings
from fastapi.concurrency import run_in_threadpool

logger = logging.getLogger("app.api.chat")
router = APIRouter(prefix="/api/conversations", tags=["Chat"])


_AUTH_TEXT_RE = re.compile(
    r"api[_ ]key[_ ](?:invalid|not[_ ]valid|missing|not[_ ]found)"
    r"|(?:invalid|incorrect|missing|no)[_ ]api[_ ]key"
)


def classify_chat_error(
    e: Exception,
    model_name: str,
    api_key_alias: str,
    decrypted_key: str = "",
    base_url: Optional[str] = None,
    local_estimate: Optional[Dict[str, int]] = None,
    suspected_windows: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    依 06-spec-amendments.md §B.4.1 與 04-api-contract.md 6.4:
    把上游或系統例外分類為：
    RATE_LIMITED, QUOTA_EXHAUSTED, AUTH_FAILED, MODEL_NOT_FOUND, TIMEOUT, NETWORK_ERROR, SERVER_ERROR, UNKNOWN
    並遮罩金鑰與自架位址、長度截斷、解析 retry_after_seconds。
    """
    raw_msg = str(e)
    masked_msg = raw_msg
    if decrypted_key and len(decrypted_key) >= 6:
        masked_msg = masked_msg.replace(decrypted_key, "[MASKED_KEY]")
    if base_url and base_url.strip():
        masked_msg = masked_msg.replace(base_url.strip(), "[MASKED_URL]")
    masked_msg = CryptoService.mask_secrets_in_text(masked_msg)
    # 截斷過長錯誤字串（上限 500 字）
    if len(masked_msg) > 500:
        masked_msg = masked_msg[:500] + "... (truncated)"

    provider = LLMService().get_model_info(model_name, base_url=base_url).get("provider", "unknown")

    http_status: Optional[int] = None
    retry_after_seconds: Optional[int] = None
    code: str = "UNKNOWN"
    user_message: str = "處理請求時發生未預期的錯誤"
    resolved_suspected: Optional[List[str]] = list(suspected_windows) if suspected_windows is not None else None
    resolved_estimate: Optional[Dict[str, int]] = dict(local_estimate) if local_estimate is not None else None

    if isinstance(e, FakeProviderError):
        http_status = e.status_code
        code = e.error_code
        retry_after_seconds = e.retry_after
    else:
        # 嘗試從例外屬性讀取 status_code 或 response
        http_status = getattr(e, "status_code", None)
        if http_status is None:
            resp = getattr(e, "response", None)
            if resp:
                http_status = getattr(resp, "status_code", None)

        # 嘗試讀取 retry_after
        retry_val = getattr(e, "retry_after", None)
        if retry_val is not None:
            try:
                retry_after_seconds = int(retry_val)
            except (ValueError, TypeError):
                pass

        # 嘗試從 headers 讀取 retry-after
        if retry_after_seconds is None:
            headers = getattr(e, "headers", None) or getattr(getattr(e, "response", None), "headers", None)
            if headers and hasattr(headers, "get"):
                header_retry = headers.get("retry-after") or headers.get("Retry-After")
                if header_retry:
                    try:
                        retry_after_seconds = int(header_retry)
                    except (ValueError, TypeError):
                        pass

        # 從訊息本文 regex 解析 retry 秒數 (例如 "retry after 15s" 或 "retry in 10 seconds")
        if retry_after_seconds is None:
            retry_match = re.search(r'retry\s+(?:after|in)\s+(\d+)\s*(?:seconds|s)?', raw_msg, re.IGNORECASE)
            if retry_match:
                try:
                    retry_after_seconds = int(retry_match.group(1))
                except (ValueError, TypeError):
                    pass

        # 判斷分類 code
        err_lower = raw_msg.lower()
        class_name = e.__class__.__name__.lower()

        # 掃描 M5：只有在上游沒給 HTTP 狀態碼時才看文字；「429」要是獨立數字，
        # 避免把「…14290 tokens…」這種內容誤判成流量限制。
        text_says_rate_limited = http_status is None and (
            "ratelimit" in class_name
            or "rate_limit" in class_name
            or "rate limit" in err_lower
            or re.search(r"\b429\b", err_lower) is not None
            or "resource_exhausted" in err_lower
            or "resource has been exhausted" in err_lower
        )
        # 「api_key」單獨出現（例如參數名稱）不代表金鑰錯誤，要搭配 invalid／missing 等字
        text_says_auth_failed = (
            "unauthorized" in err_lower
            or "invalid api key" in err_lower
            or _AUTH_TEXT_RE.search(err_lower) is not None
        )

        if http_status == 429 or text_says_rate_limited:
            if "quota" in err_lower or ("exhausted" in err_lower and "rate" not in err_lower):
                code = "QUOTA_EXHAUSTED"
                http_status = http_status or 429
            else:
                code = "RATE_LIMITED"
                http_status = http_status or 429
        elif http_status in (401, 403) or "auth" in class_name or "permission" in class_name or text_says_auth_failed:
            code = "AUTH_FAILED"
            http_status = http_status or 401
        elif http_status == 404 or "notfound" in class_name or "not found" in err_lower or "is not found for api version" in err_lower:
            code = "MODEL_NOT_FOUND"
            http_status = http_status or 404
        elif http_status in (408, 504) or "timeout" in class_name or "timed out" in err_lower:
            code = "TIMEOUT"
            http_status = http_status or 408
        elif "connection" in class_name or "network" in class_name or "connection error" in err_lower or "connecterror" in class_name:
            code = "NETWORK_ERROR"
            http_status = http_status or 503
        elif "provider not provided" in err_lower or "llm provider not provided" in err_lower or "badrequesterror" in class_name or "bad_request" in err_lower:
            code = "INVALID_REQUEST"
            http_status = http_status or 400
        elif http_status in (500, 502, 503) or "server" in class_name:
            code = "SERVER_ERROR"
            http_status = http_status or 500
        else:
            code = "UNKNOWN"
            http_status = http_status or 500

    # 給使用者看的簡短說明 (繁體中文)
    if code == "RATE_LIMITED":
        user_message = "請求過於頻繁（達到 Rate Limit），請稍後再試"
        if resolved_suspected is None:
            resolved_suspected = []
    elif code == "QUOTA_EXHAUSTED":
        user_message = "額度已用罄（Quota Exhausted），請至供應商控制台確認額度"
        if resolved_suspected is None:
            resolved_suspected = []
    elif code == "AUTH_FAILED":
        user_message = "金鑰無效或身分驗證失敗，請檢查 API Key 是否正確"
    elif code == "MODEL_NOT_FOUND":
        user_message = f"模型不存在或無法存取：{model_name}"
    elif code == "TIMEOUT":
        user_message = "呼叫模型逾時，請稍後重試"
    elif code == "NETWORK_ERROR":
        if base_url and base_url.strip():
            # D-073：自架模型（LM Studio、Ollama…）沒開時最常見，直接說要檢查哪裡
            user_message = (
                "連不到設定的 API 位置（自架模型伺服器）：請確認伺服器已經啟動"
                "（LM Studio 要載入模型並在 Developer 分頁按 Start Server），網址與埠號也正確"
            )
        else:
            user_message = "網路連線異常，無法連線至模型供應商"
    elif code == "SERVER_ERROR":
        user_message = "模型供應商或伺服器發生內部錯誤"
    elif code == "INVALID_REQUEST":
        user_message = "模型調用參數或前綴設定不正確，請確認模型供應商設定"
    else:
        user_message = "處理請求時發生未預期的錯誤"

    return {
        "code": code,
        "http_status": http_status,
        "provider": provider,
        "model": model_name,
        "api_key_alias": api_key_alias,
        "message": user_message,
        "upstream_message": masked_msg,
        "retry_after_seconds": retry_after_seconds,
        "suspected_windows": resolved_suspected,
        "local_estimate": resolved_estimate,
        "details": {}
    }


class TextContentBlock(BaseModel):
    type: Literal["text"] = "text"
    text: str


class FileContentBlock(BaseModel):
    type: Literal["file"]
    attachment_id: int
    mime_type: str = "application/pdf"
    filename: str


class ImageContentBlock(BaseModel):
    # D-046：只存 attachment_id 與檔名（#7）；檔名與 mime_type 一律以資料庫為準，前端送的值會被覆寫
    type: Literal["image"]
    attachment_id: int
    mime_type: str = "image/png"
    filename: Optional[str] = Field(None, max_length=255)
    caption: Optional[str] = Field(None, max_length=500)


def _chat_error(http_status: int, code: str, message: str, model_name: str, details: Optional[Dict[str, Any]] = None) -> None:
    raise HTTPException(
        status_code=http_status,
        detail={
            "error": {
                "code": code,
                "http_status": http_status,
                "provider": None,
                "model": model_name,
                "api_key_alias": None,
                "message": message,
                "upstream_message": None,
                "retry_after_seconds": None,
                "suspected_windows": [],
                "local_estimate": None,
                "details": details or {},
            }
        },
    )


async def _validate_image_blocks(
    db: AsyncSession,
    conv_id: int,
    image_blocks: List["ImageContentBlock"],
    model_name: str,
    base_url: Optional[str],
) -> List[Attachment]:
    """
    D-046（P3-22）：檢查本次訊息的圖片。全部在建立訊息、呼叫模型之前完成，不通過就 422（不扣額度）。
    - 張數上限 MAX_IMAGES_PER_MESSAGE
    - 每張都必須是本對話的圖片附件
    - 模型必須支援看圖（自架模型依使用者勾選，D-045 第 4 點）
    """
    max_images = int(settings.MAX_IMAGES_PER_MESSAGE)
    if len(image_blocks) > max_images:
        _chat_error(
            422,
            "TOO_MANY_IMAGES",
            f"每則訊息最多附 {max_images} 張圖片",
            model_name,
            {"count": len(image_blocks), "max_images": max_images},
        )
    attachments: List[Attachment] = []
    seen: set = set()
    for blk in image_blocks:
        if blk.attachment_id in seen:
            _chat_error(422, "IMAGE_ATTACHMENT_INVALID", "同一張圖片重複附加", model_name)
        seen.add(blk.attachment_id)
        att = await db.get(Attachment, blk.attachment_id)
        if att is None or att.conversation_id != conv_id or att.attachment_type != "image":
            _chat_error(
                422,
                "IMAGE_ATTACHMENT_INVALID",
                "找不到這張圖片，或它不屬於目前的對話，請重新附加",
                model_name,
                {"attachment_id": blk.attachment_id},
            )
        attachments.append(att)

    from app.services.vision import resolve_vision_support

    vision = await resolve_vision_support(model_name, base_url)
    if not vision["supports_vision"]:
        if vision.get("custom_endpoint"):
            msg = (
                f"模型「{model_name}」尚未標記為支援看圖。若它可以看圖（例如 LM Studio 載入了含 mmproj 的模型），"
                "請在附圖區勾選「這個模型支援看圖」後再送出。"
            )
        else:
            msg = f"模型「{model_name}」不支援看圖，請改選支援看圖的模型，或移除圖片後再送出。"
        _chat_error(422, "MODEL_NO_VISION", msg, model_name, {"source": vision.get("source")})
    return attachments


async def _build_image_parts(storage_relpaths: List[str]) -> List[Dict[str, Any]]:
    """
    D-046：送出前才在記憶體讀檔、必要時縮小，轉成 OpenAI 相容的 image_url 區塊（LiteLLM 轉成各家格式）。
    data URL 只存在這次請求的記憶體中，不寫 log、不存 DB（#7、#21）。讀檔與縮圖放 threadpool（#3）。
    """
    from app.services.images import build_image_data_url
    from app.services.storage import StorageService

    storage = StorageService()
    parts: List[Dict[str, Any]] = []
    for relpath in storage_relpaths:
        abs_path = storage.resolve_safe_path(relpath)
        data_url, _meta = await run_in_threadpool(
            build_image_data_url,
            abs_path,
            int(settings.IMAGE_SEND_MAX_EDGE_PX),
            int(settings.MAX_IMAGE_PIXELS),
        )
        parts.append({"type": "image_url", "image_url": {"url": data_url}})
    return parts


def _attach_images_to_last_user(messages: List[Dict[str, Any]], image_parts: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """把本次圖片接到正規化後最後一則 user 訊息（Normalizer 保證最後一則為 user）。回傳新清單，不改原本的。"""
    if not image_parts or not messages:
        return messages
    out = [dict(m) for m in messages]
    last = out[-1]
    text = str(last.get("content") or "")
    content: List[Dict[str, Any]] = []
    if text:
        content.append({"type": "text", "text": text})
    content.extend(image_parts)
    last["content"] = content
    return out


def _default_block_type(v: Any) -> Any:
    if isinstance(v, dict) and "type" not in v:
        return {**v, "type": "text"}
    return v


ContentBlock = Annotated[
    Union[TextContentBlock, FileContentBlock, ImageContentBlock],
    BeforeValidator(_default_block_type),
    Field(discriminator="type"),
]


class WebSearchOptions(BaseModel):
    """D-050：這則訊息要先做網頁搜尋。key_id 省略時用最早建立的 Tavily 金鑰。"""
    key_id: Optional[int] = None
    scenario: Optional[str] = "normal"  # 測試用（Mock）：normal | empty | injection | auth | 429 | quota | server_error | hang
    # D-053：先讓回答用的模型把問題整理成一行搜尋關鍵字（多一次模型呼叫）；False 時直接用原文字
    rewrite_query: bool = True


class ChatRequest(BaseModel):
    content_blocks: List[ContentBlock] = Field(..., min_length=1)
    api_key_id: Optional[int] = None
    model: str = Field(..., max_length=255)  # D-067：限制長度，避免超長字串撞到資料庫欄位上限變成 500
    base_url: Optional[str] = Field(None, max_length=2048)
    mode_id: Optional[int] = None
    scenario: Optional[str] = "normal"  # 測試用：normal | 429 | mid_error
    # D-034：使用者已在介面按下「同意」接受長上下文階梯價
    confirm_tiered_pricing: bool = False
    # D-050：網頁搜尋（預設關閉，每則訊息手動開啟）
    web_search: Optional[WebSearchOptions] = None
    # D-052／D-059：使用者開了「思考」。後端先判斷模型能不能思考（不發訊息測試），能的才依供應商送參數，不能的忽略
    thinking: bool = False


@dataclass
class WebSearchPlan:
    """D-050：檢查通過、準備執行的搜尋（還沒連外）。"""
    key_obj: APIKey
    query: str
    scenario: str = "normal"
    # D-053：送 Tavily 前先讓模型整理關鍵字（WEB_SEARCH_REWRITE_QUERY 關閉時一律 False）
    rewrite_query: bool = False


def message_text(blocks: Any) -> str:
    """訊息區塊裡的文字（搜尋關鍵字用；圖片與 PDF 不算）。"""
    if not isinstance(blocks, list):
        return ""
    parts: List[str] = []
    for b in blocks:
        if isinstance(b, TextContentBlock):
            parts.append(b.text)
        elif isinstance(b, dict) and b.get("type") == "text" and b.get("text"):
            parts.append(str(b["text"]))
    return "\n".join(parts)


async def resolve_web_search_plan(
    db: AsyncSession,
    options: Optional[WebSearchOptions],
    text: str,
    model_name: str,
) -> WebSearchPlan:
    """
    D-050：搜尋前的檢查（不連外）：要有文字、要有可用的 Tavily 金鑰。
    不通過時不建訊息、不搜尋、不呼叫模型。
    """
    options = options or WebSearchOptions()
    query = build_query(text)
    if not query:
        _chat_error(422, "WEB_SEARCH_EMPTY_QUERY", "開啟搜尋時要輸入文字問題（只附圖片不能搜尋）", model_name)
    repo = KeysRepository(db)
    if options.key_id is not None:
        key = await repo.get_by_id(options.key_id, include_deleted=False)
        if key is None or (key.provider or "").lower() != WEB_SEARCH_PROVIDER or not key.encrypted_key:
            _chat_error(409, "WEB_SEARCH_KEY_UNUSABLE", "選的搜尋金鑰不存在、已刪除或不是 Tavily 金鑰", model_name)
    else:
        candidates = [
            k for k in await repo.get_all(include_deleted=False)
            if (k.provider or "").lower() == WEB_SEARCH_PROVIDER and k.encrypted_key
        ]
        if not candidates:
            _chat_error(
                422,
                "WEB_SEARCH_NO_KEY",
                "還沒有 Tavily 金鑰：請先到「金鑰管理」新增（供應商選 Tavily），或關閉搜尋再送",
                model_name,
            )
        key = min(candidates, key=lambda k: k.id)
    return WebSearchPlan(
        key_obj=key,
        query=query,
        scenario=options.scenario or "normal",
        rewrite_query=bool(options.rewrite_query and settings.WEB_SEARCH_REWRITE_QUERY),
    )


async def _record_search_usage(
    db: AsyncSession,
    key_obj: APIKey,
    status_str: str,
    http_status_val: Optional[int],
    latency_ms: int,
    error_code: Optional[str] = None,
    error_message: Optional[str] = None,
    retry_after_seconds: Optional[int] = None,
) -> None:
    """每次搜尋寫一筆 usage_logs（Token 0、費用 0；成功／失敗／中止都記）。"""
    try:
        await UsageService(db).record_usage(
            api_key=key_obj,
            model=WEB_SEARCH_USAGE_MODEL,
            input_tokens=0,
            output_tokens=0,
            is_estimated=False,
            status=status_str,
            http_status=http_status_val,
            error_code=error_code,
            error_message=error_message,
            retry_after_seconds=retry_after_seconds,
            latency_ms=latency_ms,
        )
    except Exception:
        logger.exception("寫入搜尋用量紀錄失敗")


_SEARCH_POLL_SECONDS = 0.2

# 掃描 M2：整理搜尋關鍵字時，模型輸出超過這個長度就停止接收（只需要一行字）
REWRITE_MAX_STREAM_CHARS = 4000


def rewrite_output_complete(text: str) -> bool:
    """
    整理關鍵字的輸出是否已經夠用，可以提早停止串流：
    1) 已超過 REWRITE_MAX_STREAM_CHARS 字（模型講個不停時不再浪費 Token）；
    2) 已出現換行，且換行前的內容能解析出一行有效的搜尋字串。
    """
    if len(text) > REWRITE_MAX_STREAM_CHARS:
        return True
    cut = text.rfind("\n")
    return cut > 0 and bool(parse_rewritten_query(text[:cut]))


async def run_web_search(request: Request, db: AsyncSession, plan: WebSearchPlan, model_name: str) -> SearchOutcome:
    """
    D-050：執行一次搜尋（不重試，#16）。前端中止（斷線）時取消請求並記 aborted（#5）。
    失敗時寫一筆 failed 用量後回 HTTP 錯誤；此時還沒建訊息、也沒呼叫模型。
    """
    try:
        search_key = get_crypto_service().decrypt(plan.key_obj.encrypted_key or "")
    except Exception:
        raise HTTPException(status_code=500, detail="Tavily 金鑰解密失敗，請檢查 Master Key 設定")

    start_time = datetime.datetime.now()
    task = asyncio.create_task(WebSearchService().search(plan.query, api_key=search_key, scenario=plan.scenario))
    is_aborted = False
    cancelled = False
    try:
        while not task.done():
            await asyncio.wait({task}, timeout=_SEARCH_POLL_SECONDS)
            if task.done():
                break
            if await request.is_disconnected():
                is_aborted = True
                break
    except (asyncio.CancelledError, GeneratorExit):
        cancelled = True
        raise
    finally:

        async def _stop_search() -> None:
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)

        # D-055：外層被取消時（例如後端關閉）也確實取消搜尋請求
        await run_cleanup(_stop_search(), cancelled)

    latency = int((datetime.datetime.now() - start_time).total_seconds() * 1000)
    if is_aborted or task.cancelled():
        await _record_search_usage(db, plan.key_obj, "aborted", 499, latency)
        _chat_error(499, "CLIENT_ABORTED", "已取消搜尋", model_name)

    exc = task.exception()
    if exc is None:
        await _record_search_usage(db, plan.key_obj, "success", 200, latency)
        return task.result()

    if isinstance(exc, WebSearchError):
        err = exc
    else:
        err = WebSearchError(
            "WEB_SEARCH_FAILED",
            502,
            "搜尋時發生未預期的錯誤，這則訊息沒有送出",
            mask_upstream_message(f"{type(exc).__name__}: {exc}", search_key) or None,
        )
    await _record_search_usage(
        db,
        plan.key_obj,
        "failed",
        err.upstream_status or err.http_status,
        latency,
        error_code=err.code,
        error_message=err.upstream_message,
        retry_after_seconds=err.retry_after_seconds,
    )
    raise HTTPException(
        status_code=err.http_status,
        detail={
            "error": {
                "code": err.code,
                "http_status": err.http_status,
                "provider": WEB_SEARCH_PROVIDER,
                "model": model_name,
                "api_key_alias": plan.key_obj.alias,
                "message": err.message,
                "upstream_message": err.upstream_message,
                "retry_after_seconds": err.retry_after_seconds,
                "suspected_windows": [],
                "local_estimate": None,
                "details": {"phase": "web_search", "upstream_status": err.upstream_status},
            }
        },
    )


# D-053：query_source = model（模型整理過）| original（模型沒給出可用的關鍵字，改用原文字）| off（沒開整理）
QUERY_SOURCE_MODEL = "model"
QUERY_SOURCE_ORIGINAL = "original"
QUERY_SOURCE_OFF = "off"


def last_round_texts(history_rows: List[Message]) -> Tuple[str, str]:
    """上一輪（最後一則完成的回答與它前面的問題）的文字，整理搜尋關鍵字時補代稱用。圖片與 PDF 只留檔名。"""
    from app.services.quick_replies import blocks_to_text

    rows = list(history_rows)
    for i in range(len(rows) - 1, -1, -1):
        m = rows[i]
        if m.role != "assistant" or m.status != "completed":
            continue
        asst_text = blocks_to_text(m.content_blocks).strip()
        if not asst_text:
            continue
        user_text = ""
        for j in range(i - 1, -1, -1):
            if rows[j].role == "user":
                user_text = blocks_to_text(rows[j].content_blocks).strip()
                break
        return user_text, asst_text
    return "", ""


async def rewrite_search_query(
    request: Request,
    db: AsyncSession,
    *,
    messages: List[Dict[str, Any]],
    fallback_query: str,
    model_name: str,
    key_obj: Optional[APIKey],
    decrypted_key: str,
    base_url: Optional[str],
) -> Tuple[str, str]:
    """
    D-053：用這次回答的同一個模型（同一把金鑰／自架網址）把問題整理成一行搜尋關鍵字。
    - 不重試（#16）；前端中止（斷線）時取消上游呼叫、記 aborted、回 499（#5）。
    - 每次呼叫記一筆 usage_logs（成功／失敗／中止都記，model 是回答用的模型）。
    - 模型回錯誤：整輪停止、錯誤完整顯示（code=WEB_SEARCH_QUERY_FAILED，details.upstream_code 是原本的分類），
      此時還沒搜尋、沒建訊息，不會用掉 Tavily 額度。
    - 模型有回但看不出關鍵字：改用原本的文字搜尋（query_source=original）。
    回傳 (關鍵字, query_source)。
    """
    llm_service = LLMService()
    api_key_alias = key_obj.alias if key_obj else "自架 API"
    state: Dict[str, Any] = {"text": "", "usage": None}
    start_time = datetime.datetime.now()
    stream = llm_service.stream_chat(
        model_name=model_name,
        messages=messages,
        decrypted_api_key=decrypted_key,
        base_url=base_url,
        scenario="normal",
    )

    async def _consume() -> None:
        async for chunk in stream:
            choices = chunk.get("choices") or []
            if choices:
                delta = choices[0].get("delta") or {}
                piece = delta.get("content") or ""
                if piece:
                    state["text"] += piece
            if chunk.get("usage"):
                state["usage"] = chunk["usage"]
            # D-055：已經有完整的一行關鍵字（或內容太長）就停，不等模型講完（自架端點不送 max_tokens）
            if rewrite_output_complete(state["text"]):
                return

    is_aborted = False
    cancelled = False
    failed_info: Optional[Dict[str, Any]] = None
    consume_task = asyncio.create_task(_consume())
    try:
        while not consume_task.done():
            await asyncio.wait({consume_task}, timeout=_SEARCH_POLL_SECONDS)
            if consume_task.done():
                break
            if await request.is_disconnected():
                is_aborted = True
                break
        if not is_aborted:
            consume_task.result()
    except (asyncio.CancelledError, GeneratorExit):
        is_aborted = True
        cancelled = True
        raise
    except Exception as exc:
        failed_info = classify_chat_error(
            e=exc,
            model_name=model_name,
            api_key_alias=api_key_alias,
            decrypted_key=decrypted_key,
            base_url=base_url,
        )
    finally:

        async def _finalize() -> None:
            # D-055：停止上游與寫用量放在同一個收尾裡（外層被取消時在背景跑完，見 services/stream_finalizer.py）
            if not consume_task.done():
                consume_task.cancel()
            await asyncio.gather(consume_task, return_exceptions=True)
            try:
                await stream.aclose()
            except Exception:
                pass
            try:
                in_tok, out_tok, tok_is_est = resolve_usage_tokens(
                    llm_service=llm_service,
                    model_name=model_name,
                    normalized_messages=messages,
                    accumulated_text=state["text"],
                    final_usage=state["usage"],
                    base_url=base_url,
                )
                if is_aborted:
                    status_str, http_status_val = "aborted", 499
                elif failed_info:
                    status_str, http_status_val = "failed", failed_info.get("http_status") or 500
                else:
                    status_str, http_status_val = "success", 200
                await UsageService(db).record_usage(
                    api_key=key_obj,
                    model=model_name,
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    is_estimated=bool(is_aborted or failed_info or tok_is_est),
                    status=status_str,
                    http_status=http_status_val,
                    error_code=(failed_info or {}).get("code"),
                    error_message=(failed_info or {}).get("upstream_message"),
                    retry_after_seconds=(failed_info or {}).get("retry_after_seconds"),
                    latency_ms=int((datetime.datetime.now() - start_time).total_seconds() * 1000),
                )
            except Exception as err:
                logger.exception("整理搜尋關鍵字寫入用量紀錄失敗：%s", err)

        await run_cleanup(_finalize(), cancelled)

    if is_aborted:
        _chat_error(499, "CLIENT_ABORTED", "已取消（正在整理搜尋關鍵字）", model_name)
    if failed_info is not None:
        http_status_val = int(failed_info.get("http_status") or 502)
        raise HTTPException(
            status_code=http_status_val,
            detail={
                "error": {
                    **failed_info,
                    "code": "WEB_SEARCH_QUERY_FAILED",
                    "http_status": http_status_val,
                    "message": (
                        f"整理搜尋關鍵字時模型回傳錯誤（{failed_info.get('message')}），"
                        "這則訊息沒有送出，也還沒用掉搜尋額度。可以稍後再送，或在搜尋列取消「先讓模型整理搜尋關鍵字」"
                    ),
                    "details": {
                        **(failed_info.get("details") or {}),
                        "phase": "search_query",
                        "upstream_code": failed_info.get("code"),
                    },
                }
            },
        )

    query = parse_rewritten_query(state["text"])
    if query:
        return query, QUERY_SOURCE_MODEL
    return fallback_query, QUERY_SOURCE_ORIGINAL


def web_search_info(outcome: SearchOutcome, original_query: str, query_source: str) -> Dict[str, Any]:
    """訊息 metadata 與 meta 事件共用的搜尋資訊（不含搜尋內容，#22）。"""
    return {
        "provider": WEB_SEARCH_PROVIDER,
        "query": outcome.query,
        "original_query": original_query,
        "query_source": query_source,
    }


async def _save_web_search_metadata(
    db: AsyncSession, user_msg_id: int, asst_msg_id: int, outcome: SearchOutcome, info: Dict[str, Any]
) -> None:
    """問題記「有搜尋、關鍵字」；回答記這次的關鍵字與來源（只有編號、標題、網址，#22）。"""
    user_msg = await db.get(Message, user_msg_id)
    if user_msg is not None and not (user_msg.metadata_ or {}).get("web_search"):
        user_msg.metadata_ = {**(user_msg.metadata_ or {}), "web_search": info}
    asst_msg = await db.get(Message, asst_msg_id)
    if asst_msg is not None:
        asst_msg.metadata_ = {**(asst_msg.metadata_ or {}), "web_search": {**info, "sources": outcome.sources()}}
    await db.commit()


def sse_format(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def resolve_usage_tokens(
    llm_service: LLMService,
    model_name: str,
    normalized_messages: List[Dict[str, Any]],
    accumulated_text: str,
    final_usage: Optional[Dict[str, Any]],
    base_url: Optional[str] = None,
    extra_input_tokens: int = 0,
) -> tuple[int, int, bool]:
    """
    統一解析本次對話的輸入／輸出 Token 數與是否為估算值，避免多處重複或使用粗略字數 // 4。
    extra_input_tokens：D-046 圖片的本機預估 Token（normalized_messages 只含文字）。
    """
    est_in = max(llm_service.estimate_tokens(model_name, normalized_messages, base_url=base_url), 1) + int(extra_input_tokens)
    est_out = llm_service.estimate_text_tokens(model_name, accumulated_text, base_url=base_url) if accumulated_text else 0

    if final_usage:
        prompt_tok = final_usage.get("prompt_tokens")
        completion_tok = final_usage.get("completion_tokens")
        in_tok = int(prompt_tok) if prompt_tok is not None else est_in
        out_tok = int(completion_tok) if completion_tok is not None else est_out
        is_est = (prompt_tok is None) or (completion_tok is None)
        return in_tok, out_tok, is_est

    return est_in, est_out, True



PersistTurn = Callable[[Optional[APIKey]], Awaitable[Tuple[int, int]]]


async def resolve_key_and_base_url(
    db: AsyncSession, api_key_id: Optional[int], base_url: Optional[str]
) -> Tuple[Optional[APIKey], Optional[str]]:
    """驗證金鑰或自架 API 位置（P-06）；/chat 與 D-048 重跑／重新生成／編輯共用。"""
    key_obj = None
    if api_key_id is not None:
        repo = KeysRepository(db)
        key_obj = await repo.get_by_id(api_key_id, include_deleted=False)
        if not key_obj:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"error": {"code": "KEY_UNUSABLE", "message": "此金鑰不存在或已被刪除，無法發送訊息"}}
            )

    try:
        effective_base_url = resolve_effective_base_url(key_obj, base_url)
    except BaseUrlOverrideError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error": {"code": "KEY_UNUSABLE", "message": str(exc)}},
        )

    if key_obj is None and not effective_base_url:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error": {"code": "KEY_UNUSABLE", "message": "請先選擇可用 API Key，或設定自架 API 位置"}}
        )
    return key_obj, effective_base_url


async def load_context_rows(db: AsyncSession, conv_id: int, before_id: Optional[int] = None) -> List[Message]:
    """
    載入要送給模型的歷史訊息（依 id 排序）。D-048：去掉隱藏的訊息，且每組回答只留被選為後續上下文的那一份
    （MessageNormalizer 會合併連續的 assistant 訊息，沒先過濾的話多份回答會被合併送出）。
    before_id：只取 id 小於它的訊息（重跑／編輯時只送「到那個問題之前」的歷史）。
    """
    from app.services.answer_groups import filter_context_rows

    stmt = select(Message).where(Message.conversation_id == conv_id)
    if before_id is not None:
        stmt = stmt.where(Message.id < before_id)
    rows = (await db.execute(stmt.order_by(Message.id.asc()))).scalars().all()
    return filter_context_rows(rows)


async def validate_stored_image_blocks(
    db: AsyncSession,
    conv_id: int,
    stored_blocks: List[Dict[str, Any]],
    model_name: str,
    base_url: Optional[str],
) -> List[Attachment]:
    """D-048：重跑／重新生成／編輯時，把已存的圖片區塊照 D-046 規則重新檢查（新模型必須能看圖）。"""
    image_blocks = [
        ImageContentBlock(**{k: v for k, v in b.items() if k in ("type", "attachment_id", "mime_type", "filename", "caption")})
        for b in stored_blocks
        if isinstance(b, dict) and b.get("type") == "image" and isinstance(b.get("attachment_id"), int)
    ]
    if not image_blocks:
        return []
    return await _validate_image_blocks(db, conv_id, image_blocks, model_name, base_url)


@router.post("/{conv_id}/chat")
async def chat_stream(
    conv_id: int,
    req_body: ChatRequest,
    request: Request,
    db: AsyncSession = Depends(get_db)
):
    # 1. 驗證對話室
    conv = await db.get(Conversation, conv_id)
    if not conv:
        raise HTTPException(status_code=404, detail="對話室不存在")

    # 2. 驗證金鑰或自架 API 位置
    key_obj, effective_base_url = await resolve_key_and_base_url(db, req_body.api_key_id, req_body.base_url)

    user_text_parts = [b.text for b in req_body.content_blocks if isinstance(b, TextContentBlock)]
    user_text = "".join(user_text_parts)
    model_name = req_body.model

    # D-065：文字全是空白、又沒有附圖片或檔案時不送（原本會建一則空白訊息並呼叫模型、扣額度）
    # 開了搜尋時交給下面的搜尋檢查，回更明確的 WEB_SEARCH_EMPTY_QUERY（同樣不建訊息、不呼叫模型）
    if req_body.web_search is None and not user_text.strip() and not any(
        isinstance(b, (ImageContentBlock, FileContentBlock)) for b in req_body.content_blocks
    ):
        _chat_error(422, "EMPTY_MESSAGE", "訊息不能是空的", model_name)

    # 3.0 D-046：本次訊息的圖片（張數、歸屬、模型能否看圖）先檢查，不通過不建訊息、不呼叫模型
    image_blocks = [b for b in req_body.content_blocks if isinstance(b, ImageContentBlock)]
    image_attachments: List[Attachment] = []
    if image_blocks:
        image_attachments = await _validate_image_blocks(db, conv_id, image_blocks, model_name, effective_base_url)
        att_by_id = {a.id: a for a in image_attachments}
        for blk in image_blocks:
            att = att_by_id[blk.attachment_id]
            blk.filename = att.original_filename
            blk.mime_type = att.mime_type
    stored_user_blocks = [b.model_dump(exclude_none=True) if isinstance(b, ImageContentBlock) else b.model_dump() for b in req_body.content_blocks]

    # 3.1 D-050：要搜尋時先檢查文字與 Tavily 金鑰（還不連外）
    web_plan: Optional[WebSearchPlan] = None
    if req_body.web_search is not None:
        web_plan = await resolve_web_search_plan(db, req_body.web_search, user_text, model_name)

    # 3. 載入對話歷史（D-048：隱藏的訊息與沒被選為上下文的回答不送）
    history_rows = await load_context_rows(db, conv_id)

    async def persist(key: Optional[APIKey]) -> Tuple[int, int]:
        # 6. 建立 user 訊息與 assistant 佔位訊息（P-04：初始 status="streaming"）
        user_msg = Message(
            conversation_id=conv_id,
            role="user",
            status="completed",
            content_blocks=stored_user_blocks,
            api_key_id=key.id if key else None,
            model=model_name,
            created_at=datetime.datetime.now(datetime.timezone.utc)
        )
        db.add(user_msg)

        asst_msg = Message(
            conversation_id=conv_id,
            role="assistant",
            status="streaming",
            content_blocks=[{"type": "text", "text": ""}],
            api_key_id=key.id if key else None,
            model=model_name,
            created_at=datetime.datetime.now(datetime.timezone.utc)
        )
        db.add(asst_msg)

        # 若對話為預設標題，以第一則前 30 字命名 (Q7 選項 A)
        # D-065：先去掉前後空白再截斷（只有空白時不會變成空白標題）
        if conv.title == "新對話":
            new_title = user_text.strip()[:30].strip()
            if not new_title:
                first_file = next((b for b in req_body.content_blocks if isinstance(b, FileContentBlock)), None)
                if first_file and first_file.filename:
                    new_title = first_file.filename.strip()[:30].strip()
                elif image_blocks and image_blocks[0].filename:
                    new_title = image_blocks[0].filename.strip()[:30].strip()
            if new_title:
                conv.title = new_title
        # D-065：有新訊息就更新對話時間（左側清單依這個排序、顯示「幾分鐘前」；原本只有第一則改名時才會更新）
        conv.updated_at = datetime.datetime.now(datetime.timezone.utc)

        await db.commit()
        await db.refresh(user_msg)
        await db.refresh(asst_msg)

        # D-046：圖片附件記錄屬於哪一則訊息（刪除對話時與其他附件一起刪除）
        # D-065：去重拿到的舊圖片（已屬於之前的訊息或生成結果）保留原本的歸屬，不改寫
        if image_attachments:
            changed = False
            for att in image_attachments:
                if att.message_id is None:
                    att.message_id = user_msg.id
                    changed = True
            if changed:
                await db.commit()
        return user_msg.id, asst_msg.id

    return await start_chat_turn(
        request=request,
        db=db,
        conv=conv,
        key_obj=key_obj,
        effective_base_url=effective_base_url,
        model_name=model_name,
        mode_id=req_body.mode_id,
        scenario=req_body.scenario,
        confirm_tiered_pricing=req_body.confirm_tiered_pricing,
        history_rows=history_rows,
        current_user_blocks=stored_user_blocks,
        image_attachments=image_attachments,
        persist=persist,
        web_search=web_plan,
        thinking=req_body.thinking,
    )


CONVERSATION_BUSY_MESSAGE = "這個對話還在產生回覆，請等它完成或按「停止生成」後再試"


def ensure_conversation_idle(conv_id: int, model_name: str) -> None:
    """D-055：這個對話有進行中的回答（記憶體登記，見 services/active_turns.py）時回 409。"""
    if active_turns.is_conversation_busy(conv_id):
        _chat_error(409, "CONVERSATION_BUSY", CONVERSATION_BUSY_MESSAGE, model_name)


async def start_chat_turn(*, conv: Conversation, model_name: str, **kwargs: Any) -> StreamingResponse:
    """
    D-055：開始一輪回答前先在記憶體登記這個對話（/chat 原本沒有忙碌檢查）。
    檢查不通過、整理關鍵字或搜尋失敗等還沒開始串流就結束的情況，釋放登記；
    串流開始後由 event_generator 接手（mark_streaming），收尾寫完才移除（mark_finished）。
    """
    conv_id_val = conv.id
    if not active_turns.claim(conv_id_val):
        _chat_error(409, "CONVERSATION_BUSY", CONVERSATION_BUSY_MESSAGE, model_name)
    try:
        return await _start_chat_turn_inner(conv=conv, model_name=model_name, **kwargs)
    except BaseException:
        active_turns.release(conv_id_val)
        raise


async def _start_chat_turn_inner(
    *,
    request: Request,
    db: AsyncSession,
    conv: Conversation,
    key_obj: Optional[APIKey],
    effective_base_url: Optional[str],
    model_name: str,
    mode_id: Optional[int],
    scenario: Optional[str],
    confirm_tiered_pricing: bool,
    history_rows: List[Message],
    current_user_blocks: List[Dict[str, Any]],
    image_attachments: List[Attachment],
    persist: PersistTurn,
    web_search: Optional[WebSearchPlan] = None,
    thinking: bool = False,
) -> StreamingResponse:
    """
    一輪回答的共用流程（/chat 與 D-048 重跑／重新生成／編輯共用）：
    滑動視窗 → MessageNormalizer → 額度預檢 → 階梯價同意 → 圖片 → 解密 → 整理搜尋關鍵字（D-053）→ 網頁搜尋（D-050）→ persist() 寫入訊息 → SSE 串流與收尾。
    persist 只在所有檢查都通過後才呼叫；檢查不通過時資料庫不會有任何變動、也不會呼叫模型
    （整理關鍵字或搜尋失敗、中止時，只多整理關鍵字與搜尋的 usage_logs）。
    """
    from app.services.context_window import ContextWindowService
    from app.normalizer.message_normalizer import MessageNormalizer

    image_tokens_estimate = len(image_attachments) * int(settings.IMAGE_INPUT_TOKENS_ESTIMATE)

    effective_mode_id = mode_id if mode_id is not None else conv.mode_id
    mode_system_prompt: Optional[str] = None
    if effective_mode_id is not None:
        mode_obj = await db.get(ChatMode, effective_mode_id)
        if mode_obj and mode_obj.system_prompt and mode_obj.system_prompt.strip():
            mode_system_prompt = mode_obj.system_prompt.strip()

    raw_history = [
        {
            "role": m.role,
            "status": m.status,
            "content": m.content_blocks,
        }
        for m in history_rows
    ]
    raw_history.append({
        "role": "user",
        "status": "completed",
        "content": current_user_blocks,
    })

    window_service = ContextWindowService()
    windowed = window_service.apply_sliding_window(
        raw_history,
        model_name=model_name,
        system_prompt=mode_system_prompt,
        base_url=effective_base_url,
    )
    normalized_messages = MessageNormalizer.normalize(windowed)

    # 4. 送上游前檢查付費 Key 軟／硬上限（含本次預估輸入用量 P-09）與未知單價防呆 (P1-25)
    llm_est_svc = LLMService()
    projected_tokens_high = sum(
        llm_est_svc.estimate_text_tokens(model_name, str(m.get("content") or ""), base_url=effective_base_url) + 4
        for m in normalized_messages
    ) + image_tokens_estimate
    if web_search is not None:
        # D-050：搜尋結果會接在問題前面，預檢先用偏高的估計值
        projected_tokens_high += projected_search_tokens()
    # D-053：整理搜尋關鍵字是另一次較小的模型呼叫：只加進額度預檢，不算進這次回答的階梯價判斷
    rewrite_messages: Optional[List[Dict[str, Any]]] = None
    rewrite_tokens_high = 0
    if web_search is not None and web_search.rewrite_query:
        prev_user_text, prev_asst_text = last_round_texts(history_rows)
        rewrite_messages = build_query_rewrite_messages(
            web_search.query,
            prev_user_text,
            prev_asst_text,
            today=datetime.date.today().isoformat(),
        )
        rewrite_tokens_high = max(
            llm_est_svc.estimate_tokens(model_name, rewrite_messages, base_url=effective_base_url), 1
        ) + int(settings.WEB_SEARCH_QUERY_MAX_CHARS)
    projected_usd_high: Optional[float] = None
    tier_impact: Optional[Dict[str, Any]] = None
    if key_obj is not None and (key_obj.billing_mode or "free").lower() == "paid":
        pricing = await resolve_model_pricing(db, model_name)
        if pricing is not None:
            # D-034：本次輸入超過階梯門檻時，預估改用階梯單價（輸出 Token 尚未知，僅估輸入）
            if key_obj.hard_limit_usd is not None or key_obj.soft_limit_usd is not None:
                projected_usd_high = compute_request_cost(pricing, projected_tokens_high, 0)
                if rewrite_tokens_high:
                    projected_usd_high += compute_request_cost(pricing, rewrite_tokens_high, 0)
            tier_impact = describe_tier_impact(pricing, [(projected_tokens_high, 0)])

    quota_res = await check_projected_quota(
        db,
        key_obj,
        model_name,
        projected_tokens_high=projected_tokens_high + rewrite_tokens_high,
        projected_usd_high=projected_usd_high,
    )
    if quota_res["blocked"]:
        err_provider = llm_est_svc.get_model_info(model_name, base_url=effective_base_url).get("provider", "unknown")
        raise HTTPException(
            status_code=quota_res.get("http_status", 403),
            detail={
                "error": {
                    "code": quota_res["code"],
                    "http_status": quota_res.get("http_status", 403),
                    "provider": err_provider,
                    "model": model_name,
                    "api_key_alias": key_obj.alias if key_obj else "自架 API",
                    "message": quota_res["message"],
                    "upstream_message": None,
                    "retry_after_seconds": None,
                    "suspected_windows": [],
                    "local_estimate": None,
                    "details": quota_res.get("details", {}),
                }
            },
        )

    # 4.1 D-034：長上下文階梯價必須經使用者同意才送出（未同意前不建訊息、不呼叫上游）
    if tier_impact is not None and not confirm_tiered_pricing:
        err_provider = llm_est_svc.get_model_info(model_name, base_url=effective_base_url).get("provider", "unknown")
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "error": {
                    "code": "TIERED_PRICE_CONFIRM_REQUIRED",
                    "http_status": 409,
                    "provider": err_provider,
                    "model": model_name,
                    "api_key_alias": key_obj.alias if key_obj else "自架 API",
                    "message": (
                        f"本次輸入約 {projected_tokens_high:,} Tokens，超過 {tier_impact['threshold_tokens']:,} Tokens 門檻，"
                        f"將改用長上下文階梯價：輸入 ${tier_impact['base_input_price_per_m']:.4f} → "
                        f"${tier_impact['tier_input_price_per_m']:.4f}／1M、輸出 ${tier_impact['base_output_price_per_m']:.4f} → "
                        f"${tier_impact['tier_output_price_per_m']:.4f}／1M。"
                        f"輸入費用約 ${tier_impact['tiered_usd']:.4f}（基本價 ${tier_impact['base_usd']:.4f}，"
                        f"多 ${tier_impact['extra_usd']:.4f}），輸出費用另計。請按「同意並送出」後才會執行。"
                    ),
                    "upstream_message": None,
                    "retry_after_seconds": None,
                    "suspected_windows": [],
                    "local_estimate": None,
                    "details": {**tier_impact, "input_tokens": projected_tokens_high},
                }
            },
        )

    # 4.2 D-046：本次圖片轉成送出用的區塊（只在記憶體）；讀檔失敗時不建訊息、不呼叫模型
    image_parts: List[Dict[str, Any]] = []
    if image_attachments:
        from app.services.images import ImageError

        try:
            image_parts = await _build_image_parts([a.storage_relpath for a in image_attachments])
        except ImageError as exc:
            _chat_error(422, exc.code, f"無法讀取附加的圖片：{exc.message}", model_name)
        except Exception:
            _chat_error(422, "IMAGE_UNREADABLE", "無法讀取附加的圖片，請重新附加", model_name)

    # 5. 解密金鑰（若為無金鑰之本機自架服務，帶入預設佔位字串）
    if key_obj is not None:
        crypto = get_crypto_service()
        try:
            decrypted_key = crypto.decrypt(key_obj.encrypted_key or "")
        except Exception:
            raise HTTPException(status_code=500, detail="金鑰解密失敗，請檢查 Master Key 設定")
    else:
        decrypted_key = "local-no-key"

    # 5.1 D-050：所有檢查通過後才搜尋（用掉一次 Tavily 額度）；結果只在記憶體接到這次的問題前面（#22、#25）
    search_outcome: Optional[SearchOutcome] = None
    search_info: Optional[Dict[str, Any]] = None
    usage_messages = normalized_messages
    if web_search is not None:
        # 5.1.1 D-053：先讓同一個模型整理搜尋關鍵字（失敗時整輪停止，還沒搜尋、沒建訊息）
        original_query = web_search.query
        query_source = QUERY_SOURCE_OFF
        search_plan = web_search
        if rewrite_messages is not None:
            new_query, query_source = await rewrite_search_query(
                request,
                db,
                messages=rewrite_messages,
                fallback_query=original_query,
                model_name=model_name,
                key_obj=key_obj,
                decrypted_key=decrypted_key,
                base_url=effective_base_url,
            )
            search_plan = dataclass_replace(web_search, query=new_query)
        search_outcome = await run_web_search(request, db, search_plan, model_name)
        search_info = web_search_info(search_outcome, original_query, query_source)
        usage_messages = inject_search_results(normalized_messages, search_outcome)
    send_messages = _attach_images_to_last_user(usage_messages, image_parts) if image_parts else usage_messages
    # 5.2 D-059（延伸 D-052）：先用已知的能力資訊判斷模型能不能思考（雲端查註冊表／LiteLLM，自架查伺服器的模型資訊端點，
    # 不發聊天訊息），能的才依供應商送參數：雲端 reasoning_effort、自架 chat_template_kwargs 或 Ollama reasoning_effort。
    # 模型固定會思考（無法關閉）時一律送開啟參數。不改訊息內容、不存資料庫；回傳的思考內容一樣走 reasoning 事件。
    thinking_support = await resolve_thinking_support(
        model_name,
        effective_base_url,
        api_key=decrypted_key if key_obj is not None else None,
    )
    stream_extra: Dict[str, Any] = thinking_request_kwargs(thinking_support, thinking)

    # 6. 所有檢查通過後才寫入訊息（/chat 建立新訊息；D-048 各動作各自處理）
    user_msg_id, asst_msg_id = await persist(key_obj)
    if search_outcome is not None and search_info is not None:
        await _save_web_search_metadata(db, user_msg_id, asst_msg_id, search_outcome, search_info)
    api_key_id_val = key_obj.id if key_obj else None
    api_key_alias = key_obj.alias if key_obj else "自架 API"
    api_key_billing = key_obj.billing_mode if key_obj else "free"
    conv_id_val = conv.id

    async def event_generator():
        # D-055：串流真的開始了，登記這則回覆（收尾寫完才移除，之前同一對話的其他動作回 409）
        active_turns.mark_streaming(conv_id_val, asst_msg_id)
        accumulated_text = ""
        # D-052：思考過程（獨立欄位或正文裡的思考標籤），只存 metadata.reasoning、不送回模型
        reasoning_text = ""
        reasoning_started_at: Optional[datetime.datetime] = None
        reasoning_ended_at: Optional[datetime.datetime] = None
        tag_splitter = ReasoningTagSplitter()
        # D-055：從正文思考標籤拆出來的部分另外記，標籤沒結束又沒有正文時改當成答案
        field_reasoning_text = ""
        tag_reasoning_text = ""
        is_aborted = False
        is_failed = False
        final_usage = None
        failed_error_info: Optional[Dict[str, Any]] = None
        start_time = datetime.datetime.now()

        llm_service = LLMService()
        stream = None
        disconnect_event = asyncio.Event()

        async def _watch_disconnect() -> None:
            while not disconnect_event.is_set():
                try:
                    if await request.is_disconnected():
                        disconnect_event.set()
                        return
                except Exception:
                    return
                try:
                    await asyncio.wait_for(disconnect_event.wait(), timeout=0.05)
                except asyncio.TimeoutError:
                    pass

        watch_task = asyncio.create_task(_watch_disconnect())
        next_task: Optional[asyncio.Task] = None
        disc_task: Optional[asyncio.Task] = None
        finished = False

        async def _finalize_chat(status_str: str) -> None:
            try:
                async with AsyncSessionLocal() as post_session:
                    msg_to_update = await post_session.get(Message, asst_msg_id)

                    in_tok, out_tok, tok_is_est = resolve_usage_tokens(
                        llm_service=llm_service,
                        model_name=model_name,
                        normalized_messages=usage_messages,
                        accumulated_text=accumulated_text + reasoning_text,
                        final_usage=final_usage,
                        base_url=effective_base_url,
                        extra_input_tokens=image_tokens_estimate,
                    )
                    effective_is_estimated = bool(status_str != "completed" or tok_is_est)

                    if msg_to_update:
                        msg_to_update.status = status_str
                        msg_to_update.content_blocks = [{"type": "text", "text": accumulated_text}]
                        # D-052：思考過程存在 metadata（不進 content_blocks，之後不會送回模型）
                        reasoning_info = build_reasoning_metadata(
                            reasoning_text,
                            int(((reasoning_ended_at or datetime.datetime.now()) - reasoning_started_at).total_seconds() * 1000)
                            if reasoning_started_at is not None
                            else None,
                        )
                        if reasoning_info is not None:
                            msg_to_update.metadata_ = {**(msg_to_update.metadata_ or {}), "reasoning": reasoning_info}
                        msg_to_update.usage = {
                            "input_tokens": in_tok,
                            "output_tokens": out_tok,
                            "is_estimated": effective_is_estimated,
                            # D-051：生成耗時（毫秒），中止或失敗時是到停止為止的時間
                            "duration_ms": int((datetime.datetime.now() - start_time).total_seconds() * 1000),
                        }
                        await post_session.commit()

                    # 寫入 usage_logs (依 06-spec-amendments.md §C)
                    usage_service = UsageService(post_session)
                    key_in_db = await post_session.get(APIKey, api_key_id_val) if api_key_id_val is not None else None
                    latency = int((datetime.datetime.now() - start_time).total_seconds() * 1000)

                    usage_status = "success" if status_str == "completed" else status_str

                    http_status_val = 200
                    error_code_val = None
                    error_msg_val = None
                    retry_after_val = None

                    if status_str == "failed" and failed_error_info:
                        http_status_val = failed_error_info.get("http_status") or 500
                        error_code_val = failed_error_info.get("code")
                        error_msg_val = failed_error_info.get("upstream_message")
                        retry_after_val = failed_error_info.get("retry_after_seconds")
                    elif status_str == "aborted":
                        http_status_val = 499

                    await usage_service.record_usage(
                        api_key=key_in_db,
                        model=model_name,
                        input_tokens=in_tok,
                        output_tokens=out_tok,
                        is_estimated=effective_is_estimated,
                        status=usage_status,
                        http_status=http_status_val,
                        error_code=error_code_val,
                        error_message=error_msg_val,
                        retry_after_seconds=retry_after_val,
                        latency_ms=latency
                    )
            except Exception as finally_err:
                logger.exception("Error during chat stream cleanup in finally block: %s", finally_err)

        async def _stop_and_finalize(status_str: str) -> None:
            # 依硬性規範 #5：立即停止斷線監看與上游讀取、明確 aclose() 上游串流 (P-01)，再寫入最終狀態與用量
            try:
                disconnect_event.set()
                pending_tasks = [t for t in (next_task, disc_task, watch_task) if t is not None]
                for t in pending_tasks:
                    if not t.done():
                        t.cancel()
                await asyncio.gather(*pending_tasks, return_exceptions=True)
                if stream is not None:
                    try:
                        await stream.aclose()
                    except Exception:
                        pass
                await _finalize_chat(status_str)
            finally:
                # D-055：最終狀態寫完才解除忙碌（前端停止後重新載入，看到的就是 aborted）
                active_turns.mark_finished(asst_msg_id)

        async def _finish_once() -> None:
            """
            D-054：收尾只做一次，且在獨立 task 執行（見 services/stream_finalizer.py）。
            正常完成與上游失敗時，在送出 done 之前就先寫好最終狀態：前端收到 done 立刻重新載入訊息，
            不會再讀到還沒收尾的 status="streaming"。
            """
            nonlocal finished
            if finished:
                return
            finished = True
            status_str = "aborted" if is_aborted else ("failed" if is_failed else "completed")
            await run_finalizer(_stop_and_finalize(status_str))

        try:
            # 首先發送 meta 事件（D-050：有搜尋時附上關鍵字與來源，只有編號、標題、網址）
            # D-055：meta／warning 也放在 try 裡，在這裡就斷線時收尾一樣會寫入 aborted
            meta_payload: Dict[str, Any] = {
                "user_message_id": user_msg_id,
                "assistant_message_id": asst_msg_id,
            }
            if search_outcome is not None and search_info is not None:
                meta_payload["web_search"] = {**search_info, "sources": search_outcome.sources()}
            yield sse_format("meta", meta_payload)

            # 若觸及付費軟上限，於 meta 之後發出 SSE warning 事件 (契約 §6.5, P1-25)
            for warning_evt in quota_res.get("warnings", []):
                yield sse_format("warning", warning_evt)

            stream = llm_service.stream_chat(
                model_name=model_name,
                messages=send_messages,
                decrypted_api_key=decrypted_key,
                base_url=effective_base_url,
                scenario=scenario or "normal",
                **stream_extra,
            )
            stream_iter = stream.__aiter__()

            while True:
                if disconnect_event.is_set() or await request.is_disconnected():
                    is_aborted = True
                    break

                next_task = asyncio.create_task(stream_iter.__anext__())
                disc_task = asyncio.create_task(disconnect_event.wait())
                done, pending = await asyncio.wait(
                    {next_task, disc_task},
                    return_when=asyncio.FIRST_COMPLETED,
                )

                for p in pending:
                    p.cancel()
                if pending:
                    await asyncio.gather(*pending, return_exceptions=True)

                if disc_task in done and next_task not in done:
                    # 上游尚未吐出下一個 chunk 時客戶端已斷線 (P-03)
                    is_aborted = True
                    break

                try:
                    chunk = next_task.result()
                except StopAsyncIteration:
                    break

                choices = chunk.get("choices") or []
                if choices:
                    delta = choices[0].get("delta") or {}
                    # D-052：思考內容先送 reasoning 事件；正文開始後前端自動收起思考區
                    field_reasoning = extract_reasoning_delta(delta)
                    tag_reasoning, delta_text = tag_splitter.feed(delta.get("content") or "")
                    field_reasoning_text += field_reasoning
                    tag_reasoning_text += tag_reasoning
                    piece = field_reasoning + tag_reasoning
                    if piece:
                        if reasoning_started_at is None:
                            reasoning_started_at = datetime.datetime.now()
                        reasoning_text += piece
                        yield sse_format("reasoning", {"text": piece})
                    if delta_text:
                        if reasoning_started_at is not None and reasoning_ended_at is None:
                            reasoning_ended_at = datetime.datetime.now()
                        accumulated_text += delta_text
                        yield sse_format("delta", {"text": delta_text})

                if chunk.get("usage"):
                    final_usage = chunk["usage"]

            # D-052：串流結束時把拆分器裡剩下的文字送出
            if not is_aborted:
                tail_reasoning, tail_text = tag_splitter.flush()
                if tail_reasoning:
                    if reasoning_started_at is None:
                        reasoning_started_at = datetime.datetime.now()
                    reasoning_text += tail_reasoning
                    tag_reasoning_text += tail_reasoning
                    yield sse_format("reasoning", {"text": tail_reasoning})
                if tail_text:
                    accumulated_text += tail_text
                    yield sse_format("delta", {"text": tail_text})
                # D-055：模型寫了思考開始標籤卻沒有結束標籤、也沒有正文時，那段其實就是答案，
                # 改當正文存（不然回答會是空白，內容只藏在思考區）
                if tag_splitter.ended_in_think and not accumulated_text.strip() and tag_reasoning_text.strip():
                    recovered = tag_reasoning_text.strip()
                    accumulated_text = recovered
                    reasoning_text = field_reasoning_text
                    if not reasoning_text.strip():
                        reasoning_started_at = None
                        reasoning_ended_at = None
                    yield sse_format("delta", {"text": recovered})

            if not is_aborted:
                # 正常完成
                input_toks, output_toks, is_est = resolve_usage_tokens(
                    llm_service=llm_service,
                    model_name=model_name,
                    normalized_messages=usage_messages,
                    accumulated_text=accumulated_text + reasoning_text,
                    final_usage=final_usage,
                    base_url=effective_base_url,
                    extra_input_tokens=image_tokens_estimate,
                )

                # D-051：本次生成耗時（從呼叫模型到回答結束，毫秒）
                duration_ms = int((datetime.datetime.now() - start_time).total_seconds() * 1000)
                # D-054：先寫好 completed 再送 done
                await _finish_once()
                yield sse_format("usage", {
                    "input_tokens": input_toks,
                    "output_tokens": output_toks,
                    "is_estimated": is_est,
                    "duration_ms": duration_ms,
                })
                yield sse_format("done", {"status": "completed"})

        except (asyncio.CancelledError, GeneratorExit):
            # P-02：必須捕捉 CancelledError / GeneratorExit，否則半截串流會被誤記成 completed
            is_aborted = True
            raise
        except Exception as e:
            is_failed = True
            real_estimate: Optional[Dict[str, int]] = None
            real_suspected: Optional[List[str]] = None
            if api_key_id_val is not None:
                try:
                    from app.services.rate_limiter import RateLimiterService
                    from app.services.limit_reference import LimitReferenceService
                    async with AsyncSessionLocal() as err_session:
                        err_provider = llm_service.get_model_info(model_name, base_url=effective_base_url).get("provider", "unknown")
                        ref_svc = LimitReferenceService()
                        default_tier = "free" if api_key_billing == "free" else "tier1"
                        ref_info = ref_svc.get_model_limit(err_provider, model_name, tier=default_tier)
                        limits_res = await RateLimiterService(err_session).calculate_limits(
                            api_key_id=api_key_id_val,
                            model=model_name,
                            ref_model_info=ref_info,
                        )
                        real_estimate = {
                            "rpm": limits_res["rpm"]["used"],
                            "tpm": limits_res["tpm"]["used"],
                            "rpd": limits_res["rpd"]["used"],
                        }
                        # 僅當本機計數已達使用者設定或 verified 參考值上限時才填入 suspected_windows (P1-27)
                        real_suspected = [
                            dim
                            for dim in ("rpm", "tpm", "rpd")
                            if limits_res[dim]["source"] in ("user", "reference_verified")
                            and limits_res[dim]["limit"] is not None
                            and limits_res[dim]["used"] >= limits_res[dim]["limit"]
                        ]
                except Exception:
                    real_estimate = None
                    real_suspected = None

            error_info = classify_chat_error(
                e=e,
                model_name=model_name,
                api_key_alias=api_key_alias,
                decrypted_key=decrypted_key,
                base_url=effective_base_url,
                local_estimate=real_estimate,
                suspected_windows=real_suspected,
            )
            failed_error_info = error_info
            # D-054：先寫好 failed 再送 error／done
            await _finish_once()
            yield sse_format("error", {"error": error_info})
            yield sse_format("done", {"status": "failed"})

        finally:
            # D-054：被取消（停止生成、重新整理頁面）時，收尾在獨立 task 跑完，不會被持續的取消打斷
            if not finished:
                await run_finalizer_in_finally(_finish_once())

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no"
        }
    )
