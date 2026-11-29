from unittest.mock import patch

import pymupdf
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.api import attachments as attachments_api  # noqa: F401
from app.core.config import settings
from app.core.crypto import get_crypto_service
from app.core.database import Base, get_db
from app.main import app
from app.models.api_keys import APIKey
from app.models.conversations import Conversation
from app.services.fake_provider import FakeProvider
from app.services.pdf_actions import (
    PDF_ACTIONS_REGISTRY,
    QA_DOC_TOKEN_LIMIT,
    list_public_actions,
    validate_action_params,
)


def _make_pdf_bytes(pages_text: list[str]) -> bytes:
    import textwrap

    doc = pymupdf.open()
    for txt in pages_text:
        page = doc.new_page()
        if txt:
            y = 50
            for raw_line in txt.splitlines():
                for wrapped in (textwrap.wrap(raw_line, width=36) or [""]):
                    if y > 780:
                        break
                    page.insert_text((40, y), wrapped, fontname="china-t", fontsize=11)
                    y += 16
    data = doc.tobytes()
    doc.close()
    return data


@pytest.mark.asyncio
async def test_pdf_actions_registry_and_public_endpoint_tp2_19():
    """
    T-P2-19 (P2-16):
    1. 註冊表 7 項功能具有唯一 id、合法 pattern、對應提示詞
    2. GET /api/pdf-actions 僅回傳公開欄位，絕不含提示詞或隔離標籤
    """
    expected_ids = {"summary", "key_points", "action_items", "translate", "classify", "qa", "custom"}
    assert set(PDF_ACTIONS_REGISTRY.keys()) == expected_ids

    public_items = list_public_actions()
    assert {item["id"] for item in public_items} == expected_ids

    for action_id, spec in PDF_ACTIONS_REGISTRY.items():
        assert spec["id"] == action_id
        assert spec["pattern"] in ("map_reduce", "map_only", "direct")
        assert spec["prompt_spec"]["system_role"]
        assert spec["prompt_spec"]["map_instruction"]
        assert spec["prompt_spec"]["direct_instruction"]

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
        resp = await client.get("/api/pdf-actions")
        assert resp.status_code == 200
        body = resp.json()
        assert "actions" in body
        assert len(body["actions"]) == 7

        raw_text = resp.text
        for forbidden_key in ("prompt_spec", "map_instruction", "reduce_instruction", "system_role", "document_content"):
            assert forbidden_key not in raw_text


