"""
P-13：模型註冊表改由 AI_platform/config/model_registry.json 載入，
以及自架模型不再固定送 max_tokens 的測試。全部為本機資料，不發出任何網路請求（硬性規範 #14）。
"""
import json

import pytest

from app.services import llm as llm_mod
from app.services.llm import (
    ANTHROPIC_FALLBACK_MAX_TOKENS,
    MODEL_REGISTRY,
    LLMService,
    build_live_call_kwargs,
)
from app.services.model_registry import (
    ModelRegistryError,
    default_registry_path,
    load_model_registry,
)


def _write_registry(tmp_path, models, schema_version=1):
    p = tmp_path / "model_registry.json"
    p.write_text(
        json.dumps({"schema_version": schema_version, "models": models}, ensure_ascii=False),
        encoding="utf-8",
    )
    return p


GOOD_ENTRY = {
    "litellm_model": "gemini/gemini-test",
    "provider": "gemini",
    "context_window": 1000,
    "max_output_tokens": 100,
    "default_thinking": None,
}


# ---------- 設定檔載入 ----------

def test_registry_file_exists_and_loads():
    assert default_registry_path().exists()
    reg = load_model_registry()
    assert reg == MODEL_REGISTRY
    # D-034 校正後的值原封不動搬到設定檔
    assert reg["gemini-3.5-flash-lite"] == {
        "litellm_model": "gemini/gemini-3.5-flash-lite",
        "provider": "gemini",
        "context_window": 1_048_576,
        "max_output_tokens": 65_536,
        "default_thinking": None,
    }
    assert reg["claude-sonnet-5-5"]["context_window"] == 200_000


def test_registry_drops_readme_fields():
    """group、note 只供閱讀，不會出現在程式使用的資料裡。"""
    for info in MODEL_REGISTRY.values():
        assert set(info) == {"litellm_model", "provider", "context_window", "max_output_tokens", "default_thinking"}


def test_registry_entries_are_valid():
    for name, info in MODEL_REGISTRY.items():
        assert "/" in info["litellm_model"], name
        assert 0 < info["max_output_tokens"] <= info["context_window"], name


def test_missing_file_raises(tmp_path):
    with pytest.raises(ModelRegistryError, match="找不到模型註冊表"):
        load_model_registry(tmp_path / "nope.json")


def test_broken_json_raises(tmp_path):
    p = tmp_path / "model_registry.json"
    p.write_text("{ not json", encoding="utf-8")
    with pytest.raises(ModelRegistryError, match="無法解析"):
        load_model_registry(p)


def test_unsupported_schema_version_raises(tmp_path):
    p = _write_registry(tmp_path, {"m": GOOD_ENTRY}, schema_version=2)
    with pytest.raises(ModelRegistryError, match="schema_version"):
        load_model_registry(p)


def test_empty_models_raises(tmp_path):
    p = _write_registry(tmp_path, {})
    with pytest.raises(ModelRegistryError, match="非空"):
        load_model_registry(p)


def test_litellm_model_without_prefix_raises_with_model_name(tmp_path):
    p = _write_registry(tmp_path, {"my-model": {**GOOD_ENTRY, "litellm_model": "gemini-test"}})
    with pytest.raises(ModelRegistryError, match="my-model"):
        load_model_registry(p)


@pytest.mark.parametrize("bad", [0, -1, "1000", 1.5, True, None])
def test_non_positive_int_limits_raise(tmp_path, bad):
    p = _write_registry(tmp_path, {"m": {**GOOD_ENTRY, "context_window": bad}})
    with pytest.raises(ModelRegistryError, match="context_window"):
        load_model_registry(p)


def test_output_larger_than_context_raises(tmp_path):
    p = _write_registry(tmp_path, {"m": {**GOOD_ENTRY, "max_output_tokens": 2000}})
    with pytest.raises(ModelRegistryError, match="不可大於"):
        load_model_registry(p)


def test_get_model_info_returns_copy():
    info = LLMService().get_model_info("gemini-3.5-flash-lite")
    info["max_output_tokens"] = 1
    assert MODEL_REGISTRY["gemini-3.5-flash-lite"]["max_output_tokens"] == 65_536


