"""
D-052：顯示模型思考過程（Gemma 4 思考模式）

T-52-01 思考標籤拆分：<think>…</think>、Gemma 4 的 <|channel>thought…<channel|>，標籤被切成好幾段也能拆；
        正文開始後出現的標籤照原樣當正文；沒結束的思考在結尾歸為思考
T-52-02 開啟思考：只有自架端點上的 Gemma 4 才帶 chat_template_kwargs.enable_thinking；訊息內容不加 <|think|>；
        雲端模型、沒開思考時不帶；（apply_thinking_token 保留備用，仍測其行為）
T-52-03 Mock 端到端（reasoning_content 欄位、<think> 標籤、Gemma 標籤）：SSE 先 reasoning 再 delta；
        回答 content_blocks 只有正文；思考存在 metadata.reasoning；下一輪送模型的歷史不含思考內容
T-52-04 沒有思考內容時不送 reasoning 事件、不寫 metadata.reasoning
T-52-05 重新生成帶 thinking 也會帶 enable_thinking
T-52-06 Live 呼叫參數帶 extra_body
"""

from pathlib import Path
from typing import List
from unittest.mock import patch

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.core.database import Base, get_db
from app.main import app
from app.models.conversations import Conversation
from app.models.messages import Message
from app.services.llm import LLMService
from app.services.reasoning import (
    GEMMA_THINK_TOKEN,
    ReasoningTagSplitter,
    apply_thinking_token,
    build_reasoning_metadata,
    extract_reasoning_delta,
    supports_gemma_thinking_toggle,
)

GEMMA = "google/gemma-4-e2b"
LOCAL_URL = "http://127.0.0.1:1234/v1"


