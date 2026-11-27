import json
import re
from pathlib import Path
from unittest.mock import patch

import pymupdf
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.api import pdf_run as pdf_run_api  # noqa: F401
from app.core.config import settings
from app.core.crypto import get_crypto_service
from app.core.database import Base, get_db
from app.main import app
from app.models.api_keys import APIKey
from app.models.attachments import Attachment
from app.models.conversations import Conversation
from app.models.messages import Message
from app.models.usage_logs import UsageLog
from app.services.fake_provider import FakeProvider
from app.services.llm import LLMService
from app.services.map_reduce import MapReduceEngine
from app.services.storage import StorageService


def _parse_sse_events(raw_text: str) -> list[dict]:
    events = []
    for block in raw_text.replace("\r\n", "\n").split("\n\n"):
        if not block.strip():
            continue
        evt_name = "message"
        data_lines = []
        for line in block.splitlines():
            if line.startswith("event:"):
                evt_name = line[6:].strip()
            elif line.startswith("data:"):
                data_lines.append(line[5:].strip())
        if data_lines:
            events.append({"event": evt_name, "data": json.loads("\n".join(data_lines))})
    return events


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


async def _setup_env(tmp_path: Path, monkeypatch):
    storage_root = tmp_path / "storage"
    monkeypatch.setattr(settings, "STORAGE_DIR", str(storage_root))

    db_file = tmp_path / "pdf_map_reduce_sse_test.db"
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
async def test_scanned_pdf_and_estimate_digest_guards_tp2_07_09(tmp_path, monkeypatch):
    """
    T-P2-07: 對掃描疑似檔打 /pdf-run → 422 PDF_SCANNED_SUSPECTED；messages、usage_logs 無新增；FakeProvider 呼叫 = 0
    T-P2-09: 不帶 / 帶錯 estimate_digest、預估後改模型或參數 → 409 ESTIMATE_NOT_CONFIRMED / ESTIMATE_STALE；FakeProvider 呼叫 = 0
    """
    engine, session_maker, _ = await _setup_env(tmp_path, monkeypatch)
    try:
        async with session_maker() as db:
            key = APIKey(
                alias="測試Key",
                provider="gemini",
                encrypted_key=get_crypto_service().encrypt("AIzaPdfRunGuardTest1234"),
                key_last4="1234",
                billing_mode="free",
            )
            conv = Conversation(title="守衛測試")
            db.add_all([key, conv])
            await db.commit()
            await db.refresh(key)
            await db.refresh(conv)

        normal_pdf = _make_pdf_bytes([("這是一份正常的測試文字型 PDF 內容段落。" * 10) for _ in range(2)])
        scanned_pdf = _make_pdf_bytes(["", ""])

        with patch.object(FakeProvider, "acompletion", side_effect=AssertionError("守衛階段不可呼叫模型")):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                up_norm = await client.post(
                    f"/api/conversations/{conv.id}/attachments",
                    files={"file": ("normal.pdf", normal_pdf, "application/pdf")},
                )
                up_scan = await client.post(
                    f"/api/conversations/{conv.id}/attachments",
                    files={"file": ("scan.pdf", scanned_pdf, "application/pdf")},
                )
                assert up_norm.status_code == 201 and up_scan.status_code == 201
                norm_id = up_norm.json()["id"]
                scan_id = up_scan.json()["id"]

                # T-P2-07: 掃描檔打 /pdf-run -> 422
                r_scan = await client.post(
                    f"/api/conversations/{conv.id}/pdf-run",
                    json={
                        "attachment_id": scan_id,
                        "api_key_id": key.id,
                        "model": "gemini-3.5-flash-lite",
                        "action_id": "summary",
                        "estimate_digest": "sha256:fake",
                    },
                )
                assert r_scan.status_code == 422
                assert r_scan.json()["detail"]["error"]["code"] == "PDF_SCANNED_SUSPECTED"

                # 先對正常檔做預估取得 digest
                r_est = await client.post(
                    f"/api/attachments/{norm_id}/estimate",
                    json={"api_key_id": key.id, "model": "gemini-3.5-flash-lite", "action_id": "summary"},
                )
                assert r_est.status_code == 200
                digest = r_est.json()["estimate_digest"]

                # T-P2-09 (1): 不帶 estimate_digest -> 409 ESTIMATE_NOT_CONFIRMED
                r_missing = await client.post(
                    f"/api/conversations/{conv.id}/pdf-run",
                    json={
                        "attachment_id": norm_id,
                        "api_key_id": key.id,
                        "model": "gemini-3.5-flash-lite",
                        "action_id": "summary",
                    },
                )
                assert r_missing.status_code == 409
                assert r_missing.json()["detail"]["error"]["code"] == "ESTIMATE_NOT_CONFIRMED"

                # T-P2-09 (2): 帶錯 estimate_digest -> 409 ESTIMATE_STALE
                r_wrong = await client.post(
                    f"/api/conversations/{conv.id}/pdf-run",
                    json={
                        "attachment_id": norm_id,
                        "api_key_id": key.id,
                        "model": "gemini-3.5-flash-lite",
                        "action_id": "summary",
                        "estimate_digest": "sha256:wrong",
                    },
                )
                assert r_wrong.status_code == 409
                assert r_wrong.json()["detail"]["error"]["code"] == "ESTIMATE_STALE"

                # T-P2-09 (3): 預估後改模型 → 409 ESTIMATE_STALE
                r_model_changed = await client.post(
                    f"/api/conversations/{conv.id}/pdf-run",
                    json={
                        "attachment_id": norm_id,
                        "api_key_id": key.id,
                        "model": "gemini-2.5-flash",
                        "action_id": "summary",
                        "estimate_digest": digest,
                    },
                )
                assert r_model_changed.status_code == 409
                assert r_model_changed.json()["detail"]["error"]["code"] == "ESTIMATE_STALE"

                # T-P2-09 (4): 預估後改 action_id 或 params → 409 ESTIMATE_STALE
                r_action_changed = await client.post(
                    f"/api/conversations/{conv.id}/pdf-run",
                    json={
                        "attachment_id": norm_id,
                        "api_key_id": key.id,
                        "model": "gemini-3.5-flash-lite",
                        "action_id": "key_points",
                        "estimate_digest": digest,
                    },
                )
                assert r_action_changed.status_code == 409
                assert r_action_changed.json()["detail"]["error"]["code"] == "ESTIMATE_STALE"

        async with session_maker() as db:
            msgs = (await db.execute(select(Message).where(Message.conversation_id == conv.id))).scalars().all()
            logs = (await db.execute(select(UsageLog))).scalars().all()
            assert msgs == []
            assert logs == []
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_map_reduce_completeness_and_multilayer_reduce_tp2_11(tmp_path, monkeypatch):
    """
    T-P2-11 (B-1 / P2-08 / P2-09):
    1. 透過 /pdf-run 執行 N 塊 Map-Reduce：FakeProvider 回傳 [CHUNK_i] 標記，
       驗證 Map N 次、Reduce 輸入包含全部 N 個標記、usage_logs 筆數 = 呼叫次數、
       attachments.message_id 已關聯、user 訊息不含抽取全文、assistant metadata 存有 pdf_map_results
    2. 驗證多層 Reduce（Group Reduce + Final Reduce）下全部 N 個 [CHUNK_i] 標記仍全數納入
    """
    engine, session_maker, storage_root = await _setup_env(tmp_path, monkeypatch)
    storage = StorageService(base_dir=storage_root)

    try:
        async with session_maker() as db:
            key = APIKey(
                alias="MapReduceKey",
                provider="gemini",
                encrypted_key=get_crypto_service().encrypt("AIzaMapReduceKey1234"),
                key_last4="1234",
                billing_mode="free",
            )
            conv = Conversation(title="新對話")
            db.add_all([key, conv])
            await db.commit()
            await db.refresh(key)
            await db.refresh(conv)

            pdf_rel = storage.generate_pdf_relpath(conv.id)
            pdf_abs = storage.resolve_safe_path(pdf_rel)
            pdf_abs.parent.mkdir(parents=True, exist_ok=True)
            pdf_abs.write_bytes(b"%PDF-1.4 dummy")
            pages = [
                {"n": i + 1, "text": f"PAGE_{i+1}_SECRET_TEXT " + ("繁體中文段落測試數據說明。" * 15), "char_count": 200, "has_images": False}
                for i in range(4)
            ]
            await storage.write_json_sidecar(
                pdf_rel,
                {
                    "pages": pages,
                    "stats": {
                        "page_count": 4,
                        "char_count": 800,
                        "avg_chars_per_page": 200.0,
                        "low_text_pages": 0,
                        "is_scanned_suspected": False,
                        "scan_note": None,
                    },
                },
            )
            att = Attachment(
                conversation_id=conv.id,
                attachment_type="pdf",
                original_filename="年度研究.pdf",
                mime_type="application/pdf",
                file_size_bytes=2048,
                storage_relpath=pdf_rel,
                sha256="1" * 64,
            )
            db.add(att)
            await db.commit()
            await db.refresh(att)
            att_id = att.id

        fake_provider = FakeProvider()

        def _make_llm(self=None, *args, **kwargs):
            return fake_provider

        with patch("app.api.pdf_run.AsyncSessionLocal", side_effect=session_maker), \
             patch("app.services.map_reduce.AsyncSessionLocal", side_effect=session_maker), \
             patch("app.api.pdf_run.MapReduceEngine", side_effect=lambda: MapReduceEngine(llm_service=LLMService(fake_provider=fake_provider))):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                r_est = await client.post(
                    f"/api/attachments/{att_id}/estimate",
                    json={
                        "api_key_id": key.id,
                        "model": "gemini-3.5-flash-lite",
                        "action_id": "summary",
                        "chunk_target_tokens": 120,
                        "chunk_overlap_tokens": 20,
                    },
                )
                assert r_est.status_code == 200
                est = r_est.json()
                assert est["strategy"] == "map_reduce"
                n_chunks = est["chunk_count"]
                assert n_chunks >= 3

                r_run = await client.post(
                    f"/api/conversations/{conv.id}/pdf-run",
                    json={
                        "attachment_id": att_id,
                        "api_key_id": key.id,
                        "model": "gemini-3.5-flash-lite",
                        "action_id": "summary",
                        "chunk_target_tokens": 120,
                        "chunk_overlap_tokens": 20,
                        "estimate_digest": est["estimate_digest"],
                    },
                )
                assert r_run.status_code == 200

        events = _parse_sse_events(r_run.text)
        evt_names = [e["event"] for e in events]
        assert evt_names[0] == "meta"
        assert "progress" in evt_names
        assert "delta" in evt_names
        assert "usage" in evt_names
        assert evt_names[-1] == "done"
        assert events[-1]["data"]["status"] == "completed"

        # 驗證 N 次 Map + 1 次 Reduce
        assert fake_provider.call_count == n_chunks + 1
        final_delta_text = "".join(e["data"]["text"] for e in events if e["event"] == "delta")
        for idx in range(1, n_chunks + 1):
            assert f"[CHUNK_{idx}]" in final_delta_text

        usage_evt = next(e["data"] for e in events if e["event"] == "usage")
        assert usage_evt["calls"] == n_chunks + 1

        # 驗證 DB 記錄
        async with session_maker() as db:
            logs = (await db.execute(select(UsageLog))).scalars().all()
            assert len(logs) == n_chunks + 1

            att_row = await db.get(Attachment, att_id)
            assert att_row.message_id is not None

            msgs = (await db.execute(select(Message).where(Message.conversation_id == conv.id).order_by(Message.id.asc()))).scalars().all()
            assert len(msgs) == 2
            user_msg, asst_msg = msgs[0], msgs[1]
            # user 訊息不含任何 PDF 抽取全文
            assert "PAGE_1_SECRET_TEXT" not in json.dumps(user_msg.content_blocks, ensure_ascii=False)
            assert any(b.get("type") == "file" and b.get("attachment_id") == att_id for b in user_msg.content_blocks)
            assert asst_msg.status == "completed"
            assert len(asst_msg.metadata_["pdf_map_results"]) == n_chunks

        # 2. 多層 Reduce 測試：傳入較小 context_window 強制分組 Reduce，確認 6 塊皆出現在最終 Reduce 輸出
        multi_provider = FakeProvider()
        multi_engine = MapReduceEngine(llm_service=LLMService(fake_provider=multi_provider))
        fake_chunks = [
            {"index": i, "page_start": i, "page_end": i, "core_text": f"Chunk {i}", "text": f"Chunk {i}", "tokens": 50}
            for i in range(1, 7)
        ]
        with patch("app.services.map_reduce.AsyncSessionLocal", side_effect=session_maker):
            multi_events = []
            async for ev in multi_engine.execute(
                action_id="summary",
                strategy="map_reduce",
                chunks=fake_chunks,
                source_filename="multi.pdf",
                model_name="gemini-3.5-flash-lite",
                decrypted_key="mock-key",
                api_key_id=key.id,
                api_key_alias="MapReduceKey",
                api_key_billing="free",
                context_window=2000,  # reduce_budget = 1000 tokens，但每塊約 300 字元 -> 用較多塊或直接檢查
            ):
                multi_events.append(ev)
        # 若要保證觸發多層 Reduce，測試超過 1000 tokens 預算（20 塊 * ~70 tokens > 1000）
        multi_provider.reset()
        many_chunks = [
            {"index": i, "page_start": i, "page_end": i, "core_text": f"Chunk {i}", "text": f"Chunk {i}", "tokens": 50}
            for i in range(1, 25)
        ]
        with patch("app.services.map_reduce.AsyncSessionLocal", side_effect=session_maker):
            many_events = []
            async for ev in multi_engine.execute(
                action_id="summary",
                strategy="map_reduce",
                chunks=many_chunks,
                source_filename="many.pdf",
                model_name="gemini-3.5-flash-lite",
                decrypted_key="mock-key",
                api_key_id=key.id,
                api_key_alias="MapReduceKey",
                api_key_billing="free",
                context_window=2000,
            ):
                many_events.append(ev)

        reduce_starts = [e for e in many_events if e["event"] == "progress" and e["data"]["phase"] == "reduce" and e["data"]["status"] == "start"]
        assert len(reduce_starts) >= 2, "應觸發至少一層群組 Reduce 與最終 Reduce"
        final_res = next(e["data"] for e in many_events if e["event"] == "summary_result")
        assert final_res["status"] == "completed"
        for i in range(1, 25):
            assert f"[CHUNK_{i}]" in final_res["output_text"]
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_map_only_translate_streaming_and_zero_overlap_tp2_21(tmp_path, monkeypatch):
    """
    T-P2-21 (P2-17):
    翻譯 (map_only)：
    1. 重疊為 0
    2. 輸出順序與塊順序一致（[CHUNK_1] ... [CHUNK_N]）
    3. N 塊全數呼叫、無 Reduce 呼叫（總呼叫數 = N）
    4. 每塊完成即送出一次 delta 事件
    """
    engine, session_maker, storage_root = await _setup_env(tmp_path, monkeypatch)
    storage = StorageService(base_dir=storage_root)

    try:
        async with session_maker() as db:
            key = APIKey(
                alias="TranslateKey",
                provider="gemini",
                encrypted_key=get_crypto_service().encrypt("AIzaTranslate1234"),
                key_last4="1234",
                billing_mode="free",
            )
            conv = Conversation(title="翻譯串流測試")
            db.add_all([key, conv])
            await db.commit()
            await db.refresh(key)
            await db.refresh(conv)

            pdf_rel = storage.generate_pdf_relpath(conv.id)
            pdf_abs = storage.resolve_safe_path(pdf_rel)
            pdf_abs.parent.mkdir(parents=True, exist_ok=True)
            pdf_abs.write_bytes(b"%PDF-1.4 dummy")
            pages = [
                {"n": i + 1, "text": f"Section {i+1}: " + ("Translation test sentence in English. " * 14), "char_count": 530, "has_images": False}
                for i in range(3)
            ]
            await storage.write_json_sidecar(
                pdf_rel,
                {
                    "pages": pages,
                    "stats": {
                        "page_count": 3,
                        "char_count": 900,
                        "avg_chars_per_page": 300.0,
                        "low_text_pages": 0,
                        "is_scanned_suspected": False,
                        "scan_note": None,
                    },
                },
            )
            att = Attachment(
                conversation_id=conv.id,
                attachment_type="pdf",
                original_filename="en_paper.pdf",
                mime_type="application/pdf",
                file_size_bytes=1024,
                storage_relpath=pdf_rel,
                sha256="2" * 64,
            )
            db.add(att)
            await db.commit()
            await db.refresh(att)
            att_id = att.id

        fake_provider = FakeProvider()

        with patch("app.api.pdf_run.AsyncSessionLocal", side_effect=session_maker), \
             patch("app.services.map_reduce.AsyncSessionLocal", side_effect=session_maker), \
             patch("app.api.pdf_run.MapReduceEngine", side_effect=lambda: MapReduceEngine(llm_service=LLMService(fake_provider=fake_provider))):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                r_est = await client.post(
                    f"/api/attachments/{att_id}/estimate",
                    json={
                        "api_key_id": key.id,
                        "model": "gemini-3.5-flash-lite",
                        "action_id": "translate",
                        "params": {"target_language": "繁體中文"},
                        "chunk_target_tokens": 120,
                        "chunk_overlap_tokens": 50,  # 即使傳入 50，翻譯應強制重疊為 0
                    },
                )
                assert r_est.status_code == 200
                est = r_est.json()
                assert est["strategy"] == "map_only"
                assert est["calls"]["reduce"] == 0
                n_chunks = est["chunk_count"]
                assert n_chunks >= 3

                r_run = await client.post(
                    f"/api/conversations/{conv.id}/pdf-run",
                    json={
                        "attachment_id": att_id,
                        "api_key_id": key.id,
                        "model": "gemini-3.5-flash-lite",
                        "action_id": "translate",
                        "params": {"target_language": "繁體中文"},
                        "chunk_target_tokens": 120,
                        "chunk_overlap_tokens": 50,
                        "estimate_digest": est["estimate_digest"],
                    },
                )
                assert r_run.status_code == 200

        events = _parse_sse_events(r_run.text)
        deltas = [e["data"]["text"] for e in events if e["event"] == "delta"]
        reduce_events = [e for e in events if e["event"] == "progress" and e["data"]["phase"] == "reduce"]

        assert reduce_events == []
        assert fake_provider.call_count == n_chunks
        assert len(deltas) == n_chunks
        for idx, d in enumerate(deltas, start=1):
            assert f"[CHUNK_{idx}]" in d

        # 驗證各塊之間無重疊文字
        sent_user_msgs = [
            next(m["content"] for m in c["messages"] if m["role"] == "user")
            for c in fake_provider.calls
        ]
        assert "Section 1:" in sent_user_msgs[0]
        assert "Section 1:" not in sent_user_msgs[1]
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_mid_failure_429_stops_without_retry_and_preserves_metadata_tp2_13(tmp_path, monkeypatch):
    """
    T-P2-13 (P2-08 / #16 / D-009):
    FakeProvider 第 k 次呼叫回 429：
    1. 第 k 塊後不再呼叫（無自動重試）
    2. SSE error 含 phase/index 與 #16 全欄位
    3. SSE done {status: failed}
    4. assistant 訊息 status=failed，前 k-1 塊摘要保留於 metadata.pdf_map_results
    """
    engine, session_maker, storage_root = await _setup_env(tmp_path, monkeypatch)
    storage = StorageService(base_dir=storage_root)

    try:
        async with session_maker() as db:
            key = APIKey(
                alias="FailKey",
                provider="gemini",
                encrypted_key=get_crypto_service().encrypt("AIzaFailTestKey1234"),
                key_last4="1234",
                billing_mode="free",
            )
            conv = Conversation(title="中途失敗測試")
            db.add_all([key, conv])
            await db.commit()
            await db.refresh(key)
            await db.refresh(conv)

            pdf_rel = storage.generate_pdf_relpath(conv.id)
            pdf_abs = storage.resolve_safe_path(pdf_rel)
            pdf_abs.parent.mkdir(parents=True, exist_ok=True)
            pdf_abs.write_bytes(b"%PDF-1.4 dummy")
            pages = [
                {"n": i + 1, "text": f"ChunkFail {i+1}: " + ("內容測試段落資料分析。" * 15), "char_count": 200, "has_images": False}
                for i in range(4)
            ]
            await storage.write_json_sidecar(
                pdf_rel,
                {
                    "pages": pages,
                    "stats": {
                        "page_count": 4,
                        "char_count": 800,
                        "avg_chars_per_page": 200.0,
                        "low_text_pages": 0,
                        "is_scanned_suspected": False,
                        "scan_note": None,
                    },
                },
            )
            att = Attachment(
                conversation_id=conv.id,
                attachment_type="pdf",
                original_filename="fail_mid.pdf",
                mime_type="application/pdf",
                file_size_bytes=1024,
                storage_relpath=pdf_rel,
                sha256="3" * 64,
            )
            db.add(att)
            await db.commit()
            await db.refresh(att)
            att_id = att.id

        fake_provider = FakeProvider()
        fake_provider.set_fail_on_call(3, status_code=429, error_code="RATE_LIMITED", retry_after=25)

        with patch("app.api.pdf_run.AsyncSessionLocal", side_effect=session_maker), \
             patch("app.services.map_reduce.AsyncSessionLocal", side_effect=session_maker), \
             patch("app.api.pdf_run.MapReduceEngine", side_effect=lambda: MapReduceEngine(llm_service=LLMService(fake_provider=fake_provider))):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                r_est = await client.post(
                    f"/api/attachments/{att_id}/estimate",
                    json={
                        "api_key_id": key.id,
                        "model": "gemini-3.5-flash-lite",
                        "action_id": "summary",
                        "chunk_target_tokens": 120,
                        "chunk_overlap_tokens": 15,
                    },
                )
                est = r_est.json()
                assert est["chunk_count"] >= 4

                r_run = await client.post(
                    f"/api/conversations/{conv.id}/pdf-run",
                    json={
                        "attachment_id": att_id,
                        "api_key_id": key.id,
                        "model": "gemini-3.5-flash-lite",
                        "action_id": "summary",
                        "chunk_target_tokens": 120,
                        "chunk_overlap_tokens": 15,
                        "estimate_digest": est["estimate_digest"],
                    },
                )
                assert r_run.status_code == 200

        # 第 3 塊失敗即停，共呼叫 3 次（無重試、無第 4 塊與 Reduce）
        assert fake_provider.call_count == 3

        events = _parse_sse_events(r_run.text)
        err_evt = next(e["data"]["error"] for e in events if e["event"] == "error")
        assert err_evt["code"] == "RATE_LIMITED"
        assert err_evt["http_status"] == 429
        assert err_evt["provider"] == "gemini"
        assert err_evt["model"] == "gemini-3.5-flash-lite"
        assert err_evt["retry_after_seconds"] == 25
        assert err_evt["phase"] == "map"
        assert err_evt["index"] == 3
        assert "upstream_message" in err_evt
        assert "suspected_windows" in err_evt
        assert events[-1]["event"] == "done"
        assert events[-1]["data"]["status"] == "failed"

        async with session_maker() as db:
            msgs = (await db.execute(select(Message).where(Message.conversation_id == conv.id).order_by(Message.id.asc()))).scalars().all()
            asst_msg = msgs[-1]
            assert asst_msg.status == "failed"
            assert len(asst_msg.metadata_["pdf_map_results"]) == 2
            assert asst_msg.metadata_["error"]["code"] == "RATE_LIMITED"
            logs = (await db.execute(select(UsageLog).order_by(UsageLog.id.asc()))).scalars().all()
            assert len(logs) == 3
            assert logs[-1].status == "failed"
            assert logs[-1].http_status == 429
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_disconnect_cancels_upstream_and_records_aborted_tp2_14(tmp_path, monkeypatch):
    """
    T-P2-14 (#5):
    慢速 Mock，於 Map 第 3 塊進行中斷線：
    1. 當前上游呼叫收到取消／進入 finally
    2. 之後不再有任何呼叫（假設共 5 塊，絕不執行第 4, 5 塊與 Reduce）
    3. assistant 訊息 status=aborted
    4. 用量 is_estimated=True
    """
    engine, session_maker, storage_root = await _setup_env(tmp_path, monkeypatch)
    storage = StorageService(base_dir=storage_root)

    try:
        async with session_maker() as db:
            key = APIKey(
                alias="AbortKey",
                provider="gemini",
                encrypted_key=get_crypto_service().encrypt("AIzaAbortKey1234"),
                key_last4="1234",
                billing_mode="free",
            )
            conv = Conversation(title="斷線取消測試")
            db.add_all([key, conv])
            await db.commit()
            await db.refresh(key)
            await db.refresh(conv)

            pdf_rel = storage.generate_pdf_relpath(conv.id)
            pdf_abs = storage.resolve_safe_path(pdf_rel)
            pdf_abs.parent.mkdir(parents=True, exist_ok=True)
            pdf_abs.write_bytes(b"%PDF-1.4 dummy")
            pages = [
                {"n": i + 1, "text": f"AbortPage {i+1}: " + ("分段測試資料內容。" * 14), "char_count": 160, "has_images": False}
                for i in range(5)
            ]
            await storage.write_json_sidecar(
                pdf_rel,
                {
                    "pages": pages,
                    "stats": {
                        "page_count": 5,
                        "char_count": 800,
                        "avg_chars_per_page": 160.0,
                        "low_text_pages": 0,
                        "is_scanned_suspected": False,
                        "scan_note": None,
                    },
                },
            )
            att = Attachment(
                conversation_id=conv.id,
                attachment_type="pdf",
                original_filename="abort_test.pdf",
                mime_type="application/pdf",
                file_size_bytes=1024,
                storage_relpath=pdf_rel,
                sha256="4" * 64,
            )
            db.add(att)
            await db.commit()
            await db.refresh(att)
            att_id = att.id

        fake_provider = FakeProvider()
        fake_provider.configure_call_behavior(3, scenario="slow", chunk_delay=0.05)

        disconnected = {"flag": False}

        async def _fake_is_disconnected(self):
            # 第 3 塊啟動並已送出部分 chunk 後回傳 True
            return disconnected["flag"]

        orig_acompletion = fake_provider.acompletion

        async def tracked_acompletion(*args, **kwargs):
            gen = orig_acompletion(*args, **kwargs)
            call_no = fake_provider.call_count + 1
            chunk_idx = 0
            try:
                async for ch in gen:
                    chunk_idx += 1
                    if call_no == 3 and chunk_idx >= 2:
                        disconnected["flag"] = True
                    yield ch
            finally:
                await gen.aclose()

        with patch("app.api.pdf_run.AsyncSessionLocal", side_effect=session_maker), \
             patch("app.services.map_reduce.AsyncSessionLocal", side_effect=session_maker), \
             patch("starlette.requests.Request.is_disconnected", new=_fake_is_disconnected), \
             patch.object(fake_provider, "acompletion", side_effect=tracked_acompletion), \
             patch("app.api.pdf_run.MapReduceEngine", side_effect=lambda: MapReduceEngine(llm_service=LLMService(fake_provider=fake_provider))):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                r_est = await client.post(
                    f"/api/attachments/{att_id}/estimate",
                    json={
                        "api_key_id": key.id,
                        "model": "gemini-3.5-flash-lite",
                        "action_id": "summary",
                        "chunk_target_tokens": 100,
                        "chunk_overlap_tokens": 10,
                    },
                )
                est = r_est.json()
                assert est["chunk_count"] >= 5

                r_run = await client.post(
                    f"/api/conversations/{conv.id}/pdf-run",
                    json={
                        "attachment_id": att_id,
                        "api_key_id": key.id,
                        "model": "gemini-3.5-flash-lite",
                        "action_id": "summary",
                        "chunk_target_tokens": 100,
                        "chunk_overlap_tokens": 10,
                        "estimate_digest": est["estimate_digest"],
                    },
                )
                assert r_run.status_code == 200

        # 第 3 塊中斷後不再發出第 4, 5 塊呼叫
        assert fake_provider.call_count == 3

        async with session_maker() as db:
            msgs = (await db.execute(select(Message).where(Message.conversation_id == conv.id).order_by(Message.id.asc()))).scalars().all()
            asst_msg = msgs[-1]
            assert asst_msg.status == "aborted"
            assert asst_msg.usage["is_estimated"] is True
            assert len(asst_msg.metadata_["pdf_map_results"]) == 2
            logs = (await db.execute(select(UsageLog).order_by(UsageLog.id.asc()))).scalars().all()
            assert len(logs) == 3
            assert logs[-1].status == "aborted"
            assert logs[-1].is_estimated is True
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


