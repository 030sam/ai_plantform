"""
D-072：思考開關的「關」要真的關、模型清單標示能不能思考、強制使用思考模式

T-72-01 Claude：Opus 5／Sonnet 5／Haiku 5.5 關閉送 thinking={"type": "disabled"}；Sonnet 5.5 改成可關，送 between_tools；
        Opus 5.5、Fable／Mythos 仍固定思考；Opus 4.8 等「不送就不思考」的模型關閉時不送
T-72-02 Gemini：關閉送 reasoning_effort="none"（LiteLLM 轉成最低等級、不回傳思考）；2.5 Pro 送 thinkingBudget=128；
        2.5 Flash-Lite 預設不思考，關閉不送；特殊模型（deep-research 等）不送
T-72-03 off_effect（畫面說明用）：off／minimum／default／locked
T-72-04 強制使用思考模式：雲端會思考的模型鎖定為開；自架查不到能力也當作會思考；雲端不會思考的不理會
T-72-05 設定檔讀寫（storage/settings/thinking_models.json）：雲端／自架分開、重複不重複記、壞檔視為空
T-72-06 API：GET /catalog、GET／PUT /forced（雲端不會思考的模型不能強制）、/check 帶 forced
T-72-07 Live 呼叫參數帶 thinking（不連外，只檢查組出的參數）
"""

import json
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.core.database import Base, get_db
from app.main import app
from app.services import thinking_prefs
from app.services import thinking_support as ts
from app.services.thinking_support import (
    OFF_ANTHROPIC_BETWEEN_TOOLS,
    OFF_ANTHROPIC_DISABLED,
    OFF_GEMINI_MIN_BUDGET,
    OFF_GEMINI_NONE,
    OFF_NONE,
    STYLE_EFFORT,
    STYLE_GEMINI_LEVEL,
    STYLE_TEMPLATE,
    ThinkingSupport,
    apply_forced,
    resolve_thinking_support,
    thinking_request_kwargs,
)

LOCAL_URL = "http://127.0.0.1:1235/v1"


@pytest.fixture(autouse=True)
def _isolate(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "STORAGE_DIR", str(tmp_path / "storage"))
    monkeypatch.setattr(settings, "THINKING_REASONING_EFFORT", "medium")
    ts.clear_probe_cache()
    yield
    ts.clear_probe_cache()


# ---------------------------------------------------------------------------
# T-72-01：Claude
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_claude_off_really_off_t72_01():
    for name in ("claude-opus-5", "claude-sonnet-5", "claude-haiku-5-5"):
        s = await resolve_thinking_support(name, None)
        assert s.supports_thinking and s.can_disable, name
        assert s.off_mode == OFF_ANTHROPIC_DISABLED, name
        assert thinking_request_kwargs(s, False) == {"thinking": {"type": "disabled"}}, name
        assert thinking_request_kwargs(s, True) == {"reasoning_effort": "medium"}, name

    sonnet55 = await resolve_thinking_support("claude-sonnet-5-5", None)
    assert sonnet55.can_disable and sonnet55.off_mode == OFF_ANTHROPIC_BETWEEN_TOOLS
    assert thinking_request_kwargs(sonnet55, False) == {"thinking": {"type": "between_tools"}}

    for name in ("claude-opus-5-5", "claude-fable-5-2", "claude-mythos-5-2"):
        s = await resolve_thinking_support(name, None)
        assert s.supports_thinking and s.can_disable is False, name
        # 固定思考：「關」也送開啟參數（LiteLLM 轉成 adaptive＋display summarized，思考摘要才會回傳）
        assert thinking_request_kwargs(s, False) == {"reasoning_effort": "medium"}, name

    opus48 = await resolve_thinking_support("claude-opus-4-8", None)
    assert opus48.can_disable and opus48.off_mode == OFF_NONE
    assert thinking_request_kwargs(opus48, False) == {}


# ---------------------------------------------------------------------------
# T-72-02：Gemini
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_gemini_off_minimum_t72_02():
    for name in ("gemini-2.5-flash", "gemini-3-flash", "gemini-3.1-pro", "gemini-4-carbon"):
        s = await resolve_thinking_support(name, None)
        assert s.supports_thinking and s.can_disable and s.off_mode == OFF_GEMINI_NONE, name
        assert thinking_request_kwargs(s, False) == {"reasoning_effort": "none"}, name

    pro25 = await resolve_thinking_support("gemini-2.5-pro", None)
    assert pro25.off_mode == OFF_GEMINI_MIN_BUDGET
    assert thinking_request_kwargs(pro25, False) == {"thinking_config": {"thinkingBudget": 128, "includeThoughts": False}}

    lite25 = await resolve_thinking_support("gemini-2.5-flash-lite", None)
    assert lite25.off_mode == OFF_NONE and thinking_request_kwargs(lite25, False) == {}

    deep = await resolve_thinking_support("deep-research-pro-preview", None)
    if deep.supports_thinking:
        assert thinking_request_kwargs(deep, False) == {}

    # 雲端 Gemma 4 維持 D-059 的 thinkingLevel 送法
    gemma = await resolve_thinking_support("gemma-4-31b", None)
    assert gemma.style == STYLE_GEMINI_LEVEL and gemma.off_mode == OFF_NONE


