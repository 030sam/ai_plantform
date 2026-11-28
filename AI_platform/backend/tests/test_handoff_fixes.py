"""
HANDOFF.md §6 P-01 ~ P-09 全面修復整合驗證測試
覆蓋：
- P-01: 聊天客戶端斷線時明確呼叫 stream.aclose() 並紀錄 aborted
- P-02: CancelledError / GeneratorExit 時訊息與 usage_logs 必須為 aborted，絕非 completed
- P-03: 上游卡住 (hang) 無回應時仍可立即偵測斷線並取消上游
- P-04: 初始 Assistant 占位 status="streaming"、Normalizer 忽略 streaming、啟動清理轉為 aborted
- P-05: Message / UsageLog / ModelPricing 支援 > 64 字元長模型名稱與 Alembic 0003 遷移檢查
- P-06: 指定儲存的 API Key 時禁止請求端 base_url 覆蓋金鑰端點（防金鑰外洩）
- P-07: Conversation.messages 採 lazy="noload" 且刪除對話乾淨清除所有訊息
- P-09: 一般聊天送出前以 check_projected_quota 計入本次請求預估 Token
"""
import asyncio
from unittest.mock import patch

import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.crypto import get_crypto_service
from app.core.database import Base, get_db
from app.main import app, cleanup_stale_streaming_messages
from app.models.api_keys import APIKey
from app.models.conversations import Conversation
from app.models.messages import Message
from app.models.model_pricing import ModelPricing
from app.models.usage_logs import UsageLog
from app.normalizer.message_normalizer import MessageNormalizer
from app.services.fake_provider import FakeProvider


class _AsyncSessionAdapter:
    def __init__(self, session_factory):
        self._s = session_factory()

    def add(self, instance):
        self._s.add(instance)

    def add_all(self, instances):
        self._s.add_all(instances)

    async def get(self, entity, ident):
        return self._s.get(entity, ident)

    async def execute(self, statement):
        return self._s.execute(statement)

    async def delete(self, instance):
        self._s.delete(instance)

    async def commit(self):
        self._s.commit()

    async def refresh(self, instance):
        self._s.refresh(instance)

    async def close(self):
        self._s.close()

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        self._s.close()


@pytest.fixture
def test_db():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        echo=False,
    )
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    adapter = _AsyncSessionAdapter(SessionLocal)
    try:
        yield adapter, (lambda: _AsyncSessionAdapter(SessionLocal)), SessionLocal
    finally:
        adapter._s.close()
        engine.dispose()


