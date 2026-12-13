"""
D-059：所有模型的「思考」開關（先判斷能不能思考，不發訊息測試）

T-59-01 自架伺服器模型資訊解析：LM Studio /api/v1/models、Ollama /api/show、llama.cpp /props
T-59-02 雲端判斷：LiteLLM 內附資料（supports_reasoning、thinking_always_on）、LiteLLM 參數表、註冊表 supports_thinking 覆寫
T-59-03 依能力組參數：雲端 reasoning_effort、自架 chat_template_kwargs、Ollama reasoning_effort、固定思考一律送、
        伺服器說預設會思考時「關」要送 enable_thinking=false
T-59-04 自架判斷順序：伺服器資訊優先；查不到時 Gemma 4 名稱規則備援；都沒有＝不支援；結果會快取
T-59-05 Mock 模式不連線；用 httpx MockTransport（不連外）驗證三個端點同時查、依 LM Studio → Ollama → llama.cpp 採用
T-59-06 /chat：依判斷結果把參數交給 stream_chat；不支援的模型開了也不帶
T-59-07 GET /api/thinking-models/check
T-59-08 Live 呼叫參數帶 reasoning_effort／thinkingConfig（不連外，只檢查組出的參數）
"""

from pathlib import Path
from typing import List
from unittest.mock import patch

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.core.database import Base, get_db
from app.main import app
from app.models.conversations import Conversation
from app.services import thinking_support as ts
from app.services.llm import LLMService
from app.services.thinking_support import (
    STYLE_EFFORT,
    STYLE_GEMINI_LEVEL,
    STYLE_OLLAMA,
    STYLE_TEMPLATE,
    ThinkingSupport,
    endpoint_root,
    parse_llamacpp_props,
    parse_lmstudio_models,
    parse_ollama_show,
    resolve_thinking_support,
    thinking_request_kwargs,
)

LOCAL_URL = "http://127.0.0.1:1235/v1"
GEMMA = "google/gemma-4-e2b"


@pytest.fixture(autouse=True)
def _clear_cache():
    ts.clear_probe_cache()
    yield
    ts.clear_probe_cache()


def _lmstudio_payload(key: str, reasoning=None, loaded_id=None):
    caps = {"vision": False, "trained_for_tool_use": True}
    if reasoning is not None:
        caps["reasoning"] = reasoning
    return {
        "models": [
            {"type": "embedding", "key": "text-embedding-nomic", "loaded_instances": []},
            {
                "type": "llm",
                "key": key,
                "loaded_instances": [{"id": loaded_id, "config": {}}] if loaded_id else [],
                "capabilities": caps,
            },
        ]
    }


# ---------------------------------------------------------------------------
# T-59-01：解析
# ---------------------------------------------------------------------------

def test_parse_lmstudio_t59_01():
    toggle = parse_lmstudio_models(_lmstudio_payload("qwen/qwen3-8b", {"allowed_options": ["off", "on"], "default": "on"}), "qwen/qwen3-8b")
    assert toggle is not None and toggle.supports_thinking and toggle.can_disable
    assert toggle.source == "lmstudio" and toggle.style == STYLE_TEMPLATE and toggle.default_on is True

    always = parse_lmstudio_models(_lmstudio_payload("deepseek-r1", {"allowed_options": ["on"], "default": "on"}), "deepseek-r1")
    assert always.supports_thinking and always.can_disable is False

    oss = parse_lmstudio_models(
        _lmstudio_payload("openai/gpt-oss-20b", {"allowed_options": ["low", "medium", "high"], "default": "medium"}),
        "openai/gpt-oss-20b",
    )
    assert oss.supports_thinking and oss.can_disable is False and oss.effort_options == ("low", "medium", "high")

    # 模型沒有 reasoning 設定＝不支援（但有找到模型）
    plain = parse_lmstudio_models(_lmstudio_payload("meta/llama-3.2-3b"), "meta/llama-3.2-3b")
    assert plain is not None and plain.supports_thinking is False and plain.source == "lmstudio"

    # 用載入中的實例 id 也找得到（大小寫不分）
    inst = parse_lmstudio_models(
        _lmstudio_payload("qwen/qwen3-8b", {"allowed_options": ["off", "on"], "default": "off"}, loaded_id="qwen/qwen3-8b:2"),
        "Qwen/Qwen3-8B:2",
    )
    assert inst is not None and inst.supports_thinking and inst.default_on is False

    # 找不到模型、格式不符 → None（交給下一個來源）
    assert parse_lmstudio_models(_lmstudio_payload("a"), "b") is None
    assert parse_lmstudio_models({"data": []}, "a") is None
    assert parse_lmstudio_models(None, "a") is None