# ---------------------------------------------------------------------------
# T-72-03：off_effect
# ---------------------------------------------------------------------------

def test_off_effect_t72_03():
    assert ThinkingSupport(False, True, "unknown", False).off_effect() == "off"
    assert ThinkingSupport(True, False, "litellm", False, STYLE_EFFORT).off_effect() == "locked"
    assert ThinkingSupport(True, True, "litellm", False, STYLE_EFFORT, off_mode=OFF_ANTHROPIC_DISABLED).off_effect() == "off"
    assert ThinkingSupport(True, True, "litellm", False, STYLE_EFFORT, off_mode=OFF_GEMINI_NONE).off_effect() == "minimum"
    assert ThinkingSupport(True, True, "litellm", False, STYLE_GEMINI_LEVEL, default_on=True).off_effect() == "minimum"
    assert ThinkingSupport(True, True, "lmstudio", True, STYLE_TEMPLATE, default_on=True).off_effect() == "off"
    assert ThinkingSupport(True, True, "litellm", False, STYLE_EFFORT).off_effect() == "off"
    public = ThinkingSupport(True, True, "litellm", False, STYLE_EFFORT, off_mode=OFF_GEMINI_NONE).public()
    assert public["off_effect"] == "minimum" and public["forced"] is False
    assert "off_mode" not in public and "style" not in public


# ---------------------------------------------------------------------------
# T-72-04：強制使用思考模式
# ---------------------------------------------------------------------------

def test_apply_forced_t72_04():
    cloud = ThinkingSupport(True, True, "litellm", False, STYLE_EFFORT, off_mode=OFF_ANTHROPIC_DISABLED)
    forced = apply_forced(cloud, True)
    assert forced.forced and forced.can_disable is False
    assert thinking_request_kwargs(forced, False) == {"reasoning_effort": "medium"}
    assert apply_forced(cloud, False) is cloud

    unknown_local = ThinkingSupport(False, True, "unknown", True)
    forced_local = apply_forced(unknown_local, True)
    assert forced_local.supports_thinking and forced_local.forced and forced_local.source == "user"
    assert thinking_request_kwargs(forced_local, False) == {"extra_body": {"chat_template_kwargs": {"enable_thinking": True}}}

    cloud_no = ThinkingSupport(False, True, "litellm", False)
    assert apply_forced(cloud_no, True).supports_thinking is False


@pytest.mark.asyncio
async def test_resolve_reads_forced_settings_t72_04b(monkeypatch):
    async def no_probe(root, model_name, api_key):
        return None

    monkeypatch.setattr(ts, "_probe_self_hosted", no_probe)
    await thinking_prefs.set_forced_thinking("self_hosted", "my-llama", True)
    await thinking_prefs.set_forced_thinking("cloud", "claude-opus-4-8", True)

    local = await resolve_thinking_support("my-llama", LOCAL_URL)
    assert local.supports_thinking and local.forced and local.can_disable is False
    other = await resolve_thinking_support("other-model", LOCAL_URL)
    assert other.supports_thinking is False and other.forced is False

    opus = await resolve_thinking_support("claude-opus-4-8", None)
    assert opus.forced and opus.can_disable is False
    # 同名但在自架端點：不套用雲端的設定
    same_name_local = await resolve_thinking_support("claude-opus-4-8", LOCAL_URL)
    assert same_name_local.forced is False


# ---------------------------------------------------------------------------
# T-72-05：設定檔
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_prefs_file_t72_05():
    assert await thinking_prefs.read_forced_thinking() == {"cloud": [], "self_hosted": []}
    await thinking_prefs.set_forced_thinking("self_hosted", "a", True)
    await thinking_prefs.set_forced_thinking("self_hosted", "a", True)
    await thinking_prefs.set_forced_thinking("cloud", "a", True)
    data = await thinking_prefs.read_forced_thinking()
    assert data == {"cloud": ["a"], "self_hosted": ["a"]}
    await thinking_prefs.set_forced_thinking("self_hosted", "a", False)
    assert (await thinking_prefs.read_forced_thinking())["self_hosted"] == []

    path = Path(settings.STORAGE_DIR) / "settings" / "thinking_models.json"
    assert json.loads(path.read_text(encoding="utf-8"))["forced"]["cloud"] == ["a"]
    path.write_text("{壞掉", encoding="utf-8")
    assert await thinking_prefs.read_forced_thinking() == {"cloud": [], "self_hosted": []}

    with pytest.raises(ValueError):
        await thinking_prefs.set_forced_thinking("other", "a", True)