def test_static_compliance_phase2_rules_1_to_25_tp2_18():
    """
    T-P2-18 (硬性規範 #1 ~ #25 靜態檢核):
    1. backend/app 無 os.environ 傳遞 API Key、無同步 litellm.completion() 呼叫
    2. backend/app 與 frontend/src 無寫死 rpm/tpm/rpd 或舊版單價常數
    3. 服務預設綁定 127.0.0.1（無 0.0.0.0）
    4. llm.py 明確設定 num_retries=0
    5. storage/ 與 .env 列於 .gitignore
    """
    repo_root = Path(__file__).resolve().parents[3]
    platform_dir = repo_root / "AI_platform"
    be_app = platform_dir / "backend" / "app"
    fe_src = platform_dir / "frontend" / "src"

    sync_completion_re = re.compile(r"\blitellm\.completion\s*\(")
    env_key_re = re.compile(r'os\.environ\[["\'](?:GEMINI|OPENAI|ANTHROPIC|API)_.*KEY["\']\]')
    hardcoded_rate_re = re.compile(r'["\'](?:rpm|tpm|rpd)["\']\s*:\s*\d+')

    for py_file in be_app.rglob("*.py"):
        src = py_file.read_text(encoding="utf-8")
        assert not sync_completion_re.search(src), f"禁止同步 completion(): {py_file}"
        assert not env_key_re.search(src), f"禁止 os.environ 傳遞 API Key: {py_file}"
        assert not hardcoded_rate_re.search(src), f"禁止寫死 Rate Limit 數字: {py_file}"
        assert "0.0.0.0" not in src, f"禁止預設綁定 0.0.0.0: {py_file}"

    for fe_file in fe_src.rglob("*"):
        if fe_file.suffix not in {".ts", ".vue"}:
            continue
        if "__tests__" in fe_file.parts or fe_file.name.endswith(".spec.ts"):
            continue
        src = fe_file.read_text(encoding="utf-8")
        assert not hardcoded_rate_re.search(src), f"禁止前端寫死 Rate Limit 數字: {fe_file}"

    llm_src = (be_app / "services" / "llm.py").read_text(encoding="utf-8")
    assert '"num_retries": 0' in llm_src

    gitignore = (repo_root / ".gitignore").read_text(encoding="utf-8")
    assert ".env" in gitignore
    assert "storage/" in gitignore
