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
    assert mg["litellm_model"] == "gemini/gemma-4-31b"

    # 3.8 / 3.6 / 3.5 系列
    m38 = service.get_model_info("gemini-3.8-flash")
    assert m38["litellm_model"] == "gemini/gemini-3.8-flash"
    m35 = service.get_model_info("gemini-3.5-flash-lite")
    assert m35["litellm_model"] == "gemini/gemini-3.5-flash-lite"

    # Agents
    mag = service.get_model_info("antigravity")
    assert mag["provider"] == "gemini"
    assert mag["litellm_model"] == "gemini/antigravity"

    # Claude 3.7
    mc = service.get_model_info("claude-3-7-sonnet")
    assert mc["provider"] == "anthropic"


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
