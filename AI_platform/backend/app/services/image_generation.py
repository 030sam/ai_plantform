"""
圖片生成（第三階段模組 E，D-049）

PO 決定（2026-12-02 決定卡）：只接「自架生圖網址」，格式為 OpenAI 相容的 POST {base_url}/images/generations
（例如 stable-diffusion.cpp 的 sd-server、LocalAI）。LM Studio 只能看圖不能生圖；Google 生圖需要開啟計費，本次不接。

- 呼叫：以 httpx 直連（不經 LiteLLM）。原因是只對接 OpenAI 相容的自架伺服器，直連可以完整控制送出的欄位、
  回應大小上限與取消；金鑰只放在這次請求的 Authorization 標頭（#1，不經環境變數），不重試（#16）。
- 回應：只接受 response_format=b64_json；伺服器回傳網址（url）時視為不支援，不去下載外部連結（#7）。
- 存檔：檢查檔頭（png／jpeg／webp）、大小（MAX_IMAGE_MB）、Pillow 可解碼與像素上限（MAX_IMAGE_PIXELS），
  通過後以 uuid 命名存到 uploads/<conv>/（與上傳的圖片同一個資料夾，刪除對話時一起刪除，#21）。
所有檔案 I/O 與 Pillow 運算在 run_in_threadpool 執行（#3）。
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import uuid
from dataclasses import dataclass
from typing import Any, Optional
from urllib.parse import urlsplit, urlunsplit

from fastapi.concurrency import run_in_threadpool

from app.core.config import settings

# 雲端供應商的網域：生圖只接自架伺服器，填這些網址一律拒絕
CLOUD_HOST_MARKERS = ("generativelanguage.googleapis.com", "api.anthropic.com", "api.openai.com")

# base64 比原始資料大約 4/3，另外留一點 JSON 外框的空間
_JSON_OVERHEAD_BYTES = 64 * 1024


class ImageGenUpstreamError(Exception):
    """生圖伺服器回傳 HTTP 錯誤（status_code 給 classify_chat_error 分類）。"""

    def __init__(self, status_code: int, message: str):
        self.status_code = int(status_code)
        super().__init__(message)


class ImageGenBadResponse(Exception):
    """生圖伺服器有回應，但內容不是可用的圖片（格式不符、太大、不是圖片）。"""

    code = "IMAGE_GEN_BAD_RESPONSE"

    def __init__(self, message: str):
        self.message = message
        super().__init__(message)


@dataclass(frozen=True)
class SavedImage:
    relpath: str
    sha256: str
    size_bytes: int
    format: str
    mime_type: str
    width: int
    height: int


def is_cloud_base_url(base_url: Optional[str]) -> bool:
    lower = (base_url or "").strip().lower()
    return any(marker in lower for marker in CLOUD_HOST_MARKERS)


def images_endpoint(base_url: str) -> str:
    """
    組出生圖端點。使用者通常填 http://127.0.0.1:1234/v1（與聊天的自架網址相同寫法）。
    只填到埠號（沒有路徑）時自動補 /v1；結尾的 / 去掉。
    """
    raw = (base_url or "").strip()
    parts = urlsplit(raw)
    path = parts.path.rstrip("/")
    if not path:
        path = "/v1"
    return urlunsplit((parts.scheme, parts.netloc, f"{path}/images/generations", "", ""))


def max_response_bytes() -> int:
    raw_limit = int(settings.MAX_IMAGE_MB) * 1024 * 1024
    return raw_limit * 4 // 3 + _JSON_OVERHEAD_BYTES


def decode_image_payload(payload: Any) -> bytes:
    """從 OpenAI 相容的回應 {"data": [{"b64_json": "..."}]} 取出圖片位元組。"""
    data = payload.get("data") if isinstance(payload, dict) else None
    first = data[0] if isinstance(data, list) and data else None
    if not isinstance(first, dict):
        raise ImageGenBadResponse("生圖伺服器的回應格式不對（找不到 data[0]）")
    b64 = first.get("b64_json")
    if not isinstance(b64, str) or not b64.strip():
        if first.get("url"):
            raise ImageGenBadResponse(
                "生圖伺服器回傳的是圖片網址，不是圖片資料。請確認它支援 response_format=b64_json"
            )
        raise ImageGenBadResponse("生圖伺服器沒有回傳圖片資料（b64_json）")
    text = b64.strip()
    if text.startswith("data:") and "," in text:
        text = text.split(",", 1)[1]
    try:
        raw = base64.b64decode(text, validate=False)
    except (binascii.Error, ValueError) as exc:
        raise ImageGenBadResponse("生圖伺服器回傳的圖片資料無法解碼") from exc
    if not raw:
        raise ImageGenBadResponse("生圖伺服器回傳的圖片是空的")
    return raw


async def request_openai_compatible_image(
    base_url: str,
    model: str,
    prompt: str,
    size: str,
    api_key: Optional[str],
    timeout_seconds: float,
    transport: Any = None,
) -> bytes:
    """
    Live 模式：POST {base_url}/images/generations，回傳圖片位元組。
    不重試；邊讀邊檢查回應大小；被取消（前端中止）時 httpx 會關閉連線。
    transport：只給測試注入 httpx.MockTransport（不連外，#14）。
    """
    import httpx

    url = images_endpoint(base_url)
    headers = {"Content-Type": "application/json"}
    if api_key and api_key != "local-no-key":
        headers["Authorization"] = f"Bearer {api_key}"
    body = {"model": model, "prompt": prompt, "n": 1, "size": size, "response_format": "b64_json"}
    limit = max_response_bytes()
    timeout = httpx.Timeout(float(timeout_seconds), connect=10.0)

    # trust_env=False：自架伺服器在本機或區域網路，不經系統代理
    async with httpx.AsyncClient(timeout=timeout, trust_env=False, transport=transport) as client:
        async with client.stream("POST", url, json=body, headers=headers) as resp:
            buf = bytearray()
            async for chunk in resp.aiter_bytes():
                buf.extend(chunk)
                if len(buf) > limit:
                    raise ImageGenBadResponse(f"生圖伺服器的回應超過 {settings.MAX_IMAGE_MB} MB 上限")
            if resp.status_code >= 400:
                snippet = bytes(buf[:500]).decode("utf-8", errors="replace")
                raise ImageGenUpstreamError(resp.status_code, f"HTTP {resp.status_code}: {snippet}")
    try:
        payload = json.loads(bytes(buf).decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ImageGenBadResponse("生圖伺服器的回應不是 JSON") from exc
    return decode_image_payload(payload)


def _save_generated_image_sync(conversation_id: int, raw: bytes) -> SavedImage:
    from app.services.images import IMAGE_HEADER_BYTES, ImageError, detect_image_format, probe_image_file
    from app.services.storage import StorageService

    max_bytes = int(settings.MAX_IMAGE_MB) * 1024 * 1024
    if len(raw) > max_bytes:
        raise ImageGenBadResponse(f"生成的圖片超過 {settings.MAX_IMAGE_MB} MB 上限")
    fmt = detect_image_format(raw[:IMAGE_HEADER_BYTES])
    if fmt is None:
        raise ImageGenBadResponse("生圖伺服器回傳的不是 png／jpeg／webp 圖片")

    storage = StorageService()
    storage.ensure_dirs_sync()
    ext = {"png": "png", "jpeg": "jpg", "webp": "webp"}[fmt]
    temp_rel = f"uploads/{int(conversation_id)}/.tmp_{uuid.uuid4().hex}.img"
    final_rel = f"uploads/{int(conversation_id)}/{uuid.uuid4().hex}.{ext}"
    temp_abs = storage.resolve_safe_path(temp_rel)
    final_abs = storage.resolve_safe_path(final_rel)
    temp_abs.parent.mkdir(parents=True, exist_ok=True)
    try:
        temp_abs.write_bytes(raw)
        try:
            info = probe_image_file(temp_abs, fmt, int(settings.MAX_IMAGE_PIXELS))
        except ImageError as exc:
            raise ImageGenBadResponse(f"生成的圖片無法使用：{exc.message}") from exc
        StorageService._finalize_temp_sync(temp_abs, final_abs)
    finally:
        StorageService._delete_path_sync(temp_abs)
    return SavedImage(
        relpath=final_rel,
        sha256=hashlib.sha256(raw).hexdigest(),
        size_bytes=len(raw),
        format=fmt,
        mime_type=info.mime_type,
        width=info.width,
        height=info.height,
    )


async def save_generated_image(conversation_id: int, raw: bytes) -> SavedImage:
    return await run_in_threadpool(_save_generated_image_sync, conversation_id, raw)
