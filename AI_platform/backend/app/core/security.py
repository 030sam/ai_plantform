"""
D-067：API 回應與請求的安全防護（全部是純 ASGI 中介層，不會影響 SSE 串流與中止）

1. OriginGuardMiddleware：擋「其他網站」在使用者瀏覽器裡偷送的寫入請求（跨站請求偽造，CSRF）。
   後端只綁 127.0.0.1，但使用者開著的任何網頁都能用 fetch(..., {mode: "no-cors"}) 對
   http://127.0.0.1:8000 或 http://127.0.0.1:5173/api 送 POST：瀏覽器雖然不讓對方讀回應，請求本身仍會執行。
   不帶 Content-Type 的請求本文會被 FastAPI 當成 JSON 解析，所以對方可以用使用者的付費金鑰送 /chat、
   上傳檔案、改設定。瀏覽器送寫入請求一定會帶 Origin 標頭，這裡只接受本機介面的來源；
   沒有 Origin 的請求（命令列工具、測試）照常通過，但標示為跨站（Sec-Fetch-Site: cross-site）的一律拒絕。
2. SecurityHeadersMiddleware：每個回應加上基本安全標頭（不讓瀏覽器猜檔案類型、不能被別的網站嵌入、
   不帶 Referer），/api/ 回應預設不快取（金鑰清單、對話內容不留在瀏覽器快取）。
   D-068：讀取（GET）也會有副作用。例如 GET /api/thinking-models/check 會讓後端去連使用者指定的網址、
   還可能帶上自架金鑰；其他網站用 <img src> 或 fetch(no-cors) 就能觸發（瀏覽器不讓它讀回應，但請求已經執行）。
   所以 /api/ 底下（健康檢查除外）只要瀏覽器標示 Sec-Fetch-Site: cross-site、或帶了不是本機介面的 Origin，
   不論讀寫一律擋。網址列直接輸入、本機介面自己送的請求（same-origin／none）不受影響。
   D-069：「本機其他網頁」也不信任。原本 Origin 只要是 127.0.0.1／localhost（任何埠）就放行，
   但使用者電腦上還有其他本機網頁程式（例如 SillyTavern、Elma 等會載入外來角色卡的介面）；
   它們只要有一個 XSS，就能用你的付費金鑰送 /chat、讀出全部對話。現在只接受 CORS_ORIGINS
   （預設 5173 前端）與後端自己的埠（/docs），並把 Sec-Fetch-Site: same-site（同主機其他埠）也當成跨站。
3. validation_exception_handler：FastAPI 預設的 422 會把送來的原始值放在 "input" 欄位回傳，
   例如新增金鑰時漏填別名，回應就會帶出整包請求（含明文 API Key，違反 #6）。改成只回欄位位置與原因。
"""

from typing import Any, Dict, Iterable, List, Optional
from urllib.parse import urlparse

from fastapi import Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import settings

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS", "TRACE"})

CROSS_SITE_BLOCKED_MESSAGE = "已拒絕來自其他網站的操作請求（只接受本機介面送出的操作）"

# 每個回應都加的標頭（回應自己已設定的不覆寫）
SECURITY_HEADERS: Dict[str, str] = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    # 前端經 Vite proxy 走同一個來源；其他網站不能用 <img>／<script> 嵌入這裡的回應（例如偷看附圖尺寸）
    "Cross-Origin-Resource-Policy": "same-origin",
}

# 422 回應只保留這些欄位；input（使用者送來的原始值）與 url 一律拿掉
_VALIDATION_ERROR_KEYS = ("type", "loc", "msg", "ctx")


def _normalize_origin(value: str) -> str:
    return value.strip().rstrip("/").lower()


def is_allowed_origin(
    origin: Optional[str],
    allowed_origins: Iterable[str],
    trusted_hosts: Iterable[str],
    backend_port: Optional[int] = None,
) -> bool:
    """
    Origin 是否為本機介面。
    - 沒有 Origin：視為非瀏覽器請求（另由 Sec-Fetch-Site 判斷）→ True
    - "null"（沙箱 iframe、file://）→ False
    - 在 CORS_ORIGINS 清單內 → True
    - http(s)、主機名稱在 TRUSTED_HOSTS，而且埠號就是後端自己的埠（預設 settings.PORT＝8000，給 /docs 用）→ True
      D-069：原本任何埠都放行，本機其他網頁程式（例如 localhost:3000）也能操作，改為只認後端自己的埠。
    """
    if origin is None:
        return True
    raw = origin.strip()
    if not raw or raw.lower() == "null":
        return False
    norm = _normalize_origin(raw)
    if norm in {_normalize_origin(o) for o in allowed_origins if o and o != "*"}:
        return True
    try:
        parsed = urlparse(raw)
    except ValueError:
        return False
    if parsed.scheme not in ("http", "https"):
        return False
    host = (parsed.hostname or "").lower()
    if not host:
        return False
    trusted = {h.strip().lower() for h in trusted_hosts if h and h.strip() and h.strip() != "*"}
    if host not in trusted:
        return False
    try:
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
    except ValueError:
        return False
    expected_port = int(backend_port if backend_port is not None else settings.PORT)
    return port == expected_port