# ---------------------------------------------------------------------------
# T-72-06：API
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_api_t72_06(tmp_path, monkeypatch):
    async def no_probe(root, model_name, api_key):
        return None

    monkeypatch.setattr(ts, "_probe_self_hosted", no_probe)
    # /check 會用到資料庫（查 api_key_id），改用暫存 SQLite，不碰正式資料庫
    engine = create_async_engine(f"sqlite+aiosqlite:///{(tmp_path / 't72.db').as_posix()}", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_maker = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async def override_get_db():
        async with session_maker() as s:
            yield s

    app.dependency_overrides[get_db] = override_get_db
    try:
        await _api_t72_06_body()
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


async def _api_t72_06_body():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
        r = await client.get("/api/thinking-models/catalog")
        assert r.status_code == 200, r.text
        items = {i["model"]: i for i in r.json()["models"]}
        assert items["gemini-2.0-flash"]["supports_thinking"] is False
        assert items["claude-opus-5-5"]["off_effect"] == "locked"
        assert items["claude-sonnet-5-5"]["can_disable"] is True and items["claude-sonnet-5-5"]["off_effect"] == "off"
        assert items["gemini-2.5-flash"]["off_effect"] == "minimum"

        r = await client.put("/api/thinking-models/forced", json={"model": "gemini-2.0-flash", "scope": "cloud", "force": True})
        assert r.status_code == 422 and r.json()["detail"]["error"]["code"] == "THINKING_FORCE_UNSUPPORTED"
        r = await client.put("/api/thinking-models/forced", json={"model": "no-such-model", "scope": "cloud", "force": True})
        assert r.status_code == 422 and r.json()["detail"]["error"]["code"] == "THINKING_FORCE_UNKNOWN_MODEL"
        r = await client.put("/api/thinking-models/forced", json={"model": "x", "scope": "other", "force": True})
        assert r.status_code == 422

        r = await client.put("/api/thinking-models/forced", json={"model": "claude-opus-4-8", "scope": "cloud", "force": True})
        assert r.status_code == 200 and r.json() == {"cloud": ["claude-opus-4-8"], "self_hosted": []}
        r = await client.put("/api/thinking-models/forced", json={"model": "my-llama", "scope": "self_hosted", "force": True})
        assert r.json()["self_hosted"] == ["my-llama"]

        r = await client.get("/api/thinking-models/forced")
        assert r.json() == {"cloud": ["claude-opus-4-8"], "self_hosted": ["my-llama"]}

        r = await client.get("/api/thinking-models/catalog")
        items = {i["model"]: i for i in r.json()["models"]}
        assert items["claude-opus-4-8"]["forced"] is True and items["claude-opus-4-8"]["off_effect"] == "locked"

        r = await client.get("/api/thinking-models/check", params={"model": "my-llama", "base_url": LOCAL_URL})
        body = r.json()
        assert body["supports_thinking"] is True and body["forced"] is True and body["source"] == "user"

        # 取消勾選
        r = await client.put("/api/thinking-models/forced", json={"model": "my-llama", "scope": "self_hosted", "force": False})
        assert r.json()["self_hosted"] == []
        r = await client.get("/api/thinking-models/check", params={"model": "my-llama", "base_url": LOCAL_URL})
        assert r.json()["supports_thinking"] is False


# ---------------------------------------------------------------------------
# T-72-07：Live 呼叫參數
# ---------------------------------------------------------------------------

def test_live_call_kwargs_thinking_t72_07():
    from app.services.llm import build_live_call_kwargs

    info = {"litellm_model": "anthropic/claude-opus-5", "provider": "anthropic", "max_output_tokens": 128000}
    msgs = [{"role": "user", "content": "hi"}]
    off = build_live_call_kwargs(info, "anthropic/claude-opus-5", msgs, "k", thinking={"type": "disabled"})
    assert off["thinking"] == {"type": "disabled"} and "reasoning_effort" not in off
    plain = build_live_call_kwargs(info, "anthropic/claude-opus-5", msgs, "k")
    assert "thinking" not in plain
