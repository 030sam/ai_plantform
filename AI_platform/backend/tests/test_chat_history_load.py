import datetime
from unittest.mock import patch

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.crypto import get_crypto_service
from app.core.database import Base, get_db
from app.main import app
from app.models.api_keys import APIKey
from app.models.chat_modes import ChatMode
from app.models.conversations import Conversation
from app.models.messages import Message
from app.services.context_window import ContextWindowService
from app.services.llm import LLMService


@pytest.mark.asyncio
async def test_chat_loads_history_normalizes_file_blocks_and_applies_window_tp2_26(tmp_path):
    """
    T-P2-26 (Q31-A):
    驗證多輪對話時 POST /api/conversations/{id}/chat：
    1. 從資料庫載入先前歷史訊息（舊版只送當前一則的行為會讓此測試失敗）
    2. 帶入 ChatMode system_prompt
    3. 過濾 status=failed 訊息、保留有文字的 status=aborted 訊息
    4. file 區塊僅轉為文字佔位（[附件：xxx.pdf]），不含任何抽取全文或檔案路徑
    5. 超過模型 80% 上下文時由滑動視窗裁切較舊歷史，並保留 system 與最新提問
    """
    db_file = tmp_path / "chat_history_load_test.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file.as_posix()}", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_maker = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async def override_get_db():
        async with session_maker() as s:
            yield s

    app.dependency_overrides[get_db] = override_get_db

    try:
        async with session_maker() as seed_db:
            key = APIKey(
                alias="測試Gemini",
                provider="gemini",
                encrypted_key=get_crypto_service().encrypt("AIzaTestHistoryKey123456"),
                key_last4="3456",
                billing_mode="free",
            )
            mode = ChatMode(
                name="嚴謹助手",
                system_prompt="你是嚴謹的助手，務必參考先前的對話脈絡。",
            )
            seed_db.add_all([key, mode])
            await seed_db.commit()
            await seed_db.refresh(key)
            await seed_db.refresh(mode)

            conv = Conversation(title="歷史載入測試", mode_id=mode.id)
            seed_db.add(conv)
            await seed_db.commit()
            await seed_db.refresh(conv)

            now = datetime.datetime.now(datetime.timezone.utc)
            seed_db.add_all([
                Message(
                    conversation_id=conv.id,
                    role="user",
                    status="completed",
                    content_blocks=[
                        {"type": "text", "text": "我叫小明，請看這份附件"},
                        {
                            "type": "file",
                            "attachment_id": 12,
                            "mime_type": "application/pdf",
                            "filename": "季度報告.pdf",
                        },
                    ],
                    api_key_id=key.id,
                    model="gemini-3.5-flash-lite",
                    created_at=now,
                ),
                Message(
                    conversation_id=conv.id,
                    role="assistant",
                    status="completed",
                    content_blocks=[{"type": "text", "text": "你好小明，我已經收到年度摘要重點。"}],
                    api_key_id=key.id,
                    model="gemini-3.5-flash-lite",
                    created_at=now,
                ),
                Message(
                    conversation_id=conv.id,
                    role="assistant",
                    status="failed",
                    content_blocks=[{"type": "text", "text": "SHOULD_BE_FILTERED_FAILED_MSG"}],
                    api_key_id=key.id,
                    model="gemini-3.5-flash-lite",
                    created_at=now,
                ),
                Message(
                    conversation_id=conv.id,
                    role="assistant",
                    status="aborted",
                    content_blocks=[{"type": "text", "text": "補充說明到一半"}],
                    api_key_id=key.id,
                    model="gemini-3.5-flash-lite",
                    created_at=now,
                ),
            ])
            await seed_db.commit()

        captured_calls = []

        async def spy_stream_chat(self, model_name, messages, decrypted_api_key, base_url=None, scenario="normal", **kwargs):
            captured_calls.append({"model": model_name, "messages": messages})
            yield {"choices": [{"delta": {"content": "你叫小明！"}}], "usage": None}
            yield {"choices": [], "usage": {"prompt_tokens": 50, "completion_tokens": 5}}

        with patch("app.api.chat.AsyncSessionLocal", side_effect=session_maker), \
             patch.object(LLMService, "stream_chat", new=spy_stream_chat):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                # 也驗證 ChatRequest 支援 file 型別 content_block
                resp = await client.post(
                    f"/api/conversations/{conv.id}/chat",
                    json={
                        "content_blocks": [
                            {"type": "text", "text": "請問我叫什麼名字？"},
                            {
                                "type": "file",
                                "attachment_id": 15,
                                "mime_type": "application/pdf",
                                "filename": "補充資料.pdf",
                            },
                        ],
                        "api_key_id": key.id,
                        "model": "gemini-3.5-flash-lite",
                    },
                )
                assert resp.status_code == 200
                assert "你叫小明！" in resp.text

        assert len(captured_calls) == 1
        sent_messages = captured_calls[0]["messages"]

        # 必須包含 system prompt + 先前多輪歷史（不是只有最後一則）
        assert sent_messages[0]["role"] == "system"
        assert "你是嚴謹的助手" in sent_messages[0]["content"]
        assert len(sent_messages) >= 4

        joined_all = "\n".join(m["content"] for m in sent_messages)
        assert "我叫小明" in joined_all
        assert "[附件：季度報告.pdf]" in joined_all
        assert "你好小明，我已經收到年度摘要重點。" in joined_all
        assert "補充說明到一半" in joined_all
        assert "SHOULD_BE_FILTERED_FAILED_MSG" not in joined_all
        assert "請問我叫什麼名字？" in sent_messages[-1]["content"]
        assert "[附件：補充資料.pdf]" in sent_messages[-1]["content"]
        assert sent_messages[-1]["role"] == "user"

        # 驗證滑動視窗在超長歷史時會裁切最舊訊息但保留 system + 最新輪
        with patch.object(ContextWindowService, "get_token_limit", return_value=80):
            captured_calls.clear()
            with patch("app.api.chat.AsyncSessionLocal", side_effect=session_maker), \
                 patch.object(LLMService, "stream_chat", new=spy_stream_chat):
                async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                    resp2 = await client.post(
                        f"/api/conversations/{conv.id}/chat",
                        json={
                            "content_blocks": [{"type": "text", "text": "最後一個短問題"}],
                            "api_key_id": key.id,
                            "model": "gemini-3.5-flash-lite",
                        },
                    )
                    assert resp2.status_code == 200

        windowed_sent = captured_calls[0]["messages"]
        assert windowed_sent[0]["role"] == "system"
        assert windowed_sent[-1]["role"] == "user"
        assert "最後一個短問題" in windowed_sent[-1]["content"]
        assert "我叫小明，請看這份附件" not in "\n".join(m["content"] for m in windowed_sent)
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()