def test_parse_ollama_and_llamacpp_t59_01b():
    think = parse_ollama_show({"capabilities": ["completion", "thinking", "tools"]})
    assert think.supports_thinking and think.style == STYLE_OLLAMA and think.source == "ollama"
    no = parse_ollama_show({"capabilities": ["completion", "vision"]})
    assert no is not None and no.supports_thinking is False
    assert parse_ollama_show({"error": "model not found"}) is None
    assert parse_ollama_show(None) is None

    toggle = parse_llamacpp_props({"chat_template": "{% if enable_thinking %}<think>{% endif %}"})
    assert toggle.supports_thinking and toggle.can_disable and toggle.style == STYLE_TEMPLATE
    always = parse_llamacpp_props({"chat_template": "{{ '<think>\\n' }}{{ messages }}"})
    assert always.supports_thinking and always.can_disable is False
    plain = parse_llamacpp_props({"chat_template": "{{ messages }}"})
    assert plain is not None and plain.supports_thinking is False
    assert parse_llamacpp_props({"chat_template": ""}) is None
    assert parse_llamacpp_props(None) is None

    assert endpoint_root("http://127.0.0.1:1235/v1/") == "http://127.0.0.1:1235"
    assert endpoint_root("http://localhost:11434") == "http://localhost:11434"


# ---------------------------------------------------------------------------
# T-59-02：雲端判斷（LiteLLM 內附資料，離線）
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_cloud_support_from_litellm_t59_02():
    flash = await resolve_thinking_support("gemini-2.5-flash", None)
    assert flash.supports_thinking and flash.can_disable and flash.source == "litellm" and flash.style == STYLE_EFFORT
    assert flash.custom_endpoint is False

    # Claude Opus 5.5：LiteLLM 資料寫 thinking_always_on → 開關鎖定
    opus55 = await resolve_thinking_support("claude-opus-5-5", None)
    assert opus55.supports_thinking and opus55.can_disable is False
    # D-072：Claude Sonnet 5.5 雖然 LiteLLM 寫固定思考，可用 thinking={"type": "between_tools"} 關掉（見 test_thinking_d072.py）
    sonnet = await resolve_thinking_support("claude-sonnet-5-5", None)
    assert sonnet.supports_thinking and sonnet.can_disable is True

    # Gemini 2.0 Flash 不會思考
    old = await resolve_thinking_support("gemini-2.0-flash", None)
    assert old.supports_thinking is False

    # 內附資料沒有 supports_reasoning、但 LiteLLM 依型號接受 reasoning_effort（Gemini 3 以後、Claude 3.7 Sonnet）
    g4 = await resolve_thinking_support("gemini-4-carbon", None)
    assert g4.supports_thinking and g4.source == "litellm_params"
    c37 = await resolve_thinking_support("claude-3-7-sonnet", None)
    assert c37.supports_thinking and c37.source == "litellm_params"
    # LiteLLM 對認不得版本的名稱也接受 reasoning_effort，這種不採用
    assert (await resolve_thinking_support("antigravity", None)).supports_thinking is False
    assert (await resolve_thinking_support("gemini-decision-1", None)).supports_thinking is False
    assert (await resolve_thinking_support("claude-3-5-sonnet", None)).supports_thinking is False

    # Google 官方網址也算雲端
    official = await resolve_thinking_support("gemini-2.5-flash", "https://generativelanguage.googleapis.com/v1beta")
    assert official.supports_thinking and official.custom_endpoint is False

    # 經 Gemini API 的雲端 Gemma 4（D-061 改成 gemini/gemma-4-31b-it）：LiteLLM 資料說會思考，
    # 但改用 thinkingLevel（Google 文件：high 開、minimal 關）
    cloud_gemma = await resolve_thinking_support("gemma-4-31b", None)
    assert cloud_gemma.supports_thinking and cloud_gemma.style == STYLE_GEMINI_LEVEL and cloud_gemma.can_disable


@pytest.mark.asyncio
async def test_registry_override_t59_02b(monkeypatch):
    import app.services.model_registry as registry_mod

    monkeypatch.setattr(registry_mod, "load_thinking_flags", lambda path=None: {"gemini-2.0-flash": True, "gemini-2.5-flash": False})
    forced_on = await resolve_thinking_support("gemini-2.0-flash", None)
    assert forced_on.supports_thinking and forced_on.source == "registry"
    forced_off = await resolve_thinking_support("gemini-2.5-flash", None)
    assert forced_off.supports_thinking is False and forced_off.source == "registry"