@pytest.mark.asyncio
async def test_action_params_doc_limit_and_scanned_all_actions_tp2_20_22_25(tmp_path, monkeypatch):
    """
    T-P2-20 (參數驗證 ACTION_PARAM_INVALID)
    T-P2-22 (長文件 qa 改走檢索；無相關段落時 RETRIEVAL_NO_MATCH，P3-02)
    T-P2-25 (掃描檔 x 全部 7 項功能一律 422 PDF_SCANNED_SUSPECTED 且不呼叫模型)
    """
    storage_root = tmp_path / "storage"
    monkeypatch.setattr(settings, "STORAGE_DIR", str(storage_root))

    db_file = tmp_path / "quick_actions_test.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file.as_posix()}", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_maker = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async def override_get_db():
        async with session_maker() as s:
            yield s

    app.dependency_overrides[get_db] = override_get_db

    try:
        async with session_maker() as db:
            key = APIKey(
                alias="測試Key",
                provider="gemini",
                encrypted_key=get_crypto_service().encrypt("AIzaQuickActions1234"),
                key_last4="1234",
                billing_mode="free",
            )
            conv = Conversation(title="快速功能測試")
            db.add_all([key, conv])
            await db.commit()
            await db.refresh(key)
            await db.refresh(conv)

        # 建立長文件 (> QA_DOC_TOKEN_LIMIT=8000) 與掃描空白 PDF
        long_pages = [("長文件問答上限測試繁體中文段落內容。" * 150) for _ in range(4)]
        long_pdf = _make_pdf_bytes(long_pages)
        scanned_pdf = _make_pdf_bytes(["", ""])

        with patch.object(FakeProvider, "acompletion", side_effect=AssertionError("不可呼叫模型")):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                up_long = await client.post(
                    f"/api/conversations/{conv.id}/attachments",
                    files={"file": ("long.pdf", long_pdf, "application/pdf")},
                )
                assert up_long.status_code == 201
                long_att_id = up_long.json()["id"]

                up_scan = await client.post(
                    f"/api/conversations/{conv.id}/attachments",
                    files={"file": ("scan.pdf", scanned_pdf, "application/pdf")},
                )
                assert up_scan.status_code == 201
                assert up_scan.json()["analysis"]["is_scanned_suspected"] is True
                scan_att_id = up_scan.json()["id"]

                # T-P2-20: 參數驗證
                invalid_cases = [
                    ("translate", {"target_language": "French"}),
                    ("qa", {}),
                    ("qa", {"question": "   "}),
                    ("qa", {"question": "問" * 501}),
                    ("custom", {"instruction": ""}),
                    ("custom", {"instruction": "指" * 501}),
                    ("summary", {"unknown_field": "bad"}),
                ]
                for act_id, bad_params in invalid_cases:
                    r_bad = await client.post(
                        f"/api/attachments/{long_att_id}/estimate",
                        json={
                            "api_key_id": key.id,
                            "model": "gemini-3.5-flash-lite",
                            "action_id": act_id,
                            "params": bad_params,
                        },
                    )
                    assert r_bad.status_code == 422, f"Failed case: {act_id} {bad_params}"
                    assert r_bad.json()["detail"]["error"]["code"] == "ACTION_PARAM_INVALID"

                # 不存在的 action_id -> 404
                r_404 = await client.post(
                    f"/api/attachments/{long_att_id}/estimate",
                    json={"api_key_id": key.id, "model": "gemini-3.5-flash-lite", "action_id": "nonexistent"},
                )
                assert r_404.status_code == 404

                # T-P2-22（P3-02 更新）: 長文件 qa 改走本地檢索；問題與文件無關時 -> 422 RETRIEVAL_NO_MATCH
                # （不呼叫模型、不扣額度）；classify 僅讀前段 -> 200 direct
                r_qa_long = await client.post(
                    f"/api/attachments/{long_att_id}/estimate",
                    json={
                        "api_key_id": key.id,
                        "model": "gemini-3.5-flash-lite",
                        "action_id": "qa",
                        "params": {"question": "請問結論為何？"},
                    },
                )
                assert r_qa_long.status_code == 422
                assert r_qa_long.json()["detail"]["error"]["code"] == "RETRIEVAL_NO_MATCH"
                assert PDF_ACTIONS_REGISTRY["qa"]["doc_token_limit"] == QA_DOC_TOKEN_LIMIT

                r_classify = await client.post(
                    f"/api/attachments/{long_att_id}/estimate",
                    json={"api_key_id": key.id, "model": "gemini-3.5-flash-lite", "action_id": "classify"},
                )
                assert r_classify.status_code == 200
                assert r_classify.json()["strategy"] == "direct"
                assert r_classify.json()["calls"]["total"] == 1

                # T-P2-25: 掃描檔對全部 7 項功能一律回 422 PDF_SCANNED_SUSPECTED
                valid_action_params = {
                    "summary": {},
                    "key_points": {},
                    "action_items": {},
                    "translate": {"target_language": "繁體中文"},
                    "classify": {},
                    "qa": {"question": "重點為何？"},
                    "custom": {"instruction": "列出數字"},
                }
                for act_id, params in valid_action_params.items():
                    r_scan = await client.post(
                        f"/api/attachments/{scan_att_id}/estimate",
                        json={
                            "api_key_id": key.id,
                            "model": "gemini-3.5-flash-lite",
                            "action_id": act_id,
                            "params": params,
                        },
                    )
                    assert r_scan.status_code == 422
                    assert r_scan.json()["detail"]["error"]["code"] == "PDF_SCANNED_SUSPECTED"

        # 確認合法參數正規化
        assert validate_action_params("translate", None) == {"target_language": "繁體中文"}
        assert validate_action_params("qa", {"question": "  測試問題  "}) == {"question": "測試問題"}
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()
