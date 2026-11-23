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