def test_registry_file_supports_thinking_validation_t59_02c(tmp_path):
    import json

    from app.services.model_registry import ModelRegistryError, load_model_registry, load_thinking_flags

    def write(entry_extra):
        data = {
            "schema_version": 1,
            "models": {
                "m1": {"litellm_model": "gemini/m1", "provider": "gemini", "context_window": 1000, "max_output_tokens": 100, **entry_extra},
                "m2": {"litellm_model": "gemini/m2", "provider": "gemini", "context_window": 1000, "max_output_tokens": 100},
            },
        }
        p = tmp_path / "reg.json"
        p.write_text(json.dumps(data), encoding="utf-8")
        return p

    assert load_thinking_flags(write({"supports_thinking": True})) == {"m1": True}
    with pytest.raises(ModelRegistryError):
        load_model_registry(write({"supports_thinking": "yes"}))
    # 真正的註冊表檔案可以載入（D-059 只加說明欄位）
    assert isinstance(load_thinking_flags(), dict)


# ---------------------------------------------------------------------------
# T-59-03：依能力組參數
# ---------------------------------------------------------------------------

def test_request_kwargs_t59_03(monkeypatch):
    monkeypatch.setattr(settings, "THINKING_REASONING_EFFORT", "medium")
    cloud = ThinkingSupport(True, True, "litellm", False, STYLE_EFFORT)
    assert thinking_request_kwargs(cloud, True) == {"reasoning_effort": "medium"}
    assert thinking_request_kwargs(cloud, False) == {}

    always = ThinkingSupport(True, False, "litellm", False, STYLE_EFFORT, default_on=True)
    assert thinking_request_kwargs(always, False) == {"reasoning_effort": "medium"}

    gemma = ThinkingSupport(True, True, "name_rule", True, STYLE_TEMPLATE)
    assert thinking_request_kwargs(gemma, True) == {"extra_body": {"chat_template_kwargs": {"enable_thinking": True}}}
    assert thinking_request_kwargs(gemma, False) == {}  # 預設不明：「關」不送（與 D-052 相同）

    qwen = ThinkingSupport(True, True, "lmstudio", True, STYLE_TEMPLATE, default_on=True)
    assert thinking_request_kwargs(qwen, False) == {"extra_body": {"chat_template_kwargs": {"enable_thinking": False}}}

    oss = ThinkingSupport(True, False, "lmstudio", True, STYLE_TEMPLATE, default_on=True, effort_options=("low", "medium", "high"))
    assert thinking_request_kwargs(oss, False) == {
        "extra_body": {"chat_template_kwargs": {"enable_thinking": True}, "reasoning_effort": "medium"}
    }

    ollama = ThinkingSupport(True, True, "ollama", True, STYLE_OLLAMA)
    assert thinking_request_kwargs(ollama, True) == {"extra_body": {"reasoning_effort": "medium"}}
    assert thinking_request_kwargs(ollama, False) == {}

    gemma_cloud = ThinkingSupport(True, True, "litellm", False, STYLE_GEMINI_LEVEL, default_on=True)
    assert thinking_request_kwargs(gemma_cloud, True) == {"thinking_config": {"thinkingLevel": "high", "includeThoughts": True}}
    assert thinking_request_kwargs(gemma_cloud, False) == {"thinking_config": {"thinkingLevel": "minimal", "includeThoughts": False}}

    none = ThinkingSupport(False, True, "unknown", True)
    assert thinking_request_kwargs(none, True) == {}

    # 設定值不合法時退回 medium；合法值照用
    monkeypatch.setattr(settings, "THINKING_REASONING_EFFORT", "超大")
    assert thinking_request_kwargs(cloud, True) == {"reasoning_effort": "medium"}
    monkeypatch.setattr(settings, "THINKING_REASONING_EFFORT", "high")
    assert thinking_request_kwargs(cloud, True) == {"reasoning_effort": "high"}