@pytest.mark.asyncio
async def test_chat_hang_disconnect_closes_upstream_and_marks_aborted_p01_p02_p03(test_db):
    """P-01 + P-02 + P-03: 上游卡住時斷線能立即中止、呼叫 stream.aclose()，並寫入 aborted。"""
    session, session_maker, _ = test_db

    async def override_get_db():
        async with session_maker() as s:
            yield s

    app.dependency_overrides[get_db] = override_get_db
    try:
        key_obj = APIKey(
            alias="MockGemini",
            provider="gemini",
            encrypted_key=get_crypto_service().encrypt("AIzaFakeKey1234"),
            key_last4="1234",
            billing_mode="free",
        )
        conv = Conversation(title="斷線測試對話")
        session.add_all([key_obj, conv])
        await session.commit()
        await session.refresh(key_obj)
        await session.refresh(conv)

        fake_provider = FakeProvider()
        observed_statuses_during_stream = []

        async def mock_stream_chat(self, model_name, messages, decrypted_api_key, base_url=None, scenario="normal", **kwargs):
            # 在上游剛開始生成前檢查 DB 內 assistant 佔位是否已先為 status="streaming" (P-04)
            async with session_maker() as check_s:
                rows = (await check_s.execute(select(Message).where(Message.role == "assistant"))).scalars().all()
                observed_statuses_during_stream.extend(r.status for r in rows)
            async for chunk in fake_provider.acompletion(
                model=model_name,
                messages=messages,
                api_key=decrypted_api_key,
                scenario="hang",
                chunk_delay=15.0,
            ):
                yield chunk

        poll_counter = 0

        async def mock_is_disconnected(self):
            nonlocal poll_counter
            poll_counter += 1
            return poll_counter >= 3

        with patch("app.api.chat.AsyncSessionLocal", side_effect=session_maker), \
             patch("app.api.chat.LLMService.stream_chat", mock_stream_chat), \
             patch("fastapi.Request.is_disconnected", mock_is_disconnected):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                resp = await asyncio.wait_for(
                    client.post(
                        f"/api/conversations/{conv.id}/chat",
                        json={
                            "content_blocks": [{"type": "text", "text": "測試卡住斷線"}],
                            "api_key_id": key_obj.id,
                            "model": "gemini-3.5-flash-lite",
                        },
                    ),
                    timeout=3.0,
                )
                assert resp.status_code == 200
                assert "event: done" not in resp.text

        assert observed_statuses_during_stream == ["streaming"]
        assert fake_provider.is_cancelled is True

        async with session_maker() as verify_s:
            asst_msgs = (
                await verify_s.execute(
                    select(Message).where(Message.conversation_id == conv.id, Message.role == "assistant")
                )
            ).scalars().all()
            assert len(asst_msgs) == 1
            assert asst_msgs[0].status == "aborted"

            logs = (await verify_s.execute(select(UsageLog))).scalars().all()
            assert len(logs) == 1
            assert logs[0].status == "aborted"
            assert logs[0].is_estimated is True
            assert logs[0].http_status == 499
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_chat_cancelled_error_marks_aborted_not_completed_p02(test_db):
    """P-02: 上游或串流任務拋出 asyncio.CancelledError 時，不可誤標 completed/success。"""
    session, session_maker, _ = test_db

    async def override_get_db():
        async with session_maker() as s:
            yield s

    app.dependency_overrides[get_db] = override_get_db
    try:
        key_obj = APIKey(
            alias="CancelKey",
            provider="gemini",
            encrypted_key=get_crypto_service().encrypt("AIzaCancel5678"),
            key_last4="5678",
            billing_mode="free",
        )
        conv = Conversation(title="取消狀態測試")
        session.add_all([key_obj, conv])
        await session.commit()
        await session.refresh(key_obj)
        await session.refresh(conv)

        async def cancel_mid_stream(self, *args, **kwargs):
            yield {"choices": [{"delta": {"content": "半截輸出"}}], "usage": None}
            raise asyncio.CancelledError()

        with patch("app.api.chat.AsyncSessionLocal", side_effect=session_maker), \
             patch("app.api.chat.LLMService.stream_chat", cancel_mid_stream):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                with pytest.raises((asyncio.CancelledError, AssertionError)):
                    await client.post(
                        f"/api/conversations/{conv.id}/chat",
                        json={
                            "content_blocks": [{"type": "text", "text": "開始長輸出"}],
                            "api_key_id": key_obj.id,
                            "model": "gemini-3.5-flash-lite",
                        },
                    )

        async with session_maker() as verify_s:
            asst = (
                await verify_s.execute(
                    select(Message).where(Message.conversation_id == conv.id, Message.role == "assistant")
                )
            ).scalars().first()
            assert asst is not None
            assert asst.status == "aborted"
            assert asst.content_blocks == [{"type": "text", "text": "半截輸出"}]

            log = (await verify_s.execute(select(UsageLog))).scalars().first()
            assert log is not None
            assert log.status == "aborted"
            assert log.is_estimated is True
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_streaming_startup_cleanup_and_normalizer_filter_p04(test_db):
    """P-04: Normalizer 過濾 status='streaming'，且啟動清理函式將遺留 streaming 轉標為 aborted。"""
    session, session_maker, _ = test_db
    conv = Conversation(title="啟動清理測試")
    session.add(conv)
    await session.commit()
    await session.refresh(conv)

    m_user = Message(conversation_id=conv.id, role="user", status="completed", content_blocks=[{"type": "text", "text": "問"}])
    m_stale = Message(
        conversation_id=conv.id,
        role="assistant",
        status="streaming",
        content_blocks=[{"type": "text", "text": "斷電殘留字"}],
    )
    m_done = Message(conversation_id=conv.id, role="assistant", status="completed", content_blocks=[{"type": "text", "text": "已完成"}])
    session.add_all([m_user, m_stale, m_done])
    await session.commit()

    normalized = MessageNormalizer.normalize([
        {"role": "user", "status": "completed", "content": [{"type": "text", "text": "第一問"}]},
        {"role": "assistant", "status": "streaming", "content": [{"type": "text", "text": "進行中不應送入"}]},
        {"role": "user", "status": "completed", "content": [{"type": "text", "text": "第二問"}]},
    ])
    assert all("進行中不應送入" not in m["content"] for m in normalized)

    cleaned = await cleanup_stale_streaming_messages(session_factory=session_maker)
    assert cleaned == 1

    async with session_maker() as verify_s:
        stale_row = await verify_s.get(Message, m_stale.id)
        done_row = await verify_s.get(Message, m_done.id)
        assert stale_row is not None and stale_row.status == "aborted"
        assert done_row is not None and done_row.status == "completed"


