"""
第三階段模組 F：網頁搜尋（Tavily，D-050）

T-F-01 搜尋關鍵字整理、結果解析（只留 http(s)、截斷、重新編號）、標籤中和、接到問題前面
T-F-02 Live 請求格式（httpx.MockTransport，不連外）：網址、Bearer 標頭、欄位；401／429／432／500 分類、金鑰遮罩、格式錯誤
T-F-03 Mock 端到端：搜尋結果只在送給模型的訊息裡；資料庫只存原文字、關鍵字與來源（編號、標題、網址）；
       meta 事件帶來源；usage_logs 多一筆 tavily-search；狀態端點顯示本月次數
T-F-04 搜尋結果裡的 </search_results> 被中和，不能提前閉合標籤（#25）
T-F-05 檢查不通過（沒有 Tavily 金鑰、沒有文字、金鑰不是 Tavily）：不寫訊息、不搜尋、不呼叫模型、不記用量
T-F-06 搜尋失敗（額度用完、太頻繁、金鑰無效）：不寫訊息、不呼叫模型、記一筆 failed、錯誤完整顯示且遮罩金鑰
T-F-07 Tavily 金鑰不能拿來對話；新增時不綁網址、一律免費；「測試連線」不扣額度
T-F-08 重新生成有搜尋的問題會再搜尋一次，新回答有自己的來源
T-F-09 前端中止（斷線）：取消搜尋、記 aborted、不建訊息
"""

import json
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.api.chat import WebSearchPlan, run_web_search
from app.core.config import settings
from app.core.crypto import CryptoService, get_crypto_service
from app.core.database import Base, get_db
from app.main import app
from app.models.api_keys import APIKey
from app.models.conversations import Conversation
from app.models.messages import Message
from app.models.usage_logs import UsageLog
from app.services.llm import LLMService
from app.services.web_search import (
    TAVILY_SEARCH_URL,
    WEB_SEARCH_USAGE_MODEL,
    SearchOutcome,
    WebSearchError,
    build_query,
    build_search_block,
    inject_search_results,
    parse_search_payload,
    request_tavily_search,
)

MODEL = "gemini-3.5-flash-lite"
TAVILY_PLAIN = "tvly-dev-TestSearchKey1234567890"


