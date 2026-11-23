import pytest
import socket
from app.services.fake_provider import FakeProvider, FakeProviderError


@pytest.mark.asyncio
async def test_fake_provider_normal_streaming():
    """驗證 FakeProvider 正常串流吐字與 usage 統計"""
    print("\n[DEBUG] START test_fake_provider_normal_streaming")
    provider = FakeProvider()
    messages = [{"role": "user", "content": "你好"}]
    chunks = []
    has_usage = False

    print("[DEBUG] Calling acompletion")
    async for chunk in provider.acompletion(
        model="gemini-3.5-flash-lite",
        messages=messages,
        api_key="fake-key",
        stream_options={"include_usage": True}
    ):
        print(f"[DEBUG] Got chunk: {chunk}")
        delta = chunk["choices"][0]["delta"].get("content", "")
        if delta:
            chunks.append(delta)
        if "usage" in chunk:
            has_usage = True
            assert chunk["usage"]["total_tokens"] > 0

    print("[DEBUG] Loop finished")
    full_text = "".join(chunks)
    assert len(full_text) > 0
    assert has_usage is True
    assert provider.call_count == 1
    print("[DEBUG] DONE test_fake_provider_normal_streaming")


@pytest.mark.asyncio
async def test_fake_provider_429_scenario():
    """驗證 FakeProvider 模擬 429 Rate Limit 情境"""
    provider = FakeProvider()
    messages = [{"role": "user", "content": "你好"}]

    with pytest.raises(FakeProviderError) as exc_info:
        async for _ in provider.acompletion(
            model="gemini-3.5-flash-lite",
            messages=messages,
            api_key="fake-key",
            scenario="429"
        ):
            pass

    assert exc_info.value.status_code == 429
    assert exc_info.value.retry_after == 15


@pytest.mark.asyncio
async def test_fake_provider_rejects_invalid_structure():
    """驗證 FakeProvider 能拒絕不合格訊息結構 (模擬上游 400 邊界)"""
    provider = FakeProvider()
    # 連續兩則相同角色
    invalid_messages = [
        {"role": "user", "content": "第一句"},
        {"role": "user", "content": "第二句"}
    ]

    with pytest.raises(FakeProviderError) as exc_info:
        async for _ in provider.acompletion(
            model="gemini-3.5-flash-lite",
            messages=invalid_messages,
            api_key="fake-key"
        ):
            pass

    assert exc_info.value.status_code == 400