@pytest.mark.asyncio
async def test_long_model_name_and_alembic_0003_migration_p05(tmp_path):
    """P-05: 支援超過 64 字元之 LM Studio 長模型 ID，並驗證 Alembic 0003 遷移升級成功。"""
    db_file = tmp_path / "alembic_p05_test.db"
    alembic_cfg = Config("alembic.ini")
    alembic_cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_file.as_posix()}")

    command.upgrade(alembic_cfg, "0002_p1_remediation")
    command.upgrade(alembic_cfg, "head")

    sync_engine = create_engine(f"sqlite:///{db_file.as_posix()}")
    try:
        insp = inspect(sync_engine)
        for table_name, col_name in (("messages", "model"), ("usage_logs", "model"), ("model_pricing", "model")):
            cols = {c["name"]: c for c in insp.get_columns(table_name)}
            assert cols[col_name]["type"].length >= 255

        long_model = "lmstudio-community/Qwen2.5-Coder-32B-Instruct-GGUF-Q4_K_M-extra-long-model-identifier-1234567890"
        assert len(long_model) > 64

        Session = sessionmaker(bind=sync_engine)
        with Session() as s:
            conv = Conversation(title="長模型名測試")
            s.add(conv)
            s.commit()
            s.refresh(conv)
            s.add(Message(conversation_id=conv.id, role="user", status="completed", content_blocks=[{"type": "text", "text": "hi"}], model=long_model))
            s.add(UsageLog(model=long_model, input_tokens=1, output_tokens=1, total_tokens=2, status="success"))
            s.add(ModelPricing(provider="openai", model=long_model, input_price_per_m=0.0, output_price_per_m=0.0))
            s.commit()
    finally:
        sync_engine.dispose()


