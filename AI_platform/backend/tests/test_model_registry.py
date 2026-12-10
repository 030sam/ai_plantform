import pytest
from app.services.llm import LLMService, MODEL_REGISTRY


def test_model_registry_contains_newest_models():
    service = LLMService()

    # 4 系列
    m4 = service.get_model_info("gemini-4-hydrogen")
    assert m4["provider"] == "gemini"
    assert m4["litellm_model"] == "gemini/gemini-4-hydrogen"

    # Gemma 系列
    mg = service.get_model_info("gemma-4-31b")
    assert mg["provider"] == "gemini"
    # D-061：Gemini API 的實際模型代碼是 gemma-4-31b-it（畫面上的名稱維持 gemma-4-31b）
    assert mg["litellm_model"] == "gemini/gemma-4-31b-it"
    # get_model_info 只回傳執行期欄位；supports_vision 由 load_vision_flags 另外讀（D-042）
    from app.services.model_registry import load_vision_flags

    assert load_vision_flags()["gemma-4-31b"] is True
    mg26 = service.get_model_info("gemma-4-26b")
    assert mg26["litellm_model"] == "gemini/gemma-4-26b-a4b-it"

    # 3.8 / 3.6 / 3.5 系列
    m38 = service.get_model_info("gemini-3.8-flash")
    assert m38["litellm_model"] == "gemini/gemini-3.8-flash"
    m35 = service.get_model_info("gemini-3.5-flash-lite")
    assert m35["litellm_model"] == "gemini/gemini-3.5-flash-lite"

    # Agents
    mag = service.get_model_info("antigravity")
    assert mag["provider"] == "gemini"
    assert mag["litellm_model"] == "gemini/antigravity"

    # Claude（D-061：Claude 3.x 已被 Anthropic 停用，從註冊表移除）
    mc = service.get_model_info("claude-sonnet-5-5")
    assert mc["provider"] == "anthropic"
    assert mc["litellm_model"] == "anthropic/claude-sonnet-5-5"
    assert "claude-3-7-sonnet" not in MODEL_REGISTRY
    # D-062：加入 Anthropic 目前可用的所有 Claude 模型
    vision_flags = load_vision_flags()
    for cid in (
        "claude-fable-5-2", "claude-mythos-5-2", "claude-fable-5-1", "claude-mythos-5-1",
        "claude-fable-5", "claude-mythos-5", "claude-opus-5-5", "claude-opus-5",
        "claude-opus-4-8", "claude-opus-4-7", "claude-opus-4-6", "claude-sonnet-5",
        "claude-sonnet-4-6", "claude-haiku-5-5", "claude-haiku-4-5",
    ):
        info = service.get_model_info(cid)
        assert info["provider"] == "anthropic", cid
        assert info["litellm_model"] == f"anthropic/{cid}", cid
        assert vision_flags[cid] is True, cid
        assert info["max_output_tokens"] <= info["context_window"], cid
    assert service.get_model_info("claude-haiku-4-5")["max_output_tokens"] == 64000


def test_model_registry_dynamic_prefix_fallback():
    service = LLMService()
    # 任何未來新的 gemini 或 claude 模型皆自動附帶正確供應商與前綴
    info_gemini = service.get_model_info("gemini-5-preview")
    assert info_gemini["provider"] == "gemini"
    assert info_gemini["litellm_model"] == "gemini/gemini-5-preview"

    info_claude = service.get_model_info("claude-4-sonnet")
    assert info_claude["provider"] == "anthropic"
    assert info_claude["litellm_model"] == "anthropic/claude-4-sonnet"


def test_model_registry_self_hosted_base_url():
    service = LLMService()
    # 自架 API 未指定供應商前綴時，自動加上 openai/ 以相容 Ollama/vLLM/LM Studio
    info_self = service.get_model_info("qwen2.5:14b", base_url="http://127.0.0.1:11434/v1")
    assert info_self["provider"] == "openai"
    assert info_self["litellm_model"] == "openai/qwen2.5:14b"

    # 若已明確指定 LiteLLM 前綴 (如 ollama/)，則完整保留
    info_ollama = service.get_model_info("ollama/llama3.3", base_url="http://127.0.0.1:11434")
    assert info_ollama["provider"] == "ollama"
    assert info_ollama["litellm_model"] == "ollama/llama3.3"

    # 自架 LM Studio 常見帶組織與 gemma 關鍵字的名稱 (google/gemma-4-e2b)，不應誤判為 Google AI Studio gemini/
    info_lm_studio = service.get_model_info("google/gemma-4-e2b", base_url="http://localhost:1235/v1")
    assert info_lm_studio["provider"] == "openai"
    assert info_lm_studio["litellm_model"] == "openai/google/gemma-4-e2b"

    info_gemma_unprefixed = service.get_model_info("gemma-4-e2b", base_url="http://localhost:1235/v1")
    assert info_gemma_unprefixed["provider"] == "openai"
    assert info_gemma_unprefixed["litellm_model"] == "openai/gemma-4-e2b"


def test_classify_chat_error_respects_custom_base_url():
    from app.api.chat import classify_chat_error

    err_info = classify_chat_error(
        e=ConnectionError("Connection error to localhost:1235"),
        model_name="google/gemma-4-e2b",
        api_key_alias="自架 API",
        base_url="http://localhost:1235/v1",
    )
    assert err_info["provider"] == "openai"
    assert err_info["code"] == "NETWORK_ERROR"
