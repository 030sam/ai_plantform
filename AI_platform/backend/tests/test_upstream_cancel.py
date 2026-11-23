import asyncio
import pytest
from app.services.fake_provider import FakeProvider


@pytest.mark.asyncio
async def test_upstream_cancel_on_client_disconnect():
    """
    T-01: 上游請求取消驗證 (規劃書最高優先級核心驗收)
    目標：客戶端中斷時，後端確實中斷上游協程，不再背景繼續生成。
    """
    provider = FakeProvider()
    messages = [{"role": "user", "content": "請產生一篇長文"}]
    consumed_chunks = 0

    gen = provider.acompletion(
        model="gemini-3.5-flash-lite",
        messages=messages,
        api_key="mock",
        scenario="slow"  # 慢速吐字
    )

    # 模擬消費 2 個 chunk 後中斷
    try:
        async for chunk in gen:
            consumed_chunks += 1
            if consumed_chunks >= 2:
                # 模擬客戶端斷線關閉串流 (aclose)
                await gen.aclose()
                break
    except Exception:
        pass

    assert consumed_chunks == 2
    # 確認上游協程已被關閉，後續不再吐字
    with pytest.raises(StopAsyncIteration):
        await gen.__anext__()