# ---------- 查無模型時讀 LiteLLM 內附資料（E1） ----------

def test_unregistered_model_uses_litellm_limits(monkeypatch):
    import litellm

    monkeypatch.setattr(
        litellm,
        "model_cost",
        {"gemini/gemini-9-test": {"max_input_tokens": 500_000, "max_output_tokens": 32_000}},
    )
    info = LLMService().get_model_info("gemini-9-test")
    assert info["provider"] == "gemini"
    assert info["context_window"] == 500_000
    assert info["max_output_tokens"] == 32_000


def test_litellm_output_misprint_is_ignored(monkeypatch):
    """LiteLLM 輸出上限寫成與輸入相同（D-034 發現的誤植）時，不採用輸出值。"""
    import litellm

    monkeypatch.setattr(
        litellm,
        "model_cost",
        {"gemini/gemini-9-test": {"max_input_tokens": 1_048_576, "max_output_tokens": 1_048_576}},
    )
    info = LLMService().get_model_info("gemini-9-test")
    assert info["context_window"] == 1_048_576
    assert info["max_output_tokens"] == 8192


def test_unregistered_model_without_litellm_data_keeps_defaults(monkeypatch):
    import litellm

    monkeypatch.setattr(litellm, "model_cost", {})
    info = LLMService().get_model_info("claude-9-test")
    assert info["context_window"] == 200_000
    assert info["max_output_tokens"] == 8192


def test_registry_wins_over_litellm(monkeypatch):
    import litellm

    monkeypatch.setattr(
        litellm,
        "model_cost",
        {"gemini/gemini-3.5-flash-lite": {"max_input_tokens": 999, "max_output_tokens": 99}},
    )
    info = LLMService().get_model_info("gemini-3.5-flash-lite")
    assert info["context_window"] == 1_048_576
    assert info["max_output_tokens"] == 65_536


def test_self_hosted_does_not_read_litellm(monkeypatch):
    import litellm

    monkeypatch.setattr(
        litellm,
        "model_cost",
        {"openai/qwen2.5:14b": {"max_input_tokens": 999, "max_output_tokens": 99}},
    )
    info = LLMService().get_model_info("qwen2.5:14b", base_url="http://127.0.0.1:1234/v1")
    assert info["context_window"] == llm_mod.SELF_HOSTED_CONTEXT_WINDOW
    assert info["max_output_tokens"] is None


# ---------- Live 呼叫參數（只組參數，不呼叫模型） ----------

def test_self_hosted_call_omits_max_tokens():
    """P-13：自架端點不再固定送 8192，避免 LM Studio 等模型回答被截斷。"""
    svc = LLMService()
    info = svc.get_model_info("google/gemma-4-e2b", base_url="http://localhost:1234/v1")
    kwargs = build_live_call_kwargs(
        info, info["litellm_model"], [{"role": "user", "content": "hi"}], "k", base_url="http://localhost:1234/v1"
    )
    assert "max_tokens" not in kwargs
    assert kwargs["base_url"] == "http://localhost:1234/v1"
    assert kwargs["num_retries"] == 0
    assert kwargs["api_key"] == "k"


def test_self_hosted_anthropic_still_sends_max_tokens():
    """Anthropic 必須帶 max_tokens（E6），走自訂網址時也一樣。"""
    svc = LLMService()
    info = svc.get_model_info("anthropic/claude-x", base_url="http://proxy.local/v1")
    kwargs = build_live_call_kwargs(info, info["litellm_model"], [], "k", base_url="http://proxy.local/v1")
    assert kwargs["max_tokens"] == ANTHROPIC_FALLBACK_MAX_TOKENS


def test_registry_model_call_uses_registry_max_tokens():
    svc = LLMService()
    info = svc.get_model_info("claude-sonnet-5-5")
    kwargs = build_live_call_kwargs(info, info["litellm_model"], [], "k")
    assert kwargs["max_tokens"] == 128_000
    assert "base_url" not in kwargs