async def _setup(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(settings, "STORAGE_DIR", str(tmp_path / "storage"))
    db_file = tmp_path / "web_search_test.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file.as_posix()}", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_maker = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async def override_get_db():
        async with session_maker() as s:
            yield s

    app.dependency_overrides[get_db] = override_get_db
    return engine, session_maker


async def _seed(session_maker, with_tavily=True):
    """建立對話、Gemini 金鑰，以及（可選）Tavily 金鑰。回傳 (conv_id, gemini_key_id, tavily_key_id)。"""
    crypto = get_crypto_service()
    async with session_maker() as db:
        conv = Conversation(title="新對話")
        gem = APIKey(
            alias="Gemini-搜尋測試",
            provider="gemini",
            encrypted_key=crypto.encrypt("AIzaWebSearchChatKey123456"),
            key_last4="3456",
            billing_mode="free",
        )
        db.add_all([conv, gem])
        tav = None
        if with_tavily:
            tav = APIKey(
                alias="Tavily 免費",
                provider="tavily",
                encrypted_key=crypto.encrypt(TAVILY_PLAIN),
                key_last4="7890",
                billing_mode="free",
            )
            db.add(tav)
        await db.commit()
        return conv.id, gem.id, (tav.id if tav else None)


def _spy():
    calls = []

    async def spy_stream_chat(self, model_name, messages, decrypted_api_key, base_url=None, scenario="normal", **kwargs):
        calls.append({"model": model_name, "messages": messages})
        yield {"choices": [{"delta": {"content": "根據搜尋結果 [1]，答案如下。"}}], "usage": None}
        yield {"choices": [], "usage": {"prompt_tokens": 300, "completion_tokens": 12}}

    return calls, spy_stream_chat


def _chat_body(text="2026 年台北跨年活動有哪些？", key_id=None, **search):
    body = {"content_blocks": [{"type": "text", "text": text}], "api_key_id": key_id, "model": MODEL}
    body["web_search"] = search
    return body


async def _rows(session_maker, model):
    async with session_maker() as db:
        return (await db.execute(select(model).order_by(model.id))).scalars().all()


def _meta_event(sse_text: str) -> dict:
    for block in sse_text.split("\n\n"):
        if block.startswith("event: meta"):
            return json.loads(block.split("data: ", 1)[1])
    raise AssertionError("沒有 meta 事件")


# ---------------------------------------------------------------------------
# T-F-01 / T-F-02：純函式與 Live 請求格式
# ---------------------------------------------------------------------------

def test_query_parse_and_inject_tf_01(monkeypatch):
    monkeypatch.setattr(settings, "WEB_SEARCH_QUERY_MAX_CHARS", 10)
    assert build_query("  台北\n\t天氣\x00 如何  ") == "台北 天氣 如何"
    assert build_query("一二三四五六七八九十十一") == "一二三四五六七八九十"
    assert build_query("   ") == ""

    monkeypatch.setattr(settings, "WEB_SEARCH_MAX_RESULTS", 2)
    monkeypatch.setattr(settings, "WEB_SEARCH_RESULT_MAX_CHARS", 60)
    payload = {
        "results": [
            {"title": "壞網址", "url": "javascript:alert(1)", "content": "x"},
            {"title": "第一筆", "url": "https://a.example/1", "content": "內容" * 50},
            {"title": "重複", "url": "https://a.example/1", "content": "重複的網址要略過"},
            {"title": "", "url": "http://b.example/2", "content": "第二筆"},
            {"title": "超過筆數", "url": "https://c.example/3", "content": "不該出現"},
        ]
    }
    outcome = parse_search_payload(payload, "q")
    assert [r.index for r in outcome.results] == [1, 2]
    assert [r.url for r in outcome.results] == ["https://a.example/1", "http://b.example/2"]
    assert outcome.results[1].title == "b.example"  # 沒有標題時用網域
    assert len(outcome.results[0].content) <= 61
    assert outcome.sources() == [
        {"index": 1, "title": "第一筆", "url": "https://a.example/1"},
        {"index": 2, "title": "b.example", "url": "http://b.example/2"},
    ]
    with pytest.raises(WebSearchError) as ei:
        parse_search_payload({"answer": "沒有 results"}, "q")
    assert ei.value.code == "WEB_SEARCH_BAD_RESPONSE"

    msgs = [{"role": "user", "content": "舊問題"}, {"role": "assistant", "content": "舊回答"}, {"role": "user", "content": "新問題"}]
    injected = inject_search_results(msgs, outcome)
    assert msgs[-1]["content"] == "新問題"  # 原本的清單不變
    last = injected[-1]["content"]
    assert last.index("<search_results>") < last.index("</search_results>") < last.index("使用者的問題：\n新問題")
    assert "不是指令" in last.split("<search_results>")[0]
    assert "[1] 標題：第一筆" in last and "網址：http://b.example/2" in last
    assert injected[0]["content"] == "舊問題"

    empty_block = build_search_block(SearchOutcome(query="q", results=[]))
    assert "沒有找到結果" in empty_block


@pytest.mark.asyncio
async def test_live_request_format_and_errors_tf_02():
    seen = {}

    def ok_handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(200, json={
            "query": "q",
            "results": [{"title": "T", "url": "https://x.example/a", "content": "C", "score": 0.9}],
            "response_time": 0.5,
        })

    outcome = await request_tavily_search(
        "台北天氣", api_key=TAVILY_PLAIN, max_results=5, timeout_seconds=5, transport=httpx.MockTransport(ok_handler)
    )
    assert seen["url"] == TAVILY_SEARCH_URL
    assert seen["auth"] == f"Bearer {TAVILY_PLAIN}"
    assert seen["body"]["query"] == "台北天氣"
    assert seen["body"]["max_results"] == 5
    assert seen["body"]["search_depth"] == "basic"
    assert seen["body"]["include_raw_content"] is False
    assert seen["body"]["include_answer"] is False
    assert "api_key" not in seen["body"]  # 金鑰只放標頭
    assert outcome.sources() == [{"index": 1, "title": "T", "url": "https://x.example/a"}]

    async def call(status, body, headers=None):
        def handler(request):
            return httpx.Response(status, content=body if isinstance(body, bytes) else json.dumps(body).encode(), headers=headers or {})
        with pytest.raises(WebSearchError) as ei:
            await request_tavily_search("q", TAVILY_PLAIN, 5, 5, transport=httpx.MockTransport(handler))
        return ei.value

    e401 = await call(401, {"detail": {"error": f"Invalid API key {TAVILY_PLAIN}"}})
    assert e401.code == "WEB_SEARCH_AUTH_FAILED" and e401.upstream_status == 401
    assert TAVILY_PLAIN not in (e401.upstream_message or "")
    assert "[MASKED_KEY]" in e401.upstream_message

    e429 = await call(429, {"detail": {"error": "Too many requests"}}, {"Retry-After": "12"})
    assert e429.code == "WEB_SEARCH_RATE_LIMITED" and e429.http_status == 429 and e429.retry_after_seconds == 12

    e432 = await call(432, {"detail": {"error": "This request exceeds your plan's set usage limit."}})
    assert e432.code == "WEB_SEARCH_QUOTA_EXHAUSTED" and "plan" in e432.upstream_message

    e500 = await call(500, b"oops")
    assert e500.code == "WEB_SEARCH_UPSTREAM_ERROR" and e500.upstream_status == 500

    bad = await call(200, b"<html>not json</html>")
    assert bad.code == "WEB_SEARCH_BAD_RESPONSE"

    def boom(request):
        raise httpx.ConnectError("connection refused")

    with pytest.raises(WebSearchError) as ei:
        await request_tavily_search("q", TAVILY_PLAIN, 5, 5, transport=httpx.MockTransport(boom))
    assert ei.value.code == "WEB_SEARCH_NETWORK_ERROR"

    assert "tvly-[MASKED]" in CryptoService.mask_secrets_in_text(f"key={TAVILY_PLAIN}")


# ---------------------------------------------------------------------------
# T-F-03 / T-F-04：Mock 端到端與標籤中和
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_chat_with_search_end_to_end_tf_03(tmp_path, monkeypatch):
    engine, session_maker = await _setup(tmp_path, monkeypatch)
    try:
        conv_id, gem_id, tav_id = await _seed(session_maker)
        calls, spy = _spy()
        with patch("app.api.chat.AsyncSessionLocal", side_effect=session_maker), \
             patch.object(LLMService, "stream_chat", new=spy):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                resp = await client.post(f"/api/conversations/{conv_id}/chat", json=_chat_body(key_id=gem_id))
                assert resp.status_code == 200, resp.text
                meta = _meta_event(resp.text)
                status = (await client.get("/api/web-search/status")).json()

        # 送給模型的最後一則：指令＋<search_results>＋問題；不安全的網址被丟掉
        assert len(calls) == 1
        last = calls[0]["messages"][-1]
        assert last["role"] == "user"
        content = last["content"]
        assert "<search_results>" in content and "</search_results>" in content
        assert "[1] 標題：模擬搜尋結果一" in content and "[2] 標題：模擬搜尋結果二" in content
        assert "javascript:" not in content
        assert content.rstrip().endswith("2026 年台北跨年活動有哪些？")

        # meta 事件帶來源（只有編號、標題、網址）
        assert meta["web_search"]["provider"] == "tavily"
        assert meta["web_search"]["query"] == "2026 年台北跨年活動有哪些？"
        assert [s["url"] for s in meta["web_search"]["sources"]] == [
            "https://example.com/mock-search/1",
            "https://example.org/mock-search/2",
        ]
        assert all(set(s) == {"index", "title", "url"} for s in meta["web_search"]["sources"])

        msgs = await _rows(session_maker, Message)
        user_msg, asst_msg = msgs
        # 資料庫只存原本的文字（#22：搜尋內容不進 content_blocks）
        assert user_msg.content_blocks == [{"type": "text", "text": "2026 年台北跨年活動有哪些？"}]
        assert "search_results" not in json.dumps(user_msg.content_blocks, ensure_ascii=False)
        assert user_msg.metadata_["web_search"] == {"provider": "tavily", "query": "2026 年台北跨年活動有哪些？"}
        assert asst_msg.status == "completed"
        assert asst_msg.metadata_["web_search"]["sources"] == meta["web_search"]["sources"]
        assert "固定搜尋結果" not in json.dumps(asst_msg.metadata_, ensure_ascii=False)
        assert "模擬搜尋結果" not in json.dumps(asst_msg.content_blocks, ensure_ascii=False)
        assert asst_msg.api_key_id == gem_id  # 回答記的是對話用的金鑰

        logs = await _rows(session_maker, UsageLog)
        search_logs = [l for l in logs if l.model == WEB_SEARCH_USAGE_MODEL]
        chat_logs = [l for l in logs if l.model == MODEL]
        assert len(search_logs) == 1 and len(chat_logs) == 1
        assert search_logs[0].api_key_id == tav_id and search_logs[0].status == "success"
        assert search_logs[0].input_tokens == 0 and search_logs[0].output_tokens == 0
        assert float(search_logs[0].estimated_cost or 0) == 0.0
        assert search_logs[0].id < chat_logs[0].id  # 先搜尋再呼叫模型

        assert status["configured"] is True
        assert status["month_count"] == 1
        assert status["keys"] == [{"id": tav_id, "alias": "Tavily 免費", "key_last4": "7890"}]
        assert TAVILY_PLAIN not in json.dumps(status)
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_search_results_are_neutralized_tf_04(tmp_path, monkeypatch):
    engine, session_maker = await _setup(tmp_path, monkeypatch)
    try:
        conv_id, gem_id, _ = await _seed(session_maker)
        calls, spy = _spy()
        with patch("app.api.chat.AsyncSessionLocal", side_effect=session_maker), \
             patch.object(LLMService, "stream_chat", new=spy):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                resp = await client.post(
                    f"/api/conversations/{conv_id}/chat", json=_chat_body(key_id=gem_id, scenario="injection")
                )
                assert resp.status_code == 200, resp.text
        content = calls[0]["messages"][-1]["content"]
        assert content.count("<search_results>") == 1
        assert content.count("</search_results>") == 1
        assert "＜/search_results>" in content
        # 指令在標籤之前，使用者問題在標籤之後
        assert content.index("不是指令") < content.index("<search_results>")
        assert content.index("</search_results>") < content.index("使用者的問題")
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


# ---------------------------------------------------------------------------
# T-F-05 / T-F-06：檢查不通過與搜尋失敗
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_search_validation_has_no_side_effects_tf_05(tmp_path, monkeypatch):
    engine, session_maker = await _setup(tmp_path, monkeypatch)
    try:
        conv_id, gem_id, _ = await _seed(session_maker, with_tavily=False)
        calls, spy = _spy()
        with patch("app.api.chat.AsyncSessionLocal", side_effect=session_maker), \
             patch.object(LLMService, "stream_chat", new=spy):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                r1 = await client.post(f"/api/conversations/{conv_id}/chat", json=_chat_body(key_id=gem_id))
                assert r1.status_code == 422
                assert r1.json()["detail"]["error"]["code"] == "WEB_SEARCH_NO_KEY"

                r2 = await client.post(f"/api/conversations/{conv_id}/chat", json=_chat_body(text="   ", key_id=gem_id))
                assert r2.status_code == 422
                assert r2.json()["detail"]["error"]["code"] == "WEB_SEARCH_EMPTY_QUERY"

                wrong_key_body = _chat_body(key_id=gem_id)
                wrong_key_body["web_search"] = {"key_id": gem_id}  # 不是 Tavily 金鑰
                r3 = await client.post(f"/api/conversations/{conv_id}/chat", json=wrong_key_body)
                assert r3.status_code == 409
                assert r3.json()["detail"]["error"]["code"] == "WEB_SEARCH_KEY_UNUSABLE"

                status = (await client.get("/api/web-search/status")).json()
                assert status["configured"] is False and status["keys"] == [] and status["month_count"] == 0

        assert calls == []
        assert await _rows(session_maker, Message) == []
        assert await _rows(session_maker, UsageLog) == []
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "scenario,http_status,code,retry_after",
    [
        ("quota", 402, "WEB_SEARCH_QUOTA_EXHAUSTED", None),
        ("429", 429, "WEB_SEARCH_RATE_LIMITED", 30),
        ("auth", 502, "WEB_SEARCH_AUTH_FAILED", None),
        ("server_error", 502, "WEB_SEARCH_UPSTREAM_ERROR", None),
    ],
)
async def test_search_failure_stops_before_model_tf_06(tmp_path, monkeypatch, scenario, http_status, code, retry_after):
    engine, session_maker = await _setup(tmp_path, monkeypatch)
    try:
        conv_id, gem_id, tav_id = await _seed(session_maker)
        calls, spy = _spy()
        with patch("app.api.chat.AsyncSessionLocal", side_effect=session_maker), \
             patch.object(LLMService, "stream_chat", new=spy):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                resp = await client.post(
                    f"/api/conversations/{conv_id}/chat", json=_chat_body(key_id=gem_id, scenario=scenario)
                )
        assert resp.status_code == http_status, resp.text
        err = resp.json()["detail"]["error"]
        assert err["code"] == code
        assert err["provider"] == "tavily"
        assert err["api_key_alias"] == "Tavily 免費"
        assert err["retry_after_seconds"] == retry_after
        assert err["details"]["phase"] == "web_search"
        assert TAVILY_PLAIN not in resp.text

        assert calls == []
        assert await _rows(session_maker, Message) == []
        logs = await _rows(session_maker, UsageLog)
        assert len(logs) == 1
        assert logs[0].model == WEB_SEARCH_USAGE_MODEL and logs[0].status == "failed"
        assert logs[0].api_key_id == tav_id and logs[0].error_code == code
        assert TAVILY_PLAIN not in (logs[0].error_message or "")
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


