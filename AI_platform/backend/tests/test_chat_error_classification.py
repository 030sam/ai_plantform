import pytest
from app.api.chat import classify_chat_error
from app.services.fake_provider import FakeProviderError


def test_classify_fake_provider_error():
    # T-11 / P1-27: 無真實計數時不應回傳編造的 local_estimate 或 suspected_windows
    err = FakeProviderError("Resource exhausted", status_code=429, error_code="RATE_LIMITED", retry_after=30)
    result = classify_chat_error(err, model_name="gemini-2.5-flash", api_key_alias="MyKey")
    assert result["code"] == "RATE_LIMITED"
    assert result["http_status"] == 429
    assert result["retry_after_seconds"] == 30
    assert result["provider"] == "gemini"
    assert result["suspected_windows"] == []
    assert result["local_estimate"] is None

    # 帶入 rate_limiter 真實本機計數時應如實呈現
    result_real = classify_chat_error(
        err,
        model_name="gemini-2.5-flash",
        api_key_alias="MyKey",
        local_estimate={"rpm": 5, "tpm": 4200, "rpd": 19},
        suspected_windows=["rpm"],
    )
    assert result_real["local_estimate"] == {"rpm": 5, "tpm": 4200, "rpd": 19}
    assert result_real["suspected_windows"] == ["rpm"]


def test_classify_auth_failed_and_secret_masking():
    # 測試 AUTH_FAILED 以及金鑰遮罩 (防止洩漏)
    secret_key = "AIzaSySecretApiKey1234567890"
    raw_error = Exception(f"Invalid API Key: {secret_key}")
    result = classify_chat_error(raw_error, model_name="gemini-2.5-flash", api_key_alias="MyKey", decrypted_key=secret_key)
    
    assert result["code"] == "AUTH_FAILED"
    assert result["http_status"] == 401
    assert secret_key not in result["upstream_message"]
    assert "[MASKED" in result["upstream_message"]


def test_classify_model_not_found():
    # 測試 MODEL_NOT_FOUND (例如 404 或 模型不存在)
    raw_error = Exception("models/gemini-invalid-model is not found for API version v1beta")
    setattr(raw_error, "status_code", 404)
    result = classify_chat_error(raw_error, model_name="gemini-invalid-model", api_key_alias="MyKey")
    assert result["code"] == "MODEL_NOT_FOUND"
    assert result["http_status"] == 404
    assert "模型不存在" in result["message"]


def test_classify_timeout_and_network_error():
    # 測試 TIMEOUT
    timeout_err = Exception("Request timed out after 30.0s")
    setattr(timeout_err, "status_code", 408)
    res_timeout = classify_chat_error(timeout_err, model_name="claude-3-5-sonnet", api_key_alias="ClaudeKey")
    assert res_timeout["code"] == "TIMEOUT"
    assert res_timeout["provider"] == "anthropic"

    # 測試 NETWORK_ERROR
    conn_err = Exception("Connection error: Failed to establish a new connection")
    res_conn = classify_chat_error(conn_err, model_name="claude-3-5-sonnet", api_key_alias="ClaudeKey")
    assert res_conn["code"] == "NETWORK_ERROR"


def test_classify_retry_after_parsing_from_message():
    # 測試從本文解析 retry_after
    msg_err = Exception("Rate limit exceeded. Please retry after 45 seconds")
    setattr(msg_err, "status_code", 429)
    result = classify_chat_error(msg_err, model_name="gemini-2.5-flash", api_key_alias="MyKey")
    assert result["code"] == "RATE_LIMITED"
    assert result["retry_after_seconds"] == 45


def test_message_truncation():
    # 測試超長字串截斷
    huge_msg = Exception("A" * 1000)
    result = classify_chat_error(huge_msg, model_name="gemini-2.5-flash", api_key_alias="MyKey")
    assert len(result["upstream_message"]) <= 520
    assert "... (truncated)" in result["upstream_message"]


def test_classify_bad_request_error():
    # 測試 LLM Provider NOT provided 錯誤分類為 INVALID_REQUEST
    bad_err = Exception("LLM Provider NOT provided. Pass in the LLM provider you are trying to call. You passed model=gemini-3.6-flash")
    setattr(bad_err, "status_code", 400)
    result = classify_chat_error(bad_err, model_name="gemini-3.6-flash", api_key_alias="MyKey")
    assert result["code"] == "INVALID_REQUEST"
    assert result["http_status"] == 400


def test_classify_masks_custom_base_url():
    """P1-32: 錯誤訊息中若含自架 base_url，須遮罩不外洩。"""
    err = Exception("Failed connecting to http://192.168.1.99:1235/v1/chat/completions")
    result = classify_chat_error(
        err,
        model_name="google/gemma-4-e2b",
        api_key_alias="自架 API",
        base_url="http://192.168.1.99:1235/v1",
    )
    assert "http://192.168.1.99:1235/v1" not in result["upstream_message"]
    assert "[MASKED_URL]" in result["upstream_message"]