@pytest.mark.asyncio
async def test_key_base_url_override_blocked_p06(test_db):
    """P-06: 指定儲存的金鑰時，請求端不可用不相符的 base_url 覆蓋，防止金鑰傳送到錯誤端點。"""
    session, session_maker, _ = test_db

    async def override_get_db():
        async with session_maker() as s:
            yield s

    app.dependency_overrides[get_db] = override_get_db
    try:
        cloud_key = APIKey(
            alias="雲端Gemini",
            provider="gemini",
            encrypted_key=get_crypto_service().encrypt("AIzaSecret9999"),
            key_last4="9999",
            billing_mode="free",
            base_url=None,
        )
        conv = Conversation(title="端點防呆測試")
        session.add_all([cloud_key, conv])
        await session.commit()
        await session.refresh(cloud_key)
        await session.refresh(conv)

        upstream_called = False

        async def should_not_be_called(*args, **kwargs):
            nonlocal upstream_called
            upstream_called = True
            yield {"choices": [{"delta": {"content": "x"}}]}

        with patch("app.api.chat.LLMService.stream_chat", should_not_be_called):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                resp = await client.post(
                    f"/api/conversations/{conv.id}/chat",
                    json={
                        "content_blocks": [{"type": "text", "text": "hello"}],
                        "api_key_id": cloud_key.id,
                        "model": "gemini-3.5-flash-lite",
                        "base_url": "http://127.0.0.1:1235/v1",
                    },
                )
                assert resp.status_code == 409
                assert resp.json()["detail"]["error"]["code"] == "KEY_UNUSABLE"
                assert upstream_called is False
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_conversation_noload_and_cascade_delete_p07(test_db):
    """P-07: Conversation.messages 採 lazy='noload'，讀取對話不自動載入訊息；刪除仍清除所有子列。"""
    session, session_maker, _ = test_db

    async def override_get_db():
        async with session_maker() as s:
            yield s

    app.dependency_overrides[get_db] = override_get_db
    try:
        conv = Conversation(title="Noload 測試")
        session.add(conv)
        await session.commit()
        await session.refresh(conv)

        session.add(Message(conversation_id=conv.id, role="user", status="completed", content_blocks=[{"type": "text", "text": "m1"}]))
        await session.commit()

        assert Conversation.messages.property.lazy == "noload"
        async with session_maker() as read_s:
            loaded_conv = await read_s.get(Conversation, conv.id)
            assert loaded_conv is not None
            # lazy="noload" 不會查詢 messages 表，即使 DB 中有 1 筆訊息也不載入
            assert loaded_conv.messages == []

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            del_resp = await client.delete(f"/api/conversations/{conv.id}")
            assert del_resp.status_code == 204

        async with session_maker() as verify_s:
            remaining_msgs = (await verify_s.execute(select(Message).where(Message.conversation_id == conv.id))).scalars().all()
            assert remaining_msgs == []
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_chat_projected_quota_blocks_before_upstream_p09(test_db):
    """P-09: 已用量尚未超限，但加上本次請求預估 Token 後超過硬上限時，回 403 且不建訊息/不呼叫上游。"""
    session, session_maker, _ = test_db

    async def override_get_db():
        async with session_maker() as s:
            yield s

    app.dependency_overrides[get_db] = override_get_db
    try:
        paid_key = APIKey(
            alias="預估額度保護Key",
            provider="anthropic",
            encrypted_key=get_crypto_service().encrypt("sk-ant-proj-4444"),
            key_last4="4444",
            billing_mode="paid",
            hard_limit_tokens=200,
            allow_unknown_price=True,
        )
        conv = Conversation(title="聊天預估額度")
        session.add_all([paid_key, conv])
        await session.commit()
        await session.refresh(paid_key)
        await session.refresh(conv)

        session.add(
            UsageLog(
                api_key_id=paid_key.id,
                model="claude-sonnet-5-5",
                input_tokens=150,
                output_tokens=30,
                total_tokens=180,
                is_estimated=False,
                status="success",
            )
        )
        await session.commit()

        upstream_called = False

        async def should_not_run(*args, **kwargs):
            nonlocal upstream_called
            upstream_called = True
            yield {"choices": [{"delta": {"content": "should not run"}}]}

        with patch("app.api.chat.AsyncSessionLocal", side_effect=session_maker), \
             patch("app.api.chat.LLMService.stream_chat", should_not_run):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                # 已用 180 + 本次超過 20 tokens => 超過 200 硬上限
                long_prompt = "這是一段足以讓本次預估輸入超過二十個以上 Token 的測試提示文字內容。" * 3
                resp = await client.post(
                    f"/api/conversations/{conv.id}/chat",
                    json={
                        "content_blocks": [{"type": "text", "text": long_prompt}],
                        "api_key_id": paid_key.id,
                        "model": "claude-sonnet-5-5",
                    },
                )
                assert resp.status_code == 403
                assert resp.json()["detail"]["error"]["code"] == "QUOTA_HARD_LIMIT"
                assert upstream_called is False

        async with session_maker() as verify_s:
            msgs = (await verify_s.execute(select(Message).where(Message.conversation_id == conv.id))).scalars().all()
            assert msgs == []
    finally:
        app.dependency_overrides.clear()
