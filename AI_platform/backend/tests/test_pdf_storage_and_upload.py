import hashlib
import io
import json
from pathlib import Path
from unittest.mock import patch

import pymupdf
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.api import attachments as attachments_api  # noqa: F401
from app.api import conversations as conversations_api  # noqa: F401
from app.core.config import settings
from app.core.database import Base, get_db
from app.main import app
from app.models.attachments import Attachment
from app.models.conversations import Conversation
from app.services.storage import AttachmentTooLargeError, PathTraversalError, StorageService


def _make_pdf_bytes(pages_text: list[str]) -> bytes:
    import textwrap

    doc = pymupdf.open()
    for txt in pages_text:
        page = doc.new_page()
        if txt:
            y = 50
            for raw_line in txt.splitlines():
                for wrapped in (textwrap.wrap(raw_line, width=36) or [""]):
                    if y > 780:
                        break
                    page.insert_text((40, y), wrapped, fontname="china-t", fontsize=11)
                    y += 16
    data = doc.tobytes()
    doc.close()
    return data


async def _setup_db_and_storage(tmp_path: Path, monkeypatch):
    storage_root = tmp_path / "storage"
    monkeypatch.setattr(settings, "STORAGE_DIR", str(storage_root))

    db_file = tmp_path / "pdf_storage_upload_test.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file.as_posix()}", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_maker = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async def override_get_db():
        async with session_maker() as s:
            yield s

    app.dependency_overrides[get_db] = override_get_db
    return engine, session_maker, storage_root


