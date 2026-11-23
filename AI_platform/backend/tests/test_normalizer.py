import pytest
from app.normalizer.message_normalizer import MessageNormalizer


def test_normalizer_merges_consecutive_roles():
    """驗證連續同角色訊息合併為一則"""
    raw = [
        {"role": "user", "content": "你好"},
        {"role": "user", "content": "我是小明"},
        {"role": "assistant", "content": "哈囉小明"},
        {"role": "user", "content": "請教一個問題"}
    ]
    normalized = MessageNormalizer.normalize(raw)

    assert len(normalized) == 3
    assert normalized[0]["role"] == "user"
    assert "你好\n\n我是小明" in normalized[0]["content"]
    assert normalized[1]["role"] == "assistant"
    assert normalized[2]["role"] == "user"


def test_normalizer_filters_failed_and_empty_assistant():
    """驗證過濾 failed 訊息與空 assistant 訊息"""
    raw = [
        {"role": "user", "content": "問題 A"},
        {"role": "assistant", "content": "", "status": "completed"},  # 空內容
        {"role": "assistant", "content": "錯誤發生", "status": "failed"},  # failed
        {"role": "assistant", "content": "半截內容", "status": "aborted"},  # aborted 有字保留
        {"role": "user", "content": "問題 B"}
    ]
    normalized = MessageNormalizer.normalize(raw)

    assert len(normalized) == 3
    assert normalized[0]["content"] == "問題 A"
    assert normalized[1]["content"] == "半截內容"
    assert normalized[2]["content"] == "問題 B"


def test_normalizer_ensures_starts_and_ends_with_user():
    """驗證首尾角色強制為 user (除去開頭的 assistant 或尾部多餘的 assistant)"""
    raw = [
        {"role": "assistant", "content": "我是前面的回答"},
        {"role": "user", "content": "我的問題"},
        {"role": "assistant", "content": "我的回答"}  # 尾部不是 user
    ]
    normalized = MessageNormalizer.normalize(raw)

    assert len(normalized) == 1
    assert normalized[0]["role"] == "user"
    assert normalized[0]["content"] == "我的問題"
