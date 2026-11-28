import pytest
from app.services.context_window import ContextWindowService


def test_context_window_sliding():
    """T-07: 驗證滑動視窗保留 System Prompt 與裁切舊訊息"""
    service = ContextWindowService()
    
    # 建立多輪對話
    messages = [
        {"role": "user", "content": "第一問"},
        {"role": "assistant", "content": "第一答"},
        {"role": "user", "content": "第二問"},
        {"role": "assistant", "content": "第二答"},
        {"role": "user", "content": "最新問題"}
    ]

    res = service.apply_sliding_window(
        messages=messages,
        model_name="gemini-3.5-flash-lite",
        system_prompt="你是一位助手"
    )

    # 驗證 System Prompt 位於第一位
    assert res[0]["role"] == "system"
    assert res[0]["content"] == "你是一位助手"

    # 驗證最後一則為最新問題
    assert res[-1]["role"] == "user"
    assert res[-1]["content"] == "最新問題"


def test_context_window_custom_base_url_limit():
    """驗證指定自架 API base_url 時，無前綴的自建模型可取得 131072 * 0.8 上限而非退回 8000"""
    service = ContextWindowService()

    default_unknown = service.get_token_limit("my-local-model")
    custom_limit = service.get_token_limit("qwen2.5:14b", base_url="http://127.0.0.1:11434/v1")

    assert default_unknown == 8000
    assert custom_limit == int(131072 * 0.8)
