from unittest.mock import patch

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.api import attachments as attachments_api  # noqa: F401
from app.core.config import settings
from app.core.crypto import get_crypto_service
from app.core.database import Base, get_db
from app.main import app
from app.models.api_keys import APIKey
from app.models.attachments import Attachment
from app.models.conversations import Conversation
from app.models.model_pricing import ModelPricing
from app.models.rate_limit_profiles import RateLimitProfile
from app.models.usage_logs import UsageLog
from app.services.fake_provider import FakeProvider
from app.services.pdf_chunker import (
    build_pdf_estimate,
    chunk_pages,
    compute_estimate_digest,
    count_text_tokens,
    estimate_text_tokens_cjk_heuristic,
)
from app.services.storage import StorageService


def test_cjk_aware_token_estimation_and_chunking_invariants_tp2_08():
    """
    T-P2-08 (B-1 / 設計文件 §4):
    1. 中文、英文、混合文本的啟發式估算：中文預估不得低於實際中文字元數下限（1.0/char，絕不用 len//4）
    2. 切塊涵蓋全文所有原文字元、除重疊外不重複、頁碼範圍正確、大段落正確拆解
    """
    zh_text = "這是一段純繁體中文的測試文本用來驗證分詞預估不會低估字數。" * 20
    en_text = "This is an English paragraph used to test chunking and token counting. " * 25
    mixed_text = "2026 年度 Q3 財報分析 Report: Revenue 營收成長 35%，淨利 Net Income 達 1.2B。" * 15

    # 模擬 litellm.token_counter 不可用時，強制走 CJK 感知啟發式
    with patch("litellm.token_counter", side_effect=RuntimeError("offline")):
        zh_tok, zh_heur = count_text_tokens(zh_text, "gemini-3.5-flash-lite")
        en_tok, en_heur = count_text_tokens(en_text, "gemini-3.5-flash-lite")
        mix_tok, mix_heur = count_text_tokens(mixed_text, "gemini-3.5-flash-lite")

    assert zh_heur is True and en_heur is True and mix_heur is True
    # 中文每字權重 1.0，絕不可低於中文字元數（或總字數的合理下限），更不得接近 len//4
    cjk_count = sum(1 for c in zh_text if "\u4e00" <= c <= "\u9fff")
    assert zh_tok >= cjk_count
    assert zh_tok > len(zh_text) // 2
    assert en_tok > 0
    assert mix_tok >= sum(1 for c in mixed_text if "\u4e00" <= c <= "\u9fff")
    assert estimate_text_tokens_cjk_heuristic("") == 0

    # 驗證切塊不變式：所有原文字元都出現在至少一個塊的 core_text、core_text 不重複、頁碼範圍與重疊正確
    pages = [
        {"n": 1, "text": f"P1-A {zh_text[:120]}\n\nP1-B {en_text[:160]}"},
        {"n": 2, "text": f"P2-A {mixed_text[:180]}\n\nP2-B {zh_text[:150]}"},
        {"n": 3, "text": f"P3-A {en_text[:200]}\n\nP3-B 最後一段結論與頁碼標註。"},
    ]
    chunks = chunk_pages(
        pages=pages,
        model_name="gemini-3.5-flash-lite",
        target_tokens=180,
        overlap_tokens=30,
    )
    assert len(chunks) >= 3
    for i, ch in enumerate(chunks, start=1):
        assert ch["index"] == i
        assert 1 <= ch["page_start"] <= ch["page_end"] <= 3
        assert ch["core_text"]

    # 拼接 core_text 必須涵蓋每一頁所有非空白字元，且除重疊外無重複
    joined_core = "\n\n".join(c["core_text"] for c in chunks)
    original_non_ws = "".join("".join(p["text"].split()) for p in pages)
    core_non_ws = "".join(joined_core.split())
    assert core_non_ws == original_non_ws

    # 第 2 塊以後應帶入上一塊結尾重疊（text 長度大於 core_text）
    assert len(chunks[1]["text"]) > len(chunks[1]["core_text"])
    assert chunks[1]["text"].endswith(chunks[1]["core_text"])
    tail_probe = chunks[0]["core_text"][-10:]
    assert tail_probe in chunks[1]["text"]


