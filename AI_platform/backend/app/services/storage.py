"""
附件儲存層服務 (P2-02)

硬性規範與設計要求：
- 實檔以伺服器產生之 UUID 命名：storage/uploads/<conversation_id>/<uuid>.pdf
- 原始檔名只存資料庫，絕不作為磁碟路徑（規範 #21）
- 資料庫僅存相對路徑 storage_relpath（相對於 STORAGE_DIR，例如 uploads/3/<uuid>.pdf）
- 路徑穿越防護：所有路徑解析後必須嚴格位於 STORAGE_DIR 之下
- 所有磁碟 I/O 一律透過 run_in_threadpool 執行，不阻塞事件迴圈（規範 #3）
- 路徑一律使用 pathlib，檔案一律 UTF-8 編碼，刪檔遇 PermissionError 只記 log 不使整體失敗（規範 #19）
"""

import hashlib
import json
import logging
import os
import shutil
import uuid
from pathlib import Path
from typing import Any, BinaryIO, Dict, Optional, Tuple, Union

from fastapi import UploadFile
from fastapi.concurrency import run_in_threadpool

from app.core.config import settings

logger = logging.getLogger("app.services.storage")

PDF_MAGIC_HEADER = b"%PDF-"
DEFAULT_CHUNK_SIZE = 65536


class StorageError(Exception):
    """儲存層基礎例外"""


class PathTraversalError(ValueError):
    """偵測到路徑穿越或非法相對路徑"""


class InvalidPDFHeaderError(StorageError):
    """檔案為空或檔頭非 %PDF-"""


class InvalidImageHeaderError(StorageError):
    """D-046：檔案為空或檔頭不是 png／jpeg／webp"""


class AttachmentTooLargeError(StorageError):
    """串流讀取期間檔案大小超過 MAX_UPLOAD_MB 上限"""

    def __init__(self, max_bytes: int, read_bytes: int):
        self.max_bytes = max_bytes
        self.read_bytes = read_bytes
        super().__init__(f"上傳檔案超過大小上限 ({max_bytes} bytes)")