# D-069：瀏覽器標示這兩種時都不是本機介面自己送的（same-site＝同主機名稱的其他埠，例如 localhost:3000）
BLOCKED_FETCH_SITES = frozenset({"cross-site", "same-site"})


def _fetch_site_blocked(headers: Headers) -> bool:
    return (headers.get("sec-fetch-site") or "").strip().lower() in BLOCKED_FETCH_SITES


def is_cross_site_write(method: str, headers: Headers) -> bool:
    """這個請求是不是要擋掉的跨站寫入。"""
    if method.upper() in SAFE_METHODS:
        return False
    origin = headers.get("origin")
    if origin is not None:
        return not is_allowed_origin(origin, settings.cors_origins_list, settings.trusted_hosts_list)
    # 沒有 Origin：只有瀏覽器明確標示為跨站／同站其他埠時才擋（命令列工具、測試不會帶這個標頭）
    return _fetch_site_blocked(headers)


# D-068：跨站讀取也要擋的範圍（/api/ 底下）；健康檢查沒有副作用、不含資料，維持任何來源都能讀
API_PREFIX = "/api/"
CROSS_SITE_READ_EXEMPT_PATHS = frozenset({"/api/health"})


def is_cross_site_request(method: str, path: str, headers: Headers) -> bool:
    """
    D-068：這個請求要不要以跨站請求擋掉。
    - 寫入（POST／PUT／PATCH／DELETE）：沿用 D-067 的 is_cross_site_write
    - 讀取（GET／HEAD 等）：只看 /api/ 底下（健康檢查除外）；瀏覽器標示 Sec-Fetch-Site: cross-site（D-069 加 same-site），
      或帶了 Origin 但不是本機介面時擋掉。沒有這兩個標頭的請求（命令列、啟動器、測試）照常。
    """
    if is_cross_site_write(method, headers):
        return True
    clean_path = str(path or "")
    if not clean_path.startswith(API_PREFIX) or clean_path.rstrip("/") in CROSS_SITE_READ_EXEMPT_PATHS:
        return False
    if _fetch_site_blocked(headers):
        return True
    origin = headers.get("origin")
    if origin is not None:
        return not is_allowed_origin(origin, settings.cors_origins_list, settings.trusted_hosts_list)
    return False


def cross_site_blocked_body() -> Dict[str, Any]:
    return {
        "detail": {
            "error": {
                "code": "CROSS_SITE_BLOCKED",
                "http_status": 403,
                "message": CROSS_SITE_BLOCKED_MESSAGE,
                "details": {},
            }
        }
    }


class OriginGuardMiddleware:
    """
    擋掉跨站的寫入請求（POST／PUT／PATCH／DELETE，D-067），以及 /api/ 底下的跨站讀取（D-068）。
    設定在每個請求時讀取，測試可直接改 settings。
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        method = str(scope.get("method") or "GET")
        path = str(scope.get("path") or "")
        if is_cross_site_request(method, path, Headers(scope=scope)):
            response = JSONResponse(status_code=403, content=cross_site_blocked_body())
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)


class SecurityHeadersMiddleware:
    """所有 HTTP 回應加上安全標頭；/api/ 回應沒有指定 Cache-Control 時設為 no-store。"""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        is_api = str(scope.get("path") or "").startswith("/api/")

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in SECURITY_HEADERS.items():
                    headers.setdefault(name, value)
                if is_api:
                    headers.setdefault("Cache-Control", "no-store")
            await send(message)

        await self.app(scope, receive, send_with_headers)


def sanitize_validation_errors(errors: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """只留下 type／loc／msg／ctx，不回傳使用者送來的原始值（可能是明文金鑰）。"""
    cleaned: List[Dict[str, Any]] = []
    for err in errors:
        if not isinstance(err, dict):
            continue
        cleaned.append({k: err[k] for k in _VALIDATION_ERROR_KEYS if k in err})
    return cleaned


async def validation_exception_handler(_request: Request, exc: RequestValidationError) -> JSONResponse:
    return JSONResponse(
        status_code=422,
        content={"detail": jsonable_encoder(sanitize_validation_errors(exc.errors()))},
    )


__all__ = [
    "CROSS_SITE_BLOCKED_MESSAGE",
    "OriginGuardMiddleware",
    "SECURITY_HEADERS",
    "SecurityHeadersMiddleware",
    "BLOCKED_FETCH_SITES",
    "CROSS_SITE_READ_EXEMPT_PATHS",
    "is_allowed_origin",
    "is_cross_site_request",
    "is_cross_site_write",
    "sanitize_validation_errors",
    "validation_exception_handler",
]