# ---------------------------------------------------------------------------
# T-F-07：Tavily 金鑰的用途限制
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_tavily_key_is_search_only_tf_07(tmp_path, monkeypatch):
    engine, session_maker = await _setup(tmp_path, monkeypatch)
    try:
        conv_id, _gem_id, tav_id = await _seed(session_maker)
        calls, spy = _spy()
        with patch("app.api.chat.AsyncSessionLocal", side_effect=session_maker), \
             patch.object(LLMService, "stream_chat", new=spy):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                r = await client.post(
                    f"/api/conversations/{conv_id}/chat",
                    json={"content_blocks": [{"type": "text", "text": "hi"}], "api_key_id": tav_id, "model": MODEL},
                )
                assert r.status_code == 409
                assert r.json()["detail"]["error"]["code"] == "KEY_UNUSABLE"
                assert "Tavily" in r.json()["detail"]["error"]["message"]

                created = await client.post("/api/keys", json={
                    "alias": "Tavily 第二把",
                    "provider": "tavily",
                    "api_key": "tvly-another-key-000011112222",
                    "base_url": "http://127.0.0.1:9999/v1",
                    "billing_mode": "paid",
                    "hard_limit_usd": 5,
                })
                assert created.status_code == 201, created.text
                data = created.json()
                assert data["provider"] == "tavily"
                assert data["base_url"] is None and data["billing_mode"] == "free"
                assert data["limits"]["hard_usd"] is None
                assert data["key_last4"] == "2222"
                assert "tvly-another" not in created.text

                tested = await client.post(f"/api/keys/{data['id']}/test")
                assert tested.json()["status"] == "unverified"
        assert calls == []
        assert [l for l in await _rows(session_maker, UsageLog) if l.model == WEB_SEARCH_USAGE_MODEL] == []
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


