"""
D-055：2026-12-06 全系統掃描的修正（只用 Mock，不連外）

T-55-01 active_turns：登記／釋放／串流中／收尾後解除；開始前的登記超過保留時間就失效
T-55-02 /chat 在對話已有進行中的回答時回 409 CONVERSATION_BUSY，不建訊息、不呼叫模型；
        資料庫裡卡在 streaming 的舊回覆不再擋住對話
T-55-03 /chat 在開始串流前就失敗（額度預檢擋下）時釋放登記，下一次送出不會被當成忙碌
T-55-04 整理搜尋關鍵字：已有完整一行或內容過長就提早停止（rewrite_output_complete）
T-55-05 錯誤分類：「429」要是獨立數字、有 HTTP 狀態碼時不看文字；單獨的 api_key 字樣不算金鑰錯誤
T-55-06 遮罩 OpenAI 相容服務的 sk-... 金鑰
T-55-07 Host 標頭不是本機名稱時回 400（防 DNS rebinding）
T-55-08 對話模式：PATCH mode_id 可設定、可清成 null、不存在的模式回 404；送出時使用對話的 System Prompt
T-55-09 模型寫了 <think> 卻沒有結束標籤、也沒有正文時，那段文字當成答案存（不留空白回答）
T-55-10 Live 串流提早結束時明確關閉上游回應（aclose），不讓自架伺服器在背景繼續生成
T-55-11 /pdf-run 串流中途發生未預期錯誤時送出 error 與 done(failed)，資料庫寫 failed、對話解除忙碌
"""

import json
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import patch

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.api.chat import classify_chat_error, rewrite_output_complete
from app.core.config import settings
from app.core.crypto import CryptoService, get_crypto_service
from app.core.database import Base, get_db
from app.main import app
from app.models.api_keys import APIKey
from app.models.attachments import Attachment
from app.models.chat_modes import ChatMode
from app.models.conversations import Conversation
from app.models.messages import Message
from app.services import active_turns
from app.services.llm import LLMService
from app.services.storage import StorageService
from app.services.stream_finalizer import wait_running_finalizers

MODEL = "gemini-3.5-flash-lite"


def _events(raw_text: str) -> List[Dict[str, Any]]:
    out = []
    for block in raw_text.replace("\r\n", "\n").split("\n\n"):
        name, data = "message", []
        for line in block.splitlines():
            if line.startswith("event:"):
                name = line[6:].strip()
            elif line.startswith("data:"):
                data.append(line[5:].strip())
        if data:
            out.append({"event": name, "data": json.loads("\n".join(data))})
    return out