# ---------------------------------------------------------------------------
# T-59-04：自架判斷順序與快取
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_self_hosted_order_and_cache_t59_04(monkeypatch):
    calls: List[tuple] = []
    answers = {
        "qwen/qwen3-8b": ThinkingSupport(True, True, "lmstudio", True, STYLE_TEMPLATE, default_on=True),
        "meta/llama-3.2-3b": ThinkingSupport(False, True, "lmstudio", True),
    }

    async def fake_probe(root, model_name, api_key):
        calls.append((root, model_name, api_key))
        return answers.get(model_name)

    monkeypatch.setattr(ts, "_probe_self_hosted", fake_probe)

    qwen = await resolve_thinking_support("qwen/qwen3-8b", LOCAL_URL, api_key="sk-local")
    assert qwen.supports_thinking and qwen.source == "lmstudio"
    assert calls[0] == ("http://127.0.0.1:1235", "qwen/qwen3-8b", "sk-local")

    # 伺服器說 Gemma 沒有 reasoning 設定也一樣：名稱規則備援（D-052 實測可用）
    answers[GEMMA] = ThinkingSupport(False, True, "lmstudio", True)
    gemma = await resolve_thinking_support(GEMMA, LOCAL_URL)
    assert gemma.supports_thinking and gemma.source == "name_rule"

    llama = await resolve_thinking_support("meta/llama-3.2-3b", LOCAL_URL)
    assert llama.supports_thinking is False and llama.source == "lmstudio"

    unknown = await resolve_thinking_support("some-model", LOCAL_URL)
    assert unknown.supports_thinking is False and unknown.source == "unknown"

    # 快取：同一個網址＋模型不再重查
    before = len(calls)
    await resolve_thinking_support("qwen/qwen3-8b", LOCAL_URL, api_key="sk-local")
    assert len(calls) == before


# ---------------------------------------------------------------------------
# T-59-05：Mock 不連線；MockTransport 驗證三個端點（不連外）
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_probe_no_connection_in_mock_t59_05(monkeypatch):
    def boom():
        raise AssertionError("mock 模式不應建立連線")

    monkeypatch.setattr(ts, "_make_probe_client", boom)
    assert settings.LLM_MODE == "mock"
    assert await ts._probe_self_hosted("http://127.0.0.1:1235", "qwen/qwen3-8b", None) is None
    # Gemma 4 在 mock 模式仍可用名稱規則
    assert (await resolve_thinking_support(GEMMA, LOCAL_URL)).supports_thinking