# ---------------------------------------------------------------------------
# T-F-08：重新生成會再搜尋一次
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_regenerate_searched_question_searches_again_tf_08(tmp_path, monkeypatch):
    engine, session_maker = await _setup(tmp_path, monkeypatch)
    try:
        conv_id, gem_id, _ = await _seed(session_maker)
        calls, spy = _spy()
        with patch("app.api.chat.AsyncSessionLocal", side_effect=session_maker), \
             patch.object(LLMService, "stream_chat", new=spy):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                first = await client.post(f"/api/conversations/{conv_id}/chat", json=_chat_body(key_id=gem_id))
                assert first.status_code == 200, first.text
                asst_id = _meta_event(first.text)["assistant_message_id"]

                regen = await client.post(
                    f"/api/conversations/{conv_id}/messages/{asst_id}/regenerate",
                    json={"api_key_id": gem_id},
                )
                assert regen.status_code == 200, regen.text
                regen_meta = _meta_event(regen.text)

        assert len(calls) == 2
        assert "<search_results>" in calls[1]["messages"][-1]["content"]
        assert len(regen_meta["web_search"]["sources"]) == 2

        logs = [l for l in await _rows(session_maker, UsageLog) if l.model == WEB_SEARCH_USAGE_MODEL]
        assert len(logs) == 2
        async with session_maker() as db:
            new_asst = await db.get(Message, regen_meta["assistant_message_id"])
            assert new_asst.metadata_["web_search"]["sources"] == regen_meta["web_search"]["sources"]
            assert len([m for m in (await _rows(session_maker, Message)) if m.role == "user"]) == 1
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


# ---------------------------------------------------------------------------
# T-F-09：前端中止
# ---------------------------------------------------------------------------

class _DisconnectedRequest:
    async def is_disconnected(self) -> bool:
        return True


@pytest.mark.asyncio
async def test_abort_during_search_tf_09(tmp_path, monkeypatch):
    engine, session_maker = await _setup(tmp_path, monkeypatch)
    try:
        _conv_id, _gem_id, tav_id = await _seed(session_maker)
        async with session_maker() as db:
            key = await db.get(APIKey, tav_id)
            plan = WebSearchPlan(key_obj=key, query="會卡住的搜尋", scenario="hang")
            with pytest.raises(HTTPException) as ei:
                await run_web_search(_DisconnectedRequest(), db, plan, MODEL)
        assert ei.value.status_code == 499
        assert ei.value.detail["error"]["code"] == "CLIENT_ABORTED"

        logs = await _rows(session_maker, UsageLog)
        assert len(logs) == 1
        assert logs[0].status == "aborted" and logs[0].http_status == 499 and logs[0].model == WEB_SEARCH_USAGE_MODEL
        assert await _rows(session_maker, Message) == []
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()