async def _setup(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(settings, "STORAGE_DIR", str(tmp_path / "storage"))
    db_file = tmp_path / "scan_fixes.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file.as_posix()}", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_maker = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async def override_get_db():
        async with session_maker() as s:
            yield s

    app.dependency_overrides[get_db] = override_get_db
    async with session_maker() as db:
        key = APIKey(
            alias="Gemini-掃描修正",
            provider="gemini",
            encrypted_key=get_crypto_service().encrypt("AIzaScanFixTestKey123456"),
            key_last4="3456",
            billing_mode="free",
        )
        conv = Conversation(title="掃描修正測試")
        db.add_all([key, conv])
        await db.commit()
        await db.refresh(key)
        await db.refresh(conv)
        return engine, session_maker, conv.id, key.id


async def _rows(session_maker, conv_id) -> List[Message]:
    async with session_maker() as db:
        return list(
            (await db.execute(select(Message).where(Message.conversation_id == conv_id).order_by(Message.id))).scalars().all()
        )


def _chat_body(key_id: int, text: str = "你好") -> Dict[str, Any]:
    return {"content_blocks": [{"type": "text", "text": text}], "api_key_id": key_id, "model": MODEL}


def test_active_turns_registry_t55_01(monkeypatch):
    assert active_turns.claim(1) is True
    assert active_turns.is_conversation_busy(1)
    assert active_turns.claim(1) is False  # 同一對話不能同時開始兩輪
    assert active_turns.claim(2) is True  # 其他對話不受影響
    active_turns.release(2)

    active_turns.mark_streaming(1, 101)
    assert active_turns.is_message_active(101)
    assert active_turns.is_conversation_busy(1)
    active_turns.mark_finished(101)
    assert not active_turns.is_conversation_busy(1)

    # 開始前的登記超過保留時間就失效（串流產生器沒開始時不會永遠擋住）
    now = [1000.0]
    monkeypatch.setattr(active_turns.time, "monotonic", lambda: now[0])
    assert active_turns.claim(3) is True
    now[0] += active_turns.PENDING_TTL_SECONDS + 1
    assert not active_turns.is_conversation_busy(3)
    assert active_turns.claim(3) is True


@pytest.mark.asyncio
async def test_chat_busy_and_stale_streaming_row_t55_02(tmp_path, monkeypatch):
    engine, session_maker, conv_id, key_id = await _setup(tmp_path, monkeypatch)
    calls: List[Any] = []

    async def spy_stream(self, model_name, messages, decrypted_api_key, base_url=None, scenario="normal", **kwargs):
        calls.append(messages)
        yield {"choices": [{"delta": {"content": "好的"}}], "usage": {"prompt_tokens": 3, "completion_tokens": 1}}

    try:
        with patch("app.api.chat.AsyncSessionLocal", side_effect=session_maker), \
             patch.object(LLMService, "stream_chat", new=spy_stream):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                active_turns.mark_streaming(conv_id, 999999)
                r = await client.post(f"/api/conversations/{conv_id}/chat", json=_chat_body(key_id))
                assert r.status_code == 409
                assert r.json()["detail"]["error"]["code"] == "CONVERSATION_BUSY"
                assert calls == []
                assert await _rows(session_maker, conv_id) == []
                active_turns.mark_finished(999999)

                # 資料庫裡卡在 streaming 的舊回覆（例如串流沒開始就斷線）不再擋住
                async with session_maker() as db:
                    db.add(Message(conversation_id=conv_id, role="user", status="completed",
                                   content_blocks=[{"type": "text", "text": "舊問題"}]))
                    await db.flush()
                    db.add(Message(conversation_id=conv_id, role="assistant", status="streaming",
                                   content_blocks=[{"type": "text", "text": "半截"}]))
                    await db.commit()
                r2 = await client.post(f"/api/conversations/{conv_id}/chat", json=_chat_body(key_id))
                assert r2.status_code == 200, r2.text
                assert 'event: done\ndata: {"status": "completed"}' in r2.text
            await wait_running_finalizers()
        assert len(calls) == 1
        assert not active_turns.is_conversation_busy(conv_id)
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_chat_releases_claim_when_checks_fail_t55_03(tmp_path, monkeypatch):
    engine, session_maker, conv_id, key_id = await _setup(tmp_path, monkeypatch)

    async def quick_stream(self, model_name, messages, decrypted_api_key, base_url=None, scenario="normal", **kwargs):
        yield {"choices": [{"delta": {"content": "回答"}}]}

    async def blocked_quota(*args, **kwargs):
        return {"blocked": True, "code": "QUOTA_HARD_LIMIT", "http_status": 403, "message": "已達硬上限"}

    try:
        with patch("app.api.chat.AsyncSessionLocal", side_effect=session_maker), \
             patch.object(LLMService, "stream_chat", new=quick_stream):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                with patch("app.api.chat.check_projected_quota", new=blocked_quota):
                    r_bad = await client.post(f"/api/conversations/{conv_id}/chat", json=_chat_body(key_id))
                assert r_bad.status_code == 403
                assert r_bad.json()["detail"]["error"]["code"] == "QUOTA_HARD_LIMIT"
                assert not active_turns.is_conversation_busy(conv_id)
                assert await _rows(session_maker, conv_id) == []
                r_ok = await client.post(f"/api/conversations/{conv_id}/chat", json=_chat_body(key_id))
                assert r_ok.status_code == 200, r_ok.text
            await wait_running_finalizers()
        assert not active_turns.is_conversation_busy(conv_id)
        assert [m.status for m in await _rows(session_maker, conv_id)] == ["completed", "completed"]  # 問題＋回答
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


def test_rewrite_output_complete_t55_04():
    assert rewrite_output_complete("") is False
    assert rewrite_output_complete("台北 今天 天氣") is False  # 還沒換行：可能還沒寫完
    assert rewrite_output_complete("台北 今天 天氣\n") is True
    assert rewrite_output_complete("台北 今天 天氣\n以下是說明") is True
    assert rewrite_output_complete("<think>\n先想一下\n") is False  # 思考區還沒結束
    assert rewrite_output_complete("<think>想</think>\n台北 天氣\n") is True
    assert rewrite_output_complete("字" * 4001) is True  # 太長就停


def test_error_classification_t55_05():
    # 有 HTTP 狀態碼時不看文字裡的「429」
    e1 = Exception("Context has 14290 tokens, which exceeds the limit")
    setattr(e1, "status_code", 400)
    assert classify_chat_error(e1, model_name=MODEL, api_key_alias="K")["code"] != "RATE_LIMITED"
    # 沒有狀態碼時，獨立的 429 才算
    assert classify_chat_error(Exception("Error code: 429 Too Many Requests"), model_name=MODEL, api_key_alias="K")["code"] == "RATE_LIMITED"
    assert classify_chat_error(Exception("prompt used 14290 tokens"), model_name=MODEL, api_key_alias="K")["code"] != "RATE_LIMITED"

    # LiteLLM 的 RateLimitError（類別名稱沒有底線）也要認得
    class RateLimitError(Exception):
        pass

    assert classify_chat_error(RateLimitError("slow down"), model_name=MODEL, api_key_alias="K")["code"] == "RATE_LIMITED"

    # 單獨出現 api_key 字樣不算金鑰錯誤；invalid／missing api key 才算
    assert classify_chat_error(Exception("unexpected field api_key_id in body"), model_name=MODEL, api_key_alias="K")["code"] != "AUTH_FAILED"
    assert classify_chat_error(Exception("API_KEY_INVALID: API key not valid"), model_name=MODEL, api_key_alias="K")["code"] == "AUTH_FAILED"
    assert classify_chat_error(Exception("Missing API key"), model_name=MODEL, api_key_alias="K")["code"] == "AUTH_FAILED"


def test_mask_openai_style_keys_t55_06():
    text = "Incorrect API key provided: sk-proj-AbCdEfGhIjKlMnOpQrStUvWxYz012345 and sk-ant-api03-AbCdEfGhIjKlMnOpQrStUv"
    masked = CryptoService.mask_secrets_in_text(text)
    assert "AbCdEfGhIjKlMnOpQrStUvWxYz012345" not in masked
    assert "sk-[MASKED]" in masked
    assert "sk-ant-[MASKED]" in masked
    assert "AbCdEfGhIjKlMnOpQrStUv" not in masked


@pytest.mark.asyncio
async def test_trusted_host_blocks_foreign_host_t55_07():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://evil.example") as client:
        r = await client.get("/api/health")
        assert r.status_code == 400
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1:8000") as client:
        r = await client.get("/api/health")
        assert r.status_code == 200


@pytest.mark.asyncio
async def test_conversation_mode_and_system_prompt_t55_08(tmp_path, monkeypatch):
    engine, session_maker, conv_id, key_id = await _setup(tmp_path, monkeypatch)
    sent: List[List[Dict[str, Any]]] = []

    async def spy_stream(self, model_name, messages, decrypted_api_key, base_url=None, scenario="normal", **kwargs):
        sent.append(messages)
        yield {"choices": [{"delta": {"content": "好"}}]}

    try:
        async with session_maker() as db:
            mode = ChatMode(name="海盜", mode_type="custom", system_prompt="你是一位說話像海盜的助理。")
            db.add(mode)
            await db.commit()
            await db.refresh(mode)
            mode_id = mode.id

        with patch("app.api.chat.AsyncSessionLocal", side_effect=session_maker), \
             patch.object(LLMService, "stream_chat", new=spy_stream):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                r = await client.patch(f"/api/conversations/{conv_id}", json={"mode_id": 99999})
                assert r.status_code == 404
                r = await client.post("/api/conversations", json={"title": "x", "mode_id": 99999})
                assert r.status_code == 404

                r = await client.patch(f"/api/conversations/{conv_id}", json={"mode_id": mode_id})
                assert r.status_code == 200 and r.json()["mode_id"] == mode_id
                r = await client.post(f"/api/conversations/{conv_id}/chat", json=_chat_body(key_id))
                assert r.status_code == 200, r.text
                await wait_running_finalizers()

                # 只改標題不會清掉模式
                r = await client.patch(f"/api/conversations/{conv_id}", json={"title": "新標題"})
                assert r.json()["mode_id"] == mode_id
                # 明確送 null：改回不使用模式
                r = await client.patch(f"/api/conversations/{conv_id}", json={"mode_id": None})
                assert r.status_code == 200 and r.json()["mode_id"] is None
                r = await client.post(f"/api/conversations/{conv_id}/chat", json=_chat_body(key_id, "再一次"))
                assert r.status_code == 200, r.text
                await wait_running_finalizers()

                r = await client.post("/api/conversations", json={"title": "帶模式", "mode_id": mode_id})
                assert r.status_code == 201 and r.json()["mode_id"] == mode_id

        assert len(sent) == 2
        first_system = [m for m in sent[0] if m.get("role") == "system"]
        assert first_system and "海盜" in str(first_system[0].get("content"))
        assert not any("海盜" in str(m.get("content")) for m in sent[1] if m.get("role") == "system")
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_unclosed_think_becomes_answer_t55_09(tmp_path, monkeypatch):
    engine, session_maker, conv_id, key_id = await _setup(tmp_path, monkeypatch)

    async def unclosed_stream(self, model_name, messages, decrypted_api_key, base_url=None, scenario="normal", **kwargs):
        yield {"choices": [{"delta": {"content": "<think>\n"}}]}
        yield {"choices": [{"delta": {"content": "這其實是答案"}}]}

    try:
        with patch("app.api.chat.AsyncSessionLocal", side_effect=session_maker), \
             patch.object(LLMService, "stream_chat", new=unclosed_stream):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                r = await client.post(f"/api/conversations/{conv_id}/chat", json=_chat_body(key_id))
                assert r.status_code == 200, r.text
            await wait_running_finalizers()
        deltas = "".join(e["data"]["text"] for e in _events(r.text) if e["event"] == "delta")
        assert "這其實是答案" in deltas
        asst = [m for m in await _rows(session_maker, conv_id) if m.role == "assistant"][0]
        assert asst.status == "completed"
        assert asst.content_blocks == [{"type": "text", "text": "這其實是答案"}]
        assert "reasoning" not in (asst.metadata_ or {})
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_live_stream_closes_upstream_response_t55_10(monkeypatch):
    import litellm

    closed: List[bool] = []

    class FakeResponse:
        def __init__(self):
            self._chunks = [{"choices": [{"delta": {"content": "一"}}]}, {"choices": [{"delta": {"content": "二"}}]}]

        def __aiter__(self):
            return self

        async def __anext__(self):
            if not self._chunks:
                raise StopAsyncIteration
            return self._chunks.pop(0)

        async def aclose(self):
            closed.append(True)

    async def fake_acompletion(**kwargs):
        return FakeResponse()

    monkeypatch.setattr(settings, "LLM_MODE", "live")
    monkeypatch.setattr(litellm, "acompletion", fake_acompletion)
    gen = LLMService().stream_chat(
        model_name="local-model",
        messages=[{"role": "user", "content": "hi"}],
        decrypted_api_key="local-no-key",
        base_url="http://127.0.0.1:1234/v1",
    )
    first = await gen.__anext__()
    assert first["choices"][0]["delta"]["content"] == "一"
    await gen.aclose()  # 停止生成：提早關閉
    assert closed == [True]


@pytest.mark.asyncio
async def test_pdf_run_unexpected_error_sends_done_t55_11(tmp_path, monkeypatch):
    engine, session_maker, conv_id, key_id = await _setup(tmp_path, monkeypatch)
    storage = StorageService(base_dir=Path(settings.STORAGE_DIR))

    class BrokenEngine:
        last_map_results: List[Any] = []
        last_usage: Dict[str, Any] = {}

        async def execute(self, **kwargs):
            yield {"event": "progress", "data": {"phase": "map", "status": "start", "index": 1, "total": 1}}
            raise RuntimeError("engine exploded")

    try:
        async with session_maker() as db:
            pdf_rel = storage.generate_pdf_relpath(conv_id)
            pdf_abs = storage.resolve_safe_path(pdf_rel)
            pdf_abs.parent.mkdir(parents=True, exist_ok=True)
            pdf_abs.write_bytes(b"%PDF-1.4 dummy")
            pages = [
                {"n": 1, "text": "Section 1: " + ("A short test sentence. " * 10), "char_count": 240, "has_images": False}
            ]
            await storage.write_json_sidecar(
                pdf_rel,
                {
                    "pages": pages,
                    "stats": {
                        "page_count": 1,
                        "char_count": 240,
                        "avg_chars_per_page": 240.0,
                        "low_text_pages": 0,
                        "is_scanned_suspected": False,
                        "scan_note": None,
                    },
                },
            )
            att = Attachment(
                conversation_id=conv_id,
                attachment_type="pdf",
                original_filename="broken.pdf",
                mime_type="application/pdf",
                file_size_bytes=1024,
                storage_relpath=pdf_rel,
                sha256="5" * 64,
            )
            db.add(att)
            await db.commit()
            await db.refresh(att)
            att_id = att.id

        with patch("app.api.pdf_run.AsyncSessionLocal", side_effect=session_maker), \
             patch("app.api.pdf_run.MapReduceEngine", side_effect=lambda: BrokenEngine()):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                est_body = {"api_key_id": key_id, "model": MODEL, "action_id": "summary", "chunk_target_tokens": 400}
                r_est = await client.post(f"/api/attachments/{att_id}/estimate", json=est_body)
                assert r_est.status_code == 200, r_est.text
                r_run = await client.post(
                    f"/api/conversations/{conv_id}/pdf-run",
                    json={"attachment_id": att_id, **est_body, "estimate_digest": r_est.json()["estimate_digest"]},
                )
                assert r_run.status_code == 200, r_run.text
            await wait_running_finalizers()

        events = _events(r_run.text)
        names = [e["event"] for e in events]
        assert "error" in names
        assert events[-1] == {"event": "done", "data": {"status": "failed"}}
        err = next(e for e in events if e["event"] == "error")["data"]["error"]
        assert err["code"] == "SERVER_ERROR"
        asst = [m for m in await _rows(session_maker, conv_id) if m.role == "assistant"][0]
        assert asst.status == "failed"
        assert not active_turns.is_conversation_busy(conv_id)
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()