async def _setup(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(settings, "STORAGE_DIR", str(tmp_path / "storage"))
    db_file = tmp_path / "reasoning_test.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file.as_posix()}", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_maker = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async def override_get_db():
        async with session_maker() as s:
            yield s

    app.dependency_overrides[get_db] = override_get_db
    async with session_maker() as db:
        conv = Conversation(title="新對話")
        db.add(conv)
        await db.commit()
        conv_id = conv.id
    return engine, session_maker, conv_id


def _events(sse_text: str) -> List[tuple]:
    import json

    out = []
    for block in sse_text.split("\n\n"):
        if not block.strip():
            continue
        name = ""
        data = ""
        for line in block.split("\n"):
            if line.startswith("event:"):
                name = line[6:].strip()
            elif line.startswith("data:"):
                data += line[5:].strip()
        out.append((name, json.loads(data) if data else None))
    return out


def _split_all(pieces: List[str]):
    sp = ReasoningTagSplitter()
    r_all, c_all = "", ""
    for p in pieces:
        r, c = sp.feed(p)
        r_all += r
        c_all += c
    r, c = sp.flush()
    return r_all + r, c_all + c


# ---------------------------------------------------------------------------
# T-52-01：標籤拆分
# ---------------------------------------------------------------------------

def test_tag_splitter_t52_01():
    text = "<think>\n先想一想。\n</think>\n答案是 42。"
    # 一次給完
    assert _split_all([text]) == ("先想一想。\n", "答案是 42。")
    # 每 1、2、3、4 字切一段（標籤被切開）
    for size in (1, 2, 3, 4):
        pieces = [text[i:i + size] for i in range(0, len(text), size)]
        assert _split_all(pieces) == ("先想一想。\n", "答案是 42。"), size

    gemma = "<|channel>thought\n分析問題<channel|>這是回答"
    for size in (1, 3, 5, len(gemma)):
        pieces = [gemma[i:i + size] for i in range(0, len(gemma), size)]
        assert _split_all(pieces) == ("分析問題", "這是回答"), size

    # Gemma 關閉思考時的空白思考區塊
    assert _split_all(["<|channel>thought\n<channel|>", "回答"]) == ("", "回答")
    # 開頭空白後才是標籤
    assert _split_all(["\n  ", "<think>想</think>答"]) == ("想", "答")
    # 正文已經開始，後面的標籤照原樣當正文（例如回答在解釋 <think> 標籤）
    assert _split_all(["用法：", "<think>x</think>"]) == ("", "用法：<think>x</think>")
    # 沒有標籤
    assert _split_all(["<", "b>粗體</b>"]) == ("", "<b>粗體</b>")
    assert _split_all(["普通回答"]) == ("", "普通回答")
    # 思考沒結束就斷了：歸為思考
    assert _split_all(["<think>想到一半"]) == ("想到一半", "")


def test_reasoning_helpers_t52_01b():
    assert extract_reasoning_delta({"content": "a", "reasoning_content": "想"}) == "想"
    assert extract_reasoning_delta({"reasoning": "想2"}) == "想2"
    assert extract_reasoning_delta({"content": "a"}) == ""
    assert extract_reasoning_delta(None) == ""

    assert build_reasoning_metadata("  ", 10) is None
    info = build_reasoning_metadata(" 想法 ", 1234)
    assert info == {"text": "想法", "chars": 2, "truncated": False, "duration_ms": 1234}
    long_info = build_reasoning_metadata("字" * 25000, None)
    assert long_info["truncated"] is True and len(long_info["text"]) == 20000 and long_info["chars"] == 25000
    assert "duration_ms" not in long_info


# ---------------------------------------------------------------------------
# T-52-02：開啟思考只對自架 Gemma 4
# ---------------------------------------------------------------------------

def test_thinking_toggle_scope_t52_02():
    assert supports_gemma_thinking_toggle("google/gemma-4-e2b", LOCAL_URL)
    assert supports_gemma_thinking_toggle("gemma-4-E2B-it-GGUF", "http://localhost:1234")
    assert supports_gemma_thinking_toggle("gemma4:e2b", "http://127.0.0.1:11434/v1")
    assert not supports_gemma_thinking_toggle("google/gemma-3-4b", LOCAL_URL)
    assert not supports_gemma_thinking_toggle("gemma-40b", LOCAL_URL)
    assert not supports_gemma_thinking_toggle("gemma-4-e2b", None)  # 沒網址＝雲端
    assert not supports_gemma_thinking_toggle("gemma-4-e2b", "https://generativelanguage.googleapis.com/v1beta")
    assert not supports_gemma_thinking_toggle("gemini-3.5-flash-lite", LOCAL_URL)

    msgs = [{"role": "user", "content": "你好"}]
    out = apply_thinking_token(msgs)
    assert out == [{"role": "system", "content": GEMMA_THINK_TOKEN}, {"role": "user", "content": "你好"}]
    assert msgs == [{"role": "user", "content": "你好"}]  # 原清單不變

    with_sys = [{"role": "system", "content": "你是助理"}, {"role": "user", "content": "嗨"}]
    out2 = apply_thinking_token(with_sys)
    assert out2[0]["content"] == f"{GEMMA_THINK_TOKEN}你是助理"
    assert with_sys[0]["content"] == "你是助理"
    assert apply_thinking_token(out2)[0]["content"] == f"{GEMMA_THINK_TOKEN}你是助理"  # 不重複加


def _spy():
    calls = []

    async def spy_stream_chat(self, model_name, messages, decrypted_api_key, base_url=None, scenario="normal", **kwargs):
        calls.append({"model": model_name, "messages": messages, "base_url": base_url, "kwargs": kwargs})
        yield {"choices": [{"delta": {"content": "好的。"}}], "usage": None}
        yield {"choices": [], "usage": {"prompt_tokens": 20, "completion_tokens": 3}}

    return calls, spy_stream_chat


@pytest.mark.asyncio
async def test_think_token_only_in_sent_messages_t52_02b(tmp_path, monkeypatch):
    engine, session_maker, conv_id = await _setup(tmp_path, monkeypatch)
    try:
        calls, spy = _spy()
        with patch("app.api.chat.AsyncSessionLocal", side_effect=session_maker), \
             patch.object(LLMService, "stream_chat", new=spy):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                base = {"content_blocks": [{"type": "text", "text": "你好"}], "api_key_id": None}
                r1 = await client.post(
                    f"/api/conversations/{conv_id}/chat",
                    json={**base, "model": GEMMA, "base_url": LOCAL_URL, "thinking": True},
                )
                assert r1.status_code == 200, r1.text
                r2 = await client.post(
                    f"/api/conversations/{conv_id}/chat",
                    json={**base, "model": GEMMA, "base_url": LOCAL_URL, "thinking": False},
                )
                assert r2.status_code == 200, r2.text
                # 不是 Gemma 4：開了也不加
                r3 = await client.post(
                    f"/api/conversations/{conv_id}/chat",
                    json={**base, "model": "qwen3-8b", "base_url": LOCAL_URL, "thinking": True},
                )
                assert r3.status_code == 200, r3.text

        assert len(calls) == 3
        # 開思考的 Gemma 4：帶 chat_template_kwargs.enable_thinking（PO 實測 LM Studio 這樣才會回思考）
        assert calls[0]["kwargs"].get("extra_body") == {"chat_template_kwargs": {"enable_thinking": True}}
        assert "extra_body" not in calls[1]["kwargs"]
        assert "extra_body" not in calls[2]["kwargs"]
        # 訊息內容不加 <|think|>
        for c in calls:
            assert all(GEMMA_THINK_TOKEN not in str(m.get("content")) for m in c["messages"])

        async with session_maker() as db:
            rows = (await db.execute(select(Message))).scalars().all()
        assert all(GEMMA_THINK_TOKEN not in str(m.content_blocks) for m in rows)
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


# ---------------------------------------------------------------------------
# T-52-03 / T-52-04：Mock 端到端
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
@pytest.mark.parametrize(
    "scenario,expected_reasoning",
    [
        ("thinking", "先想一想：使用者想知道答案，我來整理重點。"),
        ("thinking_tags", "先想一想：使用者想知道答案。"),
        ("thinking_gemma", "先想一想：使用者想知道答案。"),
    ],
)
async def test_reasoning_stream_end_to_end_t52_03(tmp_path, monkeypatch, scenario, expected_reasoning):
    engine, session_maker, conv_id = await _setup(tmp_path, monkeypatch)
    try:
        with patch("app.api.chat.AsyncSessionLocal", side_effect=session_maker):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                resp = await client.post(
                    f"/api/conversations/{conv_id}/chat",
                    json={
                        "content_blocks": [{"type": "text", "text": "請問答案"}],
                        "api_key_id": None,
                        "model": GEMMA,
                        "base_url": LOCAL_URL,
                        "thinking": True,
                        "scenario": scenario,
                    },
                )
                assert resp.status_code == 200, resp.text
                events = _events(resp.text)

        names = [n for n, _ in events]
        assert "reasoning" in names and "delta" in names
        # 思考全部在正文之前
        assert max(i for i, n in enumerate(names) if n == "reasoning") < min(i for i, n in enumerate(names) if n == "delta")
        reasoning = "".join(d["text"] for n, d in events if n == "reasoning")
        content = "".join(d["text"] for n, d in events if n == "delta")
        assert reasoning.strip() == expected_reasoning
        assert content.startswith("【")  # 正文不含思考標籤
        assert "<think>" not in content and "<|channel>" not in content and "<channel|>" not in content
        assert events[-1] == ("done", {"status": "completed"})

        async with session_maker() as db:
            rows = (await db.execute(select(Message).order_by(Message.id))).scalars().all()
        asst = rows[-1]
        assert asst.status == "completed"
        assert asst.content_blocks == [{"type": "text", "text": content}]
        assert asst.metadata_["reasoning"]["text"] == expected_reasoning
        assert asst.metadata_["reasoning"]["truncated"] is False
        assert isinstance(asst.metadata_["reasoning"]["duration_ms"], int)

        # 下一輪：歷史裡不含上一輪的思考
        calls, spy = _spy()
        with patch("app.api.chat.AsyncSessionLocal", side_effect=session_maker), \
             patch.object(LLMService, "stream_chat", new=spy):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                r2 = await client.post(
                    f"/api/conversations/{conv_id}/chat",
                    json={
                        "content_blocks": [{"type": "text", "text": "再說一次"}],
                        "api_key_id": None,
                        "model": GEMMA,
                        "base_url": LOCAL_URL,
                    },
                )
                assert r2.status_code == 200, r2.text
        sent = str(calls[0]["messages"])
        assert "先想一想" not in sent
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_no_reasoning_no_metadata_t52_04(tmp_path, monkeypatch):
    engine, session_maker, conv_id = await _setup(tmp_path, monkeypatch)
    try:
        with patch("app.api.chat.AsyncSessionLocal", side_effect=session_maker):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                resp = await client.post(
                    f"/api/conversations/{conv_id}/chat",
                    json={
                        "content_blocks": [{"type": "text", "text": "你好"}],
                        "api_key_id": None,
                        "model": GEMMA,
                        "base_url": LOCAL_URL,
                        "thinking": True,
                    },
                )
                assert resp.status_code == 200, resp.text
                events = _events(resp.text)
        assert "reasoning" not in [n for n, _ in events]
        async with session_maker() as db:
            rows = (await db.execute(select(Message).order_by(Message.id))).scalars().all()
        assert "reasoning" not in (rows[-1].metadata_ or {})
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


# ---------------------------------------------------------------------------
# T-52-05：重新生成也能開思考
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_regenerate_with_thinking_t52_05(tmp_path, monkeypatch):
    engine, session_maker, conv_id = await _setup(tmp_path, monkeypatch)
    try:
        calls, spy = _spy()
        with patch("app.api.chat.AsyncSessionLocal", side_effect=session_maker), \
             patch.object(LLMService, "stream_chat", new=spy):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                first = await client.post(
                    f"/api/conversations/{conv_id}/chat",
                    json={
                        "content_blocks": [{"type": "text", "text": "你好"}],
                        "api_key_id": None,
                        "model": GEMMA,
                        "base_url": LOCAL_URL,
                    },
                )
                assert first.status_code == 200, first.text
                asst_id = [d for n, d in _events(first.text) if n == "meta"][0]["assistant_message_id"]
                regen = await client.post(
                    f"/api/conversations/{conv_id}/messages/{asst_id}/regenerate",
                    json={"api_key_id": None, "base_url": LOCAL_URL, "thinking": True},
                )
                assert regen.status_code == 200, regen.text

        assert len(calls) == 2
        assert "extra_body" not in calls[0]["kwargs"]
        assert calls[1]["kwargs"].get("extra_body") == {"chat_template_kwargs": {"enable_thinking": True}}
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


# ---------------------------------------------------------------------------
# T-52-06：Live 呼叫參數帶 extra_body（不連外，只檢查組出的參數）
# ---------------------------------------------------------------------------

def test_live_call_kwargs_extra_body_t52_06():
    from app.services.llm import build_live_call_kwargs
    from app.services.reasoning import thinking_extra_body

    info = {"litellm_model": "openai/google/gemma-4-e2b", "provider": "openai", "max_output_tokens": None}
    msgs = [{"role": "user", "content": "hi"}]
    with_think = build_live_call_kwargs(info, "openai/google/gemma-4-e2b", msgs, "local-no-key", base_url=LOCAL_URL, extra_body=thinking_extra_body())
    assert with_think["extra_body"] == {"chat_template_kwargs": {"enable_thinking": True}}
    assert with_think["messages"] == msgs
    without = build_live_call_kwargs(info, "openai/google/gemma-4-e2b", msgs, "local-no-key", base_url=LOCAL_URL)
    assert "extra_body" not in without