@pytest.mark.asyncio
async def test_upload_validation_rejects_invalid_and_oversized_tp2_01(tmp_path, monkeypatch):
    """
    T-P2-01 (P2-03):
    1. 非 .pdf 副檔名、改副檔名的 .exe、Content-Type 不符、空檔皆回正確錯誤碼 (415)
    2. 超過 MAX_UPLOAD_MB 上限回 413 ATTACHMENT_TOO_LARGE
    3. StorageService.stream_save_pdf 邊讀邊計大小，不將超大檔整檔讀入記憶體
    """
    engine, session_maker, storage_root = await _setup_db_and_storage(tmp_path, monkeypatch)
    try:
        async with session_maker() as db:
            conv = Conversation(title="上傳驗證對話")
            db.add(conv)
            await db.commit()
            await db.refresh(conv)
            conv_id = conv.id

        valid_pdf = _make_pdf_bytes(["第一頁正常文字內容，確保這是一份合法的 PDF 文件測試。" * 3])

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            # 1) 非 PDF 副檔名
            r_ext = await client.post(
                f"/api/conversations/{conv_id}/attachments",
                files={"file": ("notes.txt", valid_pdf, "application/pdf")},
            )
            assert r_ext.status_code == 415
            assert r_ext.json()["detail"]["error"]["code"] == "ATTACHMENT_TYPE_UNSUPPORTED"

            # 2) 改副檔名的 exe (檔頭非 %PDF-)
            r_exe = await client.post(
                f"/api/conversations/{conv_id}/attachments",
                files={"file": ("malware.pdf", b"MZ\x90\x00\x03\x00\x00\x00FAKE_EXE", "application/pdf")},
            )
            assert r_exe.status_code == 415
            assert r_exe.json()["detail"]["error"]["code"] == "ATTACHMENT_TYPE_UNSUPPORTED"

            # 3) Content-Type 不符
            r_ct = await client.post(
                f"/api/conversations/{conv_id}/attachments",
                files={"file": ("doc.pdf", valid_pdf, "text/plain")},
            )
            assert r_ct.status_code == 415
            assert r_ct.json()["detail"]["error"]["code"] == "ATTACHMENT_TYPE_UNSUPPORTED"

            # 4) 空檔
            r_empty = await client.post(
                f"/api/conversations/{conv_id}/attachments",
                files={"file": ("empty.pdf", b"", "application/pdf")},
            )
            assert r_empty.status_code == 415
            assert r_empty.json()["detail"]["error"]["code"] == "ATTACHMENT_TYPE_UNSUPPORTED"

            # 5) 超過大小上限（將 MAX_UPLOAD_MB 設為 1 MB，上傳 1.1 MB %PDF- 檔）
            monkeypatch.setattr(settings, "MAX_UPLOAD_MB", 1)
            oversized = b"%PDF-1.4\n" + (b"0" * (1024 * 1024 + 100))
            r_big = await client.post(
                f"/api/conversations/{conv_id}/attachments",
                files={"file": ("big.pdf", oversized, "application/pdf")},
            )
            assert r_big.status_code == 413
            assert r_big.json()["detail"]["error"]["code"] == "ATTACHMENT_TOO_LARGE"

        # 確認沒有殘留失敗實檔
        upload_dir = storage_root / "uploads" / str(conv_id)
        if upload_dir.exists():
            assert list(upload_dir.iterdir()) == []

        # 6) 串流分塊讀取驗證：模擬超大串流 UploadFile，若呼叫 read(-1) 或 read() 整檔讀取即失敗
        class _StreamingOnlyUploadFile:
            def __init__(self, chunk_size: int, total_chunks: int):
                self._chunk_size = chunk_size
                self._remaining = total_chunks
                self.read_calls = 0

            async def read(self, size: int = -1) -> bytes:
                assert size > 0, "禁止不帶 chunk_size 一次整檔讀入記憶體"
                self.read_calls += 1
                if self._remaining <= 0:
                    return b""
                self._remaining -= 1
                if self.read_calls == 1:
                    return b"%PDF-1.4\n" + b"A" * (min(size, self._chunk_size) - 9)
                return b"B" * min(size, self._chunk_size)

        fake_upload = _StreamingOnlyUploadFile(chunk_size=1024, total_chunks=100)
        storage = StorageService(base_dir=storage_root)
        with pytest.raises(AttachmentTooLargeError):
            await storage.stream_save_pdf(conv_id, fake_upload, max_bytes=2500, chunk_size=1024)
        # 在第 3 塊（3072 > 2500）即中止，絕未讀完 100 塊
        assert fake_upload.read_calls == 3
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_path_safety_uuid_naming_and_no_server_path_leak_tp2_02(tmp_path, monkeypatch):
    """
    T-P2-02 (P2-02):
    1. 路徑穿越檔名 (../, ..\\, 絕對路徑)、Unicode、超長檔名：實檔一律 UUID 命名且位於 STORAGE_DIR 內
    2. API 回應絕不含伺服器磁碟路徑或 storage_relpath
    3. StorageService.resolve_safe_path 拒絕所有越界路徑
    """
    engine, session_maker, storage_root = await _setup_db_and_storage(tmp_path, monkeypatch)
    storage = StorageService(base_dir=storage_root)

    for bad in ("", "../secret.pdf", "..\\secret.pdf", "/etc/passwd", "C:\\Windows\\win.ini", "a\x00b.pdf", "."):
        with pytest.raises(PathTraversalError):
            storage.resolve_safe_path(bad)

    try:
        async with session_maker() as db:
            conv = Conversation(title="路徑安全測試")
            db.add(conv)
            await db.commit()
            await db.refresh(conv)
            conv_id = conv.id

        test_names = [
            "../../../evil_unix.pdf",
            "..\\..\\evil_win.pdf",
            "C:\\Users\\admin\\absolute.pdf",
            "報告_日本語_한국어_測試.pdf",
            ("超長檔名_" * 80) + ".pdf",
        ]

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            for idx, fname in enumerate(test_names):
                pdf_bytes = _make_pdf_bytes([f"Unique content {idx}: " + ("這是一段足夠長的中文測試文件內容。" * 5)])
                resp = await client.post(
                    f"/api/conversations/{conv_id}/attachments",
                    files={"file": (fname, pdf_bytes, "application/pdf")},
                )
                assert resp.status_code == 201
                body_text = resp.text
                data = resp.json()

                # 回應不含伺服器路徑與 relpath
                assert "storage_relpath" not in data
                assert str(storage_root) not in body_text
                assert str(tmp_path) not in body_text
                assert len(data["original_filename"]) <= 255
                assert ".." not in data["original_filename"]

            list_resp = await client.get(f"/api/conversations/{conv_id}/attachments")
            assert list_resp.status_code == 200
            assert "storage_relpath" not in list_resp.text
            assert str(storage_root) not in list_resp.text

        async with session_maker() as db:
            rows = (await db.execute(select(Attachment).where(Attachment.conversation_id == conv_id))).scalars().all()
            assert len(rows) == len(test_names)
            for att in rows:
                assert att.storage_relpath.startswith(f"uploads/{conv_id}/")
                resolved = storage.resolve_safe_path(att.storage_relpath)
                assert resolved.exists()
                assert resolved.is_relative_to(storage_root.resolve())
                # 確認實檔名是 32 碼 hex UUID，而非原始檔名
                assert len(resolved.stem) == 32
                assert "evil" not in resolved.name
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_upload_deduplication_same_conversation_tp2_03(tmp_path, monkeypatch):
    """
    T-P2-03 (P2-03):
    同一對話重複上傳相同 PDF → 第二次回傳 HTTP 200 與同一附件 id，不重複存檔；
    不同對話上傳相同 PDF → 各自獨立建檔。
    """
    engine, session_maker, storage_root = await _setup_db_and_storage(tmp_path, monkeypatch)
    try:
        async with session_maker() as db:
            c1 = Conversation(title="對話一")
            c2 = Conversation(title="對話二")
            db.add_all([c1, c2])
            await db.commit()
            await db.refresh(c1)
            await db.refresh(c2)

        pdf_bytes = _make_pdf_bytes(["這是重複上傳去重測試文件，內容包含足夠文字避免被誤判為掃描檔。" * 4])

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            r1 = await client.post(
                f"/api/conversations/{c1.id}/attachments",
                files={"file": ("report.pdf", pdf_bytes, "application/pdf")},
            )
            assert r1.status_code == 201
            id1 = r1.json()["id"]

            r2 = await client.post(
                f"/api/conversations/{c1.id}/attachments",
                files={"file": ("report_renamed.pdf", pdf_bytes, "application/pdf")},
            )
            assert r2.status_code == 200
            assert r2.json()["id"] == id1
            assert r2.json()["deduplicated"] is True

            # 不同對話不跨對話去重
            r3 = await client.post(
                f"/api/conversations/{c2.id}/attachments",
                files={"file": ("report.pdf", pdf_bytes, "application/pdf")},
            )
            assert r3.status_code == 201
            assert r3.json()["id"] != id1

        c1_pdfs = list((storage_root / "uploads" / str(c1.id)).glob("*.pdf"))
        assert len(c1_pdfs) == 1
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_cascade_delete_and_permission_error_resilience_tp2_16(tmp_path, monkeypatch, caplog):
    """
    T-P2-16 (B-5 / P2-11 / #19):
    1. DELETE /api/attachments/{id} 同時移除 DB 列、PDF 實檔與 .extracted.json sidecar
    2. DELETE /api/conversations/{id} 連動清理所有附件實檔與 sidecar
    3. 刪檔遇到 PermissionError 時 API 仍回 204 並記錄警告，不使整體失敗
    """
    engine, session_maker, storage_root = await _setup_db_and_storage(tmp_path, monkeypatch)
    try:
        async with session_maker() as db:
            c1 = Conversation(title="刪除測試一")
            c2 = Conversation(title="刪除測試二")
            c3 = Conversation(title="權限錯誤測試")
            db.add_all([c1, c2, c3])
            await db.commit()
            for c in (c1, c2, c3):
                await db.refresh(c)

        pdf_a = _make_pdf_bytes(["文件 A 內容：" + "測試段落" * 20])
        pdf_b = _make_pdf_bytes(["文件 B 內容：" + "測試段落" * 20])
        pdf_c = _make_pdf_bytes(["文件 C 內容：" + "測試段落" * 20])

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            ra = await client.post(
                f"/api/conversations/{c1.id}/attachments",
                files={"file": ("a.pdf", pdf_a, "application/pdf")},
            )
            rb = await client.post(
                f"/api/conversations/{c2.id}/attachments",
                files={"file": ("b.pdf", pdf_b, "application/pdf")},
            )
            rc = await client.post(
                f"/api/conversations/{c3.id}/attachments",
                files={"file": ("c.pdf", pdf_c, "application/pdf")},
            )
            assert ra.status_code == 201 and rb.status_code == 201 and rc.status_code == 201
            att_a_id = ra.json()["id"]

            # 1) 刪除單一附件
            assert len(list((storage_root / "uploads" / str(c1.id)).glob("*"))) == 2  # .pdf + .extracted.json
            del_att = await client.delete(f"/api/attachments/{att_a_id}")
            assert del_att.status_code == 204
            assert list((storage_root / "uploads" / str(c1.id)).glob("*")) == []

            # 2) 刪除對話連動清理實檔與 sidecar
            assert len(list((storage_root / "uploads" / str(c2.id)).glob("*"))) == 2
            del_conv = await client.delete(f"/api/conversations/{c2.id}")
            assert del_conv.status_code == 204
            assert list((storage_root / "uploads" / str(c2.id)).glob("*")) == []

            # 3) PermissionError 時 API 仍成功 (204) 並記 log
            caplog.clear()
            with patch.object(Path, "unlink", side_effect=PermissionError("locked by antivirus")):
                del_perm = await client.delete(f"/api/conversations/{c3.id}")
            assert del_perm.status_code == 204
            assert any("PermissionError" in rec.message for rec in caplog.records)
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_orphan_check_detects_both_types_without_deleting_tp2_17(tmp_path, capsys):
    """
    T-P2-17 (B-5 / P2-11):
    手動製造兩種孤兒：
    1. DB 有紀錄但磁碟檔案遺失 (missing_on_disk)
    2. 磁碟有檔案但 DB 無紀錄 (orphan_files_on_disk)
    驗證 scripts/check_orphans.py 兩種皆能回報，且預設不刪除任何磁碟檔案。
    """
    import sys

    scripts_dir = Path(__file__).resolve().parents[2] / "scripts"
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))
    import check_orphans

    storage_root = tmp_path / "orphan_storage"
    (storage_root / "uploads" / "1").mkdir(parents=True, exist_ok=True)
    db_file = tmp_path / "orphan_check_test.db"
    db_url = f"sqlite+aiosqlite:///{db_file.as_posix()}"

    engine = create_async_engine(db_url, echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_maker = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    try:
        async with session_maker() as db:
            conv = Conversation(title="孤兒檢查")
            db.add(conv)
            await db.commit()
            await db.refresh(conv)

            missing_rel = f"uploads/{conv.id}/missing_file.pdf"
            valid_rel = f"uploads/{conv.id}/valid_file.pdf"
            (storage_root / "uploads" / str(conv.id)).mkdir(parents=True, exist_ok=True)
            (storage_root / valid_rel).write_bytes(b"%PDF-1.4 valid")
            (storage_root / f"uploads/{conv.id}/valid_file.extracted.json").write_text("{}", encoding="utf-8")

            # 磁碟孤兒檔案（DB 無紀錄）
            orphan_pdf = storage_root / "uploads" / str(conv.id) / "orphan_disk.pdf"
            orphan_pdf.write_bytes(b"%PDF-1.4 orphan")

            db.add_all([
                Attachment(
                    conversation_id=conv.id,
                    attachment_type="pdf",
                    original_filename="missing.pdf",
                    mime_type="application/pdf",
                    file_size_bytes=100,
                    storage_relpath=missing_rel,
                    sha256="a" * 64,
                ),
                Attachment(
                    conversation_id=conv.id,
                    attachment_type="pdf",
                    original_filename="valid.pdf",
                    mime_type="application/pdf",
                    file_size_bytes=100,
                    storage_relpath=valid_rel,
                    sha256="b" * 64,
                ),
            ])
            await db.commit()

        report = await check_orphans.scan_orphans(db_url=db_url, storage_dir=storage_root)
        assert report["missing_on_disk"] == [missing_rel]
        assert report["orphan_files_on_disk"] == [f"uploads/{conv.id}/orphan_disk.pdf"]
        # 預設 scan_orphans 不刪除磁碟孤兒檔案
        assert orphan_pdf.exists()
    finally:
        await engine.dispose()