@pytest.mark.asyncio
async def test_estimate_varies_by_action_and_projected_quota_checks_tp2_15_23(tmp_path, monkeypatch):
    """
    T-P2-15 (D-019) & T-P2-23 (P2-06):
    1. 同一文件下，translate (map_only, overlap=0, 1.5x output) 與 summary (map_reduce) 預估不同；
       estimate_digest 隨 action_id / params / model / api_key_id 改變
    2. 付費 Key：已用量 + 預估高值 >= 硬上限 → 403 QUOTA_HARD_LIMIT；單價未知 → 403 PRICE_UNKNOWN
    3. 免費 Key 不受金額限制；整個 /estimate 過程不呼叫任何模型 (FakeProvider calls = 0)
    """
    storage_root = tmp_path / "storage"
    monkeypatch.setattr(settings, "STORAGE_DIR", str(storage_root))

    db_file = tmp_path / "estimate_quota_test.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file.as_posix()}", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_maker = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async def override_get_db():
        async with session_maker() as s:
            yield s

    app.dependency_overrides[get_db] = override_get_db
    storage = StorageService(base_dir=storage_root)

    try:
        async with session_maker() as db:
            crypto = get_crypto_service()
            free_key = APIKey(
                alias="免費Key",
                provider="gemini",
                encrypted_key=crypto.encrypt("AIzaFreeEstimateTest1234"),
                key_last4="1234",
                billing_mode="free",
                hard_limit_usd=0.0001,
            )
            paid_quota_key = APIKey(
                alias="付費Token上限",
                provider="anthropic",
                encrypted_key=crypto.encrypt("sk-ant-paid-quota-1111"),
                key_last4="1111",
                billing_mode="paid",
                hard_limit_tokens=15000,
                allow_unknown_price=True,
            )
            paid_unknown_price_key = APIKey(
                alias="付費未知單價",
                provider="anthropic",
                encrypted_key=crypto.encrypt("sk-ant-paid-unknown-2222"),
                key_last4="2222",
                billing_mode="paid",
                hard_limit_usd=5.0,
                allow_unknown_price=False,
            )
            paid_known_price_key = APIKey(
                alias="付費已知單價",
                provider="anthropic",
                encrypted_key=crypto.encrypt("sk-ant-paid-known-3333"),
                key_last4="3333",
                billing_mode="paid",
                soft_limit_usd=0.001,
                hard_limit_usd=10.0,
                allow_unknown_price=False,
            )
            conv = Conversation(title="預估與額度測試")
            db.add_all([free_key, paid_quota_key, paid_unknown_price_key, paid_known_price_key, conv])
            db.add(ModelPricing(
                provider="anthropic",
                model="claude-sonnet-5-5",
                input_price_per_m=3.0,
                output_price_per_m=15.0,
                source_note="測試單價",
            ))
            await db.commit()
            for obj in (free_key, paid_quota_key, paid_unknown_price_key, paid_known_price_key, conv):
                await db.refresh(obj)

            # 加入一筆未達硬上限的已用量（5000），加上大文件預估後應超過 15000
            db.add(UsageLog(
                api_key_id=paid_quota_key.id,
                model="claude-sonnet-5-5",
                input_tokens=4000,
                output_tokens=1000,
                total_tokens=5000,
                is_estimated=False,
                status="success",
            ))
            # 加入一筆免費限流設定（使用者自訂）
            db.add(RateLimitProfile(
                api_key_id=free_key.id,
                model="gemini-3.5-flash-lite",
                rpm=15,
                rpd=500,
            ))

            # 建立附件 + sidecar（多頁長文，會切超過 2 塊）
            pdf_rel = storage.generate_pdf_relpath(conv.id)
            pdf_abs = storage.resolve_safe_path(pdf_rel)
            pdf_abs.parent.mkdir(parents=True, exist_ok=True)
            pdf_abs.write_bytes(b"%PDF-1.4 dummy")
            pages = [
                {"n": i + 1, "text": ("中文財報測試段落資料分析與風險揭露說明。" * 140), "char_count": 2800, "has_images": False}
                for i in range(4)
            ]
            await storage.write_json_sidecar(
                pdf_rel,
                {
                    "pages": pages,
                    "stats": {
                        "page_count": 4,
                        "char_count": 11200,
                        "avg_chars_per_page": 2800.0,
                        "low_text_pages": 0,
                        "is_scanned_suspected": False,
                        "scan_note": None,
                    },
                },
            )
            att = Attachment(
                conversation_id=conv.id,
                attachment_type="pdf",
                original_filename="財報四頁.pdf",
                mime_type="application/pdf",
                file_size_bytes=4096,
                storage_relpath=pdf_rel,
                sha256="f" * 64,
            )
            db.add(att)
            await db.commit()
            await db.refresh(att)
            att_id = att.id

        with patch.object(FakeProvider, "acompletion", side_effect=AssertionError("預估不可呼叫模型")):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                # 1. 免費 Key：摘要 (map_reduce) vs 翻譯 (map_only)
                r_sum = await client.post(
                    f"/api/attachments/{att_id}/estimate",
                    json={"api_key_id": free_key.id, "model": "gemini-3.5-flash-lite", "action_id": "summary"},
                )
                assert r_sum.status_code == 200
                est_sum = r_sum.json()
                assert est_sum["strategy"] == "map_reduce"
                assert est_sum["requires_confirmation"] is True
                assert est_sum["tokens"]["is_estimated"] is True
                assert est_sum["calls"]["reduce"] >= 1
                assert "FREE_TIER_DATA_POLICY" in est_sum["warnings"]
                assert est_sum["rate_limit_hint"]["rpm"] == 15

                r_tr_zh = await client.post(
                    f"/api/attachments/{att_id}/estimate",
                    json={
                        "api_key_id": free_key.id,
                        "model": "gemini-3.5-flash-lite",
                        "action_id": "translate",
                        "params": {"target_language": "繁體中文"},
                    },
                )
                assert r_tr_zh.status_code == 200
                est_tr_zh = r_tr_zh.json()
                assert est_tr_zh["strategy"] == "map_only"
                assert est_tr_zh["calls"]["reduce"] == 0
                assert est_tr_zh["tokens"]["output_high"] > est_sum["tokens"]["output_high"]
                assert est_tr_zh["estimate_digest"] != est_sum["estimate_digest"]

                r_tr_en = await client.post(
                    f"/api/attachments/{att_id}/estimate",
                    json={
                        "api_key_id": free_key.id,
                        "model": "gemini-3.5-flash-lite",
                        "action_id": "translate",
                        "params": {"target_language": "English"},
                    },
                )
                assert r_tr_en.status_code == 200
                assert r_tr_en.json()["estimate_digest"] != est_tr_zh["estimate_digest"]

                # 2. 付費 Key 已用量 (5000) + 預估高值 >= 硬上限 (15000) → 403 QUOTA_HARD_LIMIT
                r_quota = await client.post(
                    f"/api/attachments/{att_id}/estimate",
                    json={"api_key_id": paid_quota_key.id, "model": "claude-sonnet-5-5", "action_id": "summary"},
                )
                assert r_quota.status_code == 403
                assert r_quota.json()["detail"]["error"]["code"] == "QUOTA_HARD_LIMIT"

                # 3. 付費 Key 設有 USD 上限且未知單價 → 403 PRICE_UNKNOWN
                r_unknown = await client.post(
                    f"/api/attachments/{att_id}/estimate",
                    json={"api_key_id": paid_unknown_price_key.id, "model": "openai/unknown-price-model", "action_id": "summary"},
                )
                assert r_unknown.status_code == 403
                assert r_unknown.json()["detail"]["error"]["code"] == "PRICE_UNKNOWN"

                # 4. 付費 Key 已知單價且觸及軟上限 → 200 + NEAR_SOFT_LIMIT 警示 + 非空費用估算
                r_paid_ok = await client.post(
                    f"/api/attachments/{att_id}/estimate",
                    json={"api_key_id": paid_known_price_key.id, "model": "claude-sonnet-5-5", "action_id": "summary"},
                )
                assert r_paid_ok.status_code == 200
                paid_data = r_paid_ok.json()
                assert paid_data["cost"]["usd_low"] > 0
                assert "NEAR_SOFT_LIMIT" in paid_data["warnings"]

        # 5. compute_estimate_digest 決定性驗證
        d1 = compute_estimate_digest("sha", 1, "m", "summary", {}, 3500, 200, "map_reduce", 3, 100, 120, 50, 80)
        d2 = compute_estimate_digest("sha", 1, "m", "summary", {}, 3500, 200, "map_reduce", 3, 100, 120, 50, 80)
        d3 = compute_estimate_digest("sha", 1, "m", "key_points", {}, 3500, 200, "map_reduce", 3, 100, 120, 50, 80)
        assert d1 == d2
        assert d1 != d3
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()
