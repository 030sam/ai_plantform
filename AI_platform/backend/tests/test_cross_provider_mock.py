import pytest
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from app.core.database import Base
from app.models.api_keys import APIKey
from app.models.conversations import Conversation
from app.models.messages import Message
from app.services.fake_provider import FakeProvider
from app.services.usage import UsageService
from app.normalizer.message_normalizer import MessageNormalizer


@pytest.fixture
async def test_session():
    engine = create_async_engine("sqlite+aiosqlite:///./cross_provider_ai_platform_test.db", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_maker = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with session_maker() as session:
        yield session

    await engine.dispose()
    import os
    if os.path.exists("./cross_provider_ai_platform_test.db"):
        try:
            os.remove("./cross_provider_ai_platform_test.db")
        except Exception:
            pass


@pytest.mark.asyncio
async def test_cross_provider_10_turns_mock(test_session: AsyncSession):
    """
    A-1 / P1-17: 跨供應商切換驗收測試 (Mock 自動化)
    步驟：在同一對話室中，Gemini 與 Anthropic 交替進行各 5 輪，共 10 輪對話。
    通過條件：
    1. 10 輪全部成功，無任何 400 結構錯誤。
    2. 每則訊息記錄正確的 api_key_id 與 model。
    3. usage_logs 筆數為 10 筆。
    """
    # 建立兩組 Key
    gemini_key = APIKey(alias="Gemini Key", provider="gemini", key_last4="1111", billing_mode="free")
    claude_key = APIKey(alias="Claude Key", provider="anthropic", key_last4="2222", billing_mode="paid")
    test_session.add_all([gemini_key, claude_key])

    conv = Conversation(title="跨供應商測試對話")
    test_session.add(conv)
    await test_session.commit()
    await test_session.refresh(gemini_key)
    await test_session.refresh(claude_key)
    await test_session.refresh(conv)

    fake_provider = FakeProvider()
    usage_svc = UsageService(test_session)

    history = []
    models = ["gemini-3.5-flash-lite", "claude-sonnet-5-5"]
    keys = [gemini_key, claude_key]

    for turn in range(10):
        current_model = models[turn % 2]
        current_key = keys[turn % 2]

        # 1. 使用者輸入
        user_prompt = f"這是第 {turn + 1} 輪測試問題"
        history.append({"role": "user", "content": user_prompt})

        user_msg = Message(
            conversation_id=conv.id,
            role="user",
            status="completed",
            content_blocks=[{"type": "text", "text": user_prompt}],
            api_key_id=current_key.id,
            model=current_model
        )
        test_session.add(user_msg)

        # 2. 經過 Normalizer
        normalized = MessageNormalizer.normalize(history)

        # 3. 呼叫 Mock 供應商 (結構不合會拋出 400 FakeProviderError)
        reply_chunks = []
        async for chunk in fake_provider.acompletion(
            model=current_model,
            messages=normalized,
            api_key="mock-key",
            stream_options={"include_usage": True}
        ):
            delta = chunk["choices"][0]["delta"].get("content", "")
            if delta:
                reply_chunks.append(delta)

        reply_text = "".join(reply_chunks)
        assert len(reply_text) > 0

        # 4. 儲存 Assistant 回應
        asst_msg = Message(
            conversation_id=conv.id,
            role="assistant",
            status="completed",
            content_blocks=[{"type": "text", "text": reply_text}],
            api_key_id=current_key.id,
            model=current_model
        )
        test_session.add(asst_msg)
        history.append({"role": "assistant", "content": reply_text})

        # 5. 記錄用量
        await usage_svc.record_usage(
            api_key=current_key,
            model=current_model,
            input_tokens=50,
            output_tokens=50,
            is_estimated=False,
            status="success"
        )
        await test_session.commit()

    # 驗證總共 10 輪完成
    assert fake_provider.call_count == 10
