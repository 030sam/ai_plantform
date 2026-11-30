"""
圖片輸入工具（第三階段第二批模組 D，P3-20 / P3-22，D-046）

- 格式判斷：只接受 png／jpg／webp，副檔名、Content-Type 與檔頭魔術位元組三者必須一致（#21）。
- 解碼檢查：以 Pillow 驗證可以解碼並讀取寬高；像素數超過 MAX_IMAGE_PIXELS 直接拒絕（防解壓縮炸彈）。
- 送出準備：只在送出當下於記憶體讀檔、必要時縮小，轉成 data URL；Base64 不落地、不寫 log、不存 DB（#7）。
所有讀檔與 Pillow 運算都是同步函式，呼叫端必須包在 run_in_threadpool 內（#3）。
"""

from __future__ import annotations

import base64
import io
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional, Tuple

# 副檔名 → (正規格式名稱, MIME)
IMAGE_EXTENSIONS: Dict[str, Tuple[str, str]] = {
    ".png": ("png", "image/png"),
    ".jpg": ("jpeg", "image/jpeg"),
    ".jpeg": ("jpeg", "image/jpeg"),
    ".webp": ("webp", "image/webp"),
}

# 各格式可接受的 Content-Type（瀏覽器偶爾送 image/jpg、image/x-png）
IMAGE_CONTENT_TYPES: Dict[str, Tuple[str, ...]] = {
    "png": ("image/png", "image/x-png"),
    "jpeg": ("image/jpeg", "image/jpg", "image/pjpeg"),
    "webp": ("image/webp",),
}

# 判斷檔頭需要的最少位元組數（WebP 要 12 bytes）
IMAGE_HEADER_BYTES = 12


class ImageError(Exception):
    code = "IMAGE_INVALID"

    def __init__(self, message: str):
        self.message = message
        super().__init__(message)


class ImageUnreadableError(ImageError):
    code = "IMAGE_UNREADABLE"


class ImageTooManyPixelsError(ImageError):
    code = "IMAGE_TOO_MANY_PIXELS"

    def __init__(self, width: int, height: int, max_pixels: int):
        self.width = width
        self.height = height
        self.max_pixels = max_pixels
        super().__init__(f"圖片尺寸過大（{width}×{height}），像素數上限為 {max_pixels:,}")


@dataclass(frozen=True)
class ImageInfo:
    format: str  # png | jpeg | webp
    mime_type: str
    width: int
    height: int


def is_image_filename(filename: str) -> bool:
    return Path(filename or "").suffix.lower() in IMAGE_EXTENSIONS


def format_from_extension(filename: str) -> Optional[Tuple[str, str]]:
    return IMAGE_EXTENSIONS.get(Path(filename or "").suffix.lower())


def detect_image_format(header: bytes) -> Optional[str]:
    """依檔頭魔術位元組判斷格式；不是 png／jpeg／webp 時回傳 None。"""
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if header.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WEBP":
        return "webp"
    return None


def content_type_matches(fmt: str, content_type: str) -> bool:
    return (content_type or "").split(";")[0].strip().lower() in IMAGE_CONTENT_TYPES.get(fmt, ())


def probe_image_file(abs_path: Path, expected_format: str, max_pixels: int) -> ImageInfo:
    """
    同步：以 Pillow 驗證圖片可解碼、格式與檔頭一致，並回傳寬高。
    先讀尺寸（不解碼整張）判斷像素上限，再 verify() 檢查檔案完整性。
    """
    from PIL import Image, UnidentifiedImageError

    try:
        with Image.open(abs_path) as img:
            width, height = int(img.width), int(img.height)
            pil_format = (img.format or "").lower()
            if width <= 0 or height <= 0:
                raise ImageUnreadableError("圖片尺寸無效")
            if width * height > max_pixels:
                raise ImageTooManyPixelsError(width, height, max_pixels)
            img.verify()
    except ImageError:
        raise
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError) as exc:
        raise ImageUnreadableError("無法解讀這張圖片，檔案可能已損毀") from exc
    except Image.DecompressionBombError as exc:  # type: ignore[attr-defined]
        raise ImageUnreadableError("圖片尺寸異常，已拒絕") from exc

    if pil_format != expected_format:
        raise ImageUnreadableError("圖片內容與副檔名不符")
    _, mime = next(v for v in IMAGE_EXTENSIONS.values() if v[0] == expected_format)
    return ImageInfo(format=expected_format, mime_type=mime, width=width, height=height)


def build_image_data_url(abs_path: Path, max_edge_px: int, max_pixels: int) -> Tuple[str, Dict[str, int]]:
    """
    同步：送出前讀取圖片，長邊超過 max_edge_px 時等比縮小，轉成 data URL。
    回傳 (data_url, {"width", "height", "resized"})；data URL 只留在記憶體，呼叫端不得寫入 log 或資料庫。
    縮小後一律重新編碼：有透明度的存 PNG，其餘存 JPEG（品質 90），以減少送出的資料量。
    沒有縮小時直接送原檔位元組（保持原格式）。
    """
    from PIL import Image, ImageOps

    raw = abs_path.read_bytes()
    fmt = detect_image_format(raw[:IMAGE_HEADER_BYTES])
    if fmt is None:
        raise ImageUnreadableError("圖片檔頭無效")

    try:
        with Image.open(io.BytesIO(raw)) as img:
            width, height = int(img.width), int(img.height)
            if width * height > max_pixels:
                raise ImageTooManyPixelsError(width, height, max_pixels)
            if max(width, height) <= max_edge_px:
                mime = {"png": "image/png", "jpeg": "image/jpeg", "webp": "image/webp"}[fmt]
                data_url = f"data:{mime};base64," + base64.b64encode(raw).decode("ascii")
                return data_url, {"width": width, "height": height, "resized": 0}

            # 依 EXIF 方向轉正再縮小，避免手機照片送出後變成橫躺
            work = ImageOps.exif_transpose(img)
            work.thumbnail((max_edge_px, max_edge_px), Image.LANCZOS)
            has_alpha = work.mode in ("RGBA", "LA") or (work.mode == "P" and "transparency" in work.info)
            buf = io.BytesIO()
            if has_alpha:
                work.save(buf, format="PNG", optimize=True)
                mime = "image/png"
            else:
                work.convert("RGB").save(buf, format="JPEG", quality=90)
                mime = "image/jpeg"
            new_w, new_h = work.size
    except ImageError:
        raise
    except Exception as exc:
        raise ImageUnreadableError("無法解讀這張圖片，檔案可能已損毀") from exc

    data_url = f"data:{mime};base64," + base64.b64encode(buf.getvalue()).decode("ascii")
    return data_url, {"width": int(new_w), "height": int(new_h), "resized": 1}