@pytest.mark.asyncio
async def test_probe_endpoints_with_mock_transport_t59_05b(monkeypatch):
    seen: List[tuple] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path, request.headers.get("authorization")))
        if request.url.path == "/api/v1/models":
            return httpx.Response(404, json={"error": "not found"})
        if request.url.path == "/api/show":
            return httpx.Response(200, json={"capabilities": ["completion", "thinking"]})
        if request.url.path == "/props":
            return httpx.Response(200, json={"chat_template": "{% if enable_thinking %}{% endif %}"})
        return httpx.Response(404)

    # 只換掉 HTTP 傳輸層（不連外）；LLM_MODE 暫設 live 才會走查詢流程
    monkeypatch.setattr(ts, "_make_probe_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(settings, "LLM_MODE", "live")
    result = await ts._probe_self_hosted("http://127.0.0.1:11434", "qwen3:8b", "sk-x")
    assert result is not None and result.source == "ollama"  # LM Studio 沒回 → 採用 Ollama（優先於 llama.cpp）
    assert sorted(p for _, p, _ in seen) == ["/api/show", "/api/v1/models", "/props"]
    assert all(auth == "Bearer sk-x" for _, _, auth in seen)
    assert ("POST", "/api/show", "Bearer sk-x") in seen

    # 沒有金鑰（local-no-key）不帶 Authorization；全部失敗 → None
    seen.clear()
    monkeypatch.setattr(
        ts, "_make_probe_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    )
    assert await ts._probe_self_hosted("http://127.0.0.1:1235", "x", "local-no-key") is None


# ---------------------------------------------------------------------------
# T-59-06 / T-59-07：API
# ---------------------------------------------------------------------------

async def _setup(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(settings, "STORAGE_DIR", str(tmp_path / "storage"))
    db_file = tmp_path / "thinking_test.db"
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


def _spy():
    calls = []

    async def spy_stream_chat(self, model_name, messages, decrypted_api_key, base_url=None, scenario="normal", **kwargs):
        calls.append({"model": model_name, "base_url": base_url, "kwargs": kwargs})
        yield {"choices": [{"delta": {"content": "好的。"}}], "usage": None}
        yield {"choices": [], "usage": {"prompt_tokens": 20, "completion_tokens": 3}}

    return calls, spy_stream_chat


@pytest.mark.asyncio
async def test_chat_passes_thinking_params_t59_06(tmp_path, monkeypatch):
    engine, session_maker, conv_id = await _setup(tmp_path, monkeypatch)

    async def fake_probe(root, model_name, api_key):
        if model_name == "qwen/qwen3-8b":
            return ThinkingSupport(True, True, "lmstudio", True, STYLE_TEMPLATE, default_on=True)
        if model_name == "qwen3:8b":
            return ThinkingSupport(True, True, "ollama", True, STYLE_OLLAMA)
        return None

    monkeypatch.setattr(ts, "_probe_self_hosted", fake_probe)
    try:
        calls, spy = _spy()
        with patch("app.api.chat.AsyncSessionLocal", side_effect=session_maker), \
             patch.object(LLMService, "stream_chat", new=spy):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                base = {"content_blocks": [{"type": "text", "text": "你好"}], "api_key_id": None, "base_url": LOCAL_URL}
                for model, thinking in [
                    ("qwen/qwen3-8b", True),
                    ("qwen/qwen3-8b", False),
                    ("qwen3:8b", True),
                    ("meta/llama-3.2-3b", True),
                ]:
                    r = await client.post(f"/api/conversations/{conv_id}/chat", json={**base, "model": model, "thinking": thinking})
                    assert r.status_code == 200, r.text

        assert len(calls) == 4
        assert calls[0]["kwargs"] == {"extra_body": {"chat_template_kwargs": {"enable_thinking": True}}}
        # LM Studio 說預設會思考：「關」要明確關掉
        assert calls[1]["kwargs"] == {"extra_body": {"chat_template_kwargs": {"enable_thinking": False}}}
        assert calls[2]["kwargs"] == {"extra_body": {"reasoning_effort": "medium"}}
        # 查不到能力的模型：開了也不帶
        assert calls[3]["kwargs"] == {}
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest.mark.asyncio
async def test_check_endpoint_t59_07(tmp_path, monkeypatch):
    engine, session_maker, _ = await _setup(tmp_path, monkeypatch)

    async def fake_probe(root, model_name, api_key):
        return ThinkingSupport(True, False, "lmstudio", True, STYLE_TEMPLATE, default_on=True) if model_name == "deepseek-r1" else None

    monkeypatch.setattr(ts, "_probe_self_hosted", fake_probe)
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            r = await client.get("/api/thinking-models/check", params={"model": "gemini-2.5-flash"})
            assert r.status_code == 200, r.text
            assert r.json() == {
                "model": "gemini-2.5-flash",
                "supports_thinking": True,
                "can_disable": True,
                "source": "litellm",
                "custom_endpoint": False,
                # D-072：新增欄位（Gemini 2.5 Flash「關」＝降到最低思考量）
                "forced": False,
                "off_effect": "minimum",
            }

            r = await client.get("/api/thinking-models/check", params={"model": "gemini-2.0-flash"})
            assert r.json()["supports_thinking"] is False

            r = await client.get("/api/thinking-models/check", params={"model": "deepseek-r1", "base_url": LOCAL_URL})
            body = r.json()
            assert body["supports_thinking"] is True and body["can_disable"] is False and body["custom_endpoint"] is True
            assert "127.0.0.1" not in r.text  # 不回傳網址

            r = await client.get("/api/thinking-models/check", params={"model": GEMMA, "base_url": LOCAL_URL})
            assert r.json()["source"] == "name_rule"

            r = await client.get("/api/thinking-models/check", params={"model": "x", "api_key_id": 999})
            assert r.status_code == 409
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


# ---------------------------------------------------------------------------
# T-59-08：Live 呼叫參數
# ---------------------------------------------------------------------------

def test_live_call_kwargs_reasoning_effort_t59_08():
    from app.services.llm import build_live_call_kwargs

    info = {"litellm_model": "gemini/gemini-2.5-flash", "provider": "gemini", "max_output_tokens": 65536}
    msgs = [{"role": "user", "content": "hi"}]
    with_effort = build_live_call_kwargs(info, "gemini/gemini-2.5-flash", msgs, "k", reasoning_effort="medium")
    assert with_effort["reasoning_effort"] == "medium"
    assert "extra_body" not in with_effort
    without = build_live_call_kwargs(info, "gemini/gemini-2.5-flash", msgs, "k")
    assert "reasoning_effort" not in without and "thinkingConfig" not in without

    gemma_info = {"litellm_model": "gemini/gemma-4-31b-it", "provider": "gemini", "max_output_tokens": 32768}
    level = build_live_call_kwargs(
        gemma_info, "gemini/gemma-4-31b-it", msgs, "k", thinking_config={"thinkingLevel": "high", "includeThoughts": True}
    )
    assert level["thinkingConfig"] == {"thinkingLevel": "high", "includeThoughts": True}
    assert "reasoning_effort" not in level