class StorageService:
    """本機檔案儲存服務（封裝 STORAGE_DIR 下的安全讀寫與刪除）。"""

    def __init__(self, base_dir: Optional[Union[str, Path]] = None):
        self._explicit_base_dir = Path(base_dir).resolve() if base_dir is not None else None

    @property
    def base_dir(self) -> Path:
        if self._explicit_base_dir is not None:
            return self._explicit_base_dir
        return settings.storage_path

    def ensure_dirs_sync(self) -> Path:
        root = self.base_dir
        root.mkdir(parents=True, exist_ok=True)
        (root / "uploads").mkdir(parents=True, exist_ok=True)
        (root / "images").mkdir(parents=True, exist_ok=True)
        return root

    async def ensure_dirs(self) -> Path:
        return await run_in_threadpool(self.ensure_dirs_sync)

    def resolve_safe_path(self, relpath: str) -> Path:
        """
        將相對路徑解析為 STORAGE_DIR 下的絕對路徑，並嚴格防禦路徑穿越。
        """
        if not relpath or not isinstance(relpath, str):
            raise PathTraversalError("相對路徑不可為空")
        if "\x00" in relpath:
            raise PathTraversalError("路徑包含非法空字元")

        normalized = relpath.replace("\\", "/").strip()
        if normalized.startswith("/") or (len(normalized) >= 2 and normalized[1] == ":"):
            raise PathTraversalError("禁止使用絕對路徑或磁碟機代號")

        candidate_rel = Path(normalized)
        if candidate_rel.is_absolute() or ".." in candidate_rel.parts:
            raise PathTraversalError("禁止使用上層目錄穿越 (..)")

        root = self.base_dir
        resolved = (root / candidate_rel).resolve()
        try:
            is_inside = resolved.is_relative_to(root)
        except AttributeError:
            is_inside = str(resolved).startswith(str(root) + os.sep)

        if not is_inside or resolved == root:
            raise PathTraversalError("解析後路徑超出 STORAGE_DIR 範圍")
        return resolved

    def generate_pdf_relpath(self, conversation_id: int) -> str:
        """產生伺服器端 UUID 相對路徑：uploads/<conversation_id>/<uuid>.pdf"""
        return f"uploads/{int(conversation_id)}/{uuid.uuid4().hex}.pdf"

    def get_sidecar_relpath(self, pdf_relpath: str) -> str:
        """由 PDF 相對路徑推導 sidecar 抽取結果路徑：<uuid>.extracted.json"""
        self.resolve_safe_path(pdf_relpath)
        norm = pdf_relpath.replace("\\", "/")
        if norm.lower().endswith(".pdf"):
            return norm[:-4] + ".extracted.json"
        return norm + ".extracted.json"

    def get_index_relpath(self, pdf_relpath: str) -> str:
        """D-041：由 PDF 相對路徑推導檢索索引路徑：<uuid>.index.json（含段落與向量，不進 log，#22）"""
        self.resolve_safe_path(pdf_relpath)
        norm = pdf_relpath.replace("\\", "/")
        if norm.lower().endswith(".pdf"):
            return norm[:-4] + ".index.json"
        return norm + ".index.json"

    @staticmethod
    def _open_temp_for_write(abs_path: Path) -> BinaryIO:
        abs_path.parent.mkdir(parents=True, exist_ok=True)
        return open(abs_path, "wb")

    @staticmethod
    def _write_bytes_sync(fp: BinaryIO, data: bytes) -> None:
        fp.write(data)

    @staticmethod
    def _close_sync(fp: Optional[BinaryIO]) -> None:
        if fp is not None:
            fp.close()

    @staticmethod
    def _finalize_temp_sync(tmp_path: Path, final_path: Path) -> None:
        final_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(tmp_path), str(final_path))

    @staticmethod
    def _delete_path_sync(abs_path: Path) -> bool:
        try:
            if abs_path.exists():
                abs_path.unlink()
                return True
            return False
        except FileNotFoundError:
            return False
        except PermissionError as exc:
            logger.warning("刪除檔案遇 PermissionError（已略過不中斷）: path=%s err=%s", abs_path.name, exc)
            return False
        except OSError as exc:
            logger.warning("刪除檔案失敗（已略過不中斷）: path=%s err=%s", abs_path.name, exc)
            return False

    async def stream_save_pdf(
        self,
        conversation_id: int,
        upload_file: UploadFile,
        max_bytes: Optional[int] = None,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
    ) -> Tuple[str, str, int]:
        """
        邊讀邊檢查檔案魔術位元組 (%PDF-) 與大小上限，計算 sha256 並以 UUID 存檔。
        若超過上限立即中止並清理暫存檔，不先將整份檔案讀入記憶體。
        回傳：(pdf_relpath, sha256_hex, file_size_bytes)
        """
        limit_bytes = max_bytes if max_bytes is not None else int(settings.MAX_UPLOAD_MB) * 1024 * 1024
        await self.ensure_dirs()

        temp_relpath = f"uploads/{int(conversation_id)}/.tmp_{uuid.uuid4().hex}.pdf"
        temp_abs = self.resolve_safe_path(temp_relpath)
        final_relpath = self.generate_pdf_relpath(conversation_id)
        final_abs = self.resolve_safe_path(final_relpath)

        hasher = hashlib.sha256()
        total_bytes = 0
        header_buffer = bytearray()
        header_verified = False
        fp: Optional[BinaryIO] = None

        try:
            while True:
                chunk = await upload_file.read(chunk_size)
                if not chunk:
                    break

                total_bytes += len(chunk)
                if total_bytes > limit_bytes:
                    raise AttachmentTooLargeError(limit_bytes, total_bytes)

                if not header_verified:
                    header_buffer.extend(chunk)
                    if len(header_buffer) >= len(PDF_MAGIC_HEADER):
                        if not bytes(header_buffer[: len(PDF_MAGIC_HEADER)]) == PDF_MAGIC_HEADER:
                            raise InvalidPDFHeaderError("檔案標頭非有效 %PDF- 格式")
                        header_verified = True
                        fp = await run_in_threadpool(self._open_temp_for_write, temp_abs)
                        first_data = bytes(header_buffer)
                        hasher.update(first_data)
                        await run_in_threadpool(self._write_bytes_sync, fp, first_data)
                        header_buffer.clear()
                else:
                    hasher.update(chunk)
                    await run_in_threadpool(self._write_bytes_sync, fp, chunk)

            if total_bytes == 0 or not header_verified:
                raise InvalidPDFHeaderError("檔案為空或非有效 %PDF- 格式")

            await run_in_threadpool(self._close_sync, fp)
            fp = None
            await run_in_threadpool(self._finalize_temp_sync, temp_abs, final_abs)
            return final_relpath, hasher.hexdigest(), total_bytes

        except Exception:
            if fp is not None:
                try:
                    await run_in_threadpool(self._close_sync, fp)
                except Exception:
                    pass
            await run_in_threadpool(self._delete_path_sync, temp_abs)
            raise

    async def stream_save_image(
        self,
        conversation_id: int,
        upload_file: UploadFile,
        max_bytes: Optional[int] = None,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
    ) -> Tuple[str, str, int, str]:
        """
        D-046（模組 D）：邊讀邊檢查圖片檔頭（png／jpeg／webp）與大小上限，計算 sha256 並以 UUID 存檔。
        實檔：uploads/<conversation_id>/<uuid>.<ext>（副檔名由伺服器依檔頭決定，不採用使用者檔名）。
        回傳：(relpath, sha256_hex, file_size_bytes, detected_format)
        """
        from app.services.images import IMAGE_HEADER_BYTES, detect_image_format

        limit_bytes = max_bytes if max_bytes is not None else int(settings.MAX_IMAGE_MB) * 1024 * 1024
        await self.ensure_dirs()

        temp_relpath = f"uploads/{int(conversation_id)}/.tmp_{uuid.uuid4().hex}.img"
        temp_abs = self.resolve_safe_path(temp_relpath)

        hasher = hashlib.sha256()
        total_bytes = 0
        header_buffer = bytearray()
        detected: Optional[str] = None
        fp: Optional[BinaryIO] = None

        try:
            while True:
                chunk = await upload_file.read(chunk_size)
                if not chunk:
                    break

                total_bytes += len(chunk)
                if total_bytes > limit_bytes:
                    raise AttachmentTooLargeError(limit_bytes, total_bytes)

                if detected is None:
                    header_buffer.extend(chunk)
                    if len(header_buffer) >= IMAGE_HEADER_BYTES:
                        detected = detect_image_format(bytes(header_buffer[:IMAGE_HEADER_BYTES]))
                        if detected is None:
                            raise InvalidImageHeaderError("檔案標頭不是 png／jpeg／webp 圖片")
                        fp = await run_in_threadpool(self._open_temp_for_write, temp_abs)
                        first_data = bytes(header_buffer)
                        hasher.update(first_data)
                        await run_in_threadpool(self._write_bytes_sync, fp, first_data)
                        header_buffer.clear()
                else:
                    hasher.update(chunk)
                    await run_in_threadpool(self._write_bytes_sync, fp, chunk)

            if detected is None:
                # 檔案為空或短於檔頭長度
                raise InvalidImageHeaderError("檔案為空或不是有效的圖片")

            await run_in_threadpool(self._close_sync, fp)
            fp = None
            ext = {"png": "png", "jpeg": "jpg", "webp": "webp"}[detected]
            final_relpath = f"uploads/{int(conversation_id)}/{uuid.uuid4().hex}.{ext}"
            final_abs = self.resolve_safe_path(final_relpath)
            await run_in_threadpool(self._finalize_temp_sync, temp_abs, final_abs)
            return final_relpath, hasher.hexdigest(), total_bytes, detected

        except Exception:
            if fp is not None:
                try:
                    await run_in_threadpool(self._close_sync, fp)
                except Exception:
                    pass
            await run_in_threadpool(self._delete_path_sync, temp_abs)
            raise

    @staticmethod
    def _write_text_sync(abs_path: Path, text: str) -> None:
        abs_path.parent.mkdir(parents=True, exist_ok=True)
        abs_path.write_text(text, encoding="utf-8")

    @staticmethod
    def _read_text_sync(abs_path: Path) -> Optional[str]:
        if not abs_path.exists():
            return None
        return abs_path.read_text(encoding="utf-8")

    async def write_json_sidecar(self, pdf_relpath: str, payload: Dict[str, Any]) -> str:
        """將抽取文字與統計存為 UTF-8 sidecar JSON。"""
        sidecar_relpath = self.get_sidecar_relpath(pdf_relpath)
        sidecar_abs = self.resolve_safe_path(sidecar_relpath)
        serialized = json.dumps(payload, ensure_ascii=False)
        await run_in_threadpool(self._write_text_sync, sidecar_abs, serialized)
        return sidecar_relpath

    async def read_json_sidecar(self, pdf_relpath: str) -> Optional[Dict[str, Any]]:
        """讀取 sidecar JSON，若不存在回傳 None。"""
        sidecar_relpath = self.get_sidecar_relpath(pdf_relpath)
        sidecar_abs = self.resolve_safe_path(sidecar_relpath)
        raw = await run_in_threadpool(self._read_text_sync, sidecar_abs)
        if raw is None:
            return None
        return json.loads(raw)

    async def replace_json_sidecar(self, pdf_relpath: str, payload: Dict[str, Any]) -> str:
        """D-042：OCR 完成後整份換掉抽取 sidecar（先寫暫存檔再換名，中途失敗不留半成品）。"""
        sidecar_relpath = self.get_sidecar_relpath(pdf_relpath)
        sidecar_abs = self.resolve_safe_path(sidecar_relpath)
        serialized = json.dumps(payload, ensure_ascii=False)

        def _write_atomic() -> None:
            tmp = sidecar_abs.with_name(sidecar_abs.name + ".tmp")
            self._write_text_sync(tmp, serialized)
            os.replace(tmp, sidecar_abs)

        await run_in_threadpool(_write_atomic)
        return sidecar_relpath

    async def delete_index_sidecar(self, pdf_relpath: str) -> None:
        """D-042：文件文字改變（OCR）後刪除舊的檢索索引，下次問答時重建。"""
        try:
            await self.delete_file(self.get_index_relpath(pdf_relpath))
        except PathTraversalError:
            pass

    async def write_index_sidecar(self, pdf_relpath: str, payload: Dict[str, Any]) -> str:
        """D-041：寫入檢索索引（先寫暫存檔再換名，避免中途失敗留下半成品）。"""
        index_relpath = self.get_index_relpath(pdf_relpath)
        index_abs = self.resolve_safe_path(index_relpath)
        serialized = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))

        def _write_atomic() -> None:
            tmp = index_abs.with_name(index_abs.name + ".tmp")
            self._write_text_sync(tmp, serialized)
            os.replace(tmp, index_abs)

        await run_in_threadpool(_write_atomic)
        return index_relpath

    async def read_index_sidecar(self, pdf_relpath: str) -> Optional[Dict[str, Any]]:
        """D-041：讀取檢索索引；不存在或損毀時回傳 None（呼叫端會重建）。"""
        index_abs = self.resolve_safe_path(self.get_index_relpath(pdf_relpath))
        raw = await run_in_threadpool(self._read_text_sync, index_abs)
        if raw is None:
            return None
        try:
            return json.loads(raw)
        except ValueError:
            logger.warning("檢索索引損毀，將重建: %s", index_abs.name)
            return None

    async def delete_file(self, relpath: str) -> bool:
        """依相對路徑安全刪除單一檔案，遇 PermissionError 僅記 log 不失敗。"""
        try:
            abs_path = self.resolve_safe_path(relpath)
        except PathTraversalError as exc:
            logger.warning("拒絕刪除非法路徑: relpath=%s err=%s", relpath, exc)
            return False
        return await run_in_threadpool(self._delete_path_sync, abs_path)

    async def delete_attachment_files(self, pdf_relpath: str) -> None:
        """刪除附件 PDF 與其對應的 sidecar JSON、檢索索引（D-041）；圖片附件（D-046）只有實檔本身。"""
        await self.delete_file(pdf_relpath)
        if not pdf_relpath.replace("\\", "/").lower().endswith(".pdf"):
            return
        try:
            sidecar_relpath = self.get_sidecar_relpath(pdf_relpath)
            await self.delete_file(sidecar_relpath)
            await self.delete_file(self.get_index_relpath(pdf_relpath))
        except PathTraversalError:
            pass
