"""
P3-06 / P3-08：完整用量儀表板（第三階段模組 B）測試 T-P3-10 ~ T-P3-14。
依硬性規範 #14：只用本機 SQLite 記憶體資料庫（aiosqlite），不連外、不呼叫模型。
"""
import csv
import datetime
import io

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.main import app
from app.models.api_keys import APIKey
from app.models.usage_logs import UsageLog
from app.services.usage_analytics import (
    UsageQueryError,
    build_usage_query,
    build_usage_report,
    iter_periods,
    render_csv,
)

UTC = datetime.timezone.utc
# 固定「現在」：台北時間 2026-11-29 16:00（= UTC 08:00）
NOW = datetime.datetime(2026, 11, 29, 8, 0, tzinfo=UTC)
SECRET_PLAINTEXT = "sk-test-SHOULD-NEVER-APPEAR-1234"


def _utc(y, m, d, hh=0, mm=0):
    """回傳 naive UTC（與正式環境寫入方式一致）。"""
    return datetime.datetime(y, m, d, hh, mm)


@pytest.fixture
async def session_maker():
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    yield maker
    await engine.dispose()


async def _seed(maker):
    async with maker() as db:
        k1 = APIKey(alias="個人 Gemini", provider="gemini", key_last4="1234",
                    encrypted_key=SECRET_PLAINTEXT, billing_mode="free")
        k2 = APIKey(alias="實驗室 Claude", provider="anthropic", key_last4="9876",
                    encrypted_key=SECRET_PLAINTEXT, billing_mode="paid")
        k3 = APIKey(alias="=舊的金鑰", provider="gemini", key_last4="5555",
                    encrypted_key=None, billing_mode="free",
                    deleted_at=_utc(2026, 11, 20))
        db.add_all([k1, k2, k3])
        await db.flush()
        logs = [
            # 台北 11/29 09:00（UTC 11/29 01:00）
            UsageLog(api_key_id=k1.id, model="gemini-3.5-flash-lite", input_tokens=100, output_tokens=50,
                     total_tokens=150, estimated_cost=0, status="success", latency_ms=200,
                     created_at=_utc(2026, 11, 29, 1)),
            # 台北 11/29 07:30（UTC 11/28 23:30）→ 必須算在台北 11/29，而不是 UTC 的 11/28
            UsageLog(api_key_id=k1.id, model="gemini-3.5-flash-lite", input_tokens=10, output_tokens=0,
                     total_tokens=10, estimated_cost=0, status="failed", http_status=429,
                     error_code="RATE_LIMITED", created_at=_utc(2026, 11, 28, 23, 30)),
            # 台北 11/28：Claude 付費，中斷補記（預估值）
            UsageLog(api_key_id=k2.id, model="claude-sonnet-5-5", input_tokens=1000, output_tokens=200,
                     total_tokens=1200, is_estimated=True, estimated_cost=0.012, status="aborted",
                     latency_ms=400, created_at=_utc(2026, 11, 28, 5)),
            # 台北 11/27：Claude 單價未知
            UsageLog(api_key_id=k2.id, model="claude-sonnet-5-5", input_tokens=500, output_tokens=100,
                     total_tokens=600, estimated_cost=None, status="success",
                     created_at=_utc(2026, 11, 27, 5)),
            # 台北 11/25：已刪除的 Key
            UsageLog(api_key_id=k3.id, model="gemini-2.5-flash", input_tokens=300, output_tokens=30,
                     total_tokens=330, estimated_cost=0, status="success",
                     created_at=_utc(2026, 11, 25, 3)),
            # 台北 11/26：自架端點（無 Key）
            UsageLog(api_key_id=None, model="openai/local-model", input_tokens=40, output_tokens=40,
                     total_tokens=80, is_estimated=True, estimated_cost=None, status="success",
                     created_at=_utc(2026, 11, 26, 3)),
            # 範圍外：台北 11/22（7d 範圍是 11/23 ~ 11/29）
            UsageLog(api_key_id=k1.id, model="gemini-3.5-flash-lite", input_tokens=9999, output_tokens=0,
                     total_tokens=9999, estimated_cost=0, status="success",
                     created_at=_utc(2026, 11, 22, 3)),
        ]
        db.add_all(logs)
        await db.commit()
        return {"k1": k1.id, "k2": k2.id, "k3": k3.id}


# ---------------------------------------------------------------------------
# T-P3-10：參數驗證與範圍換算
# ---------------------------------------------------------------------------
def test_build_usage_query_ranges_t_p3_10():
    q = build_usage_query(range_key="7d", now=NOW)
    assert q.start_date == datetime.date(2026, 11, 23)
    assert q.end_date == datetime.date(2026, 11, 29)

    q30 = build_usage_query(range_key="30d", now=NOW)
    assert (q30.end_date - q30.start_date).days == 29

    # 台北已過午夜但 UTC 尚未：今天以台北為準
    late = datetime.datetime(2026, 11, 29, 16, 30, tzinfo=UTC)  # 台北 11/30 00:30
    assert build_usage_query(range_key="7d", now=late).end_date == datetime.date(2026, 11, 30)

    qc = build_usage_query(range_key="custom", start="2026-01-01", end="2026-01-31", group_by="week")
    assert qc.start_date == datetime.date(2026, 1, 1) and qc.group_by == "week"


@pytest.mark.parametrize(
    "kwargs, param",
    [
        ({"range_key": "1y"}, "range"),
        ({"group_by": "hour"}, "group_by"),
        ({"status": "deleted"}, "status"),
        ({"range_key": "custom", "start": "2026-01-01"}, "end"),
        ({"range_key": "custom", "start": "2026/01/01", "end": "2026-01-02"}, "start"),
        ({"range_key": "custom", "start": "2026-02-01", "end": "2026-01-01"}, "start"),
        ({"range_key": "custom", "start": "2024-01-01", "end": "2026-01-01"}, "end"),
    ],
)
def test_build_usage_query_rejects_invalid_t_p3_10(kwargs, param):
    with pytest.raises(UsageQueryError) as ei:
        build_usage_query(now=NOW, **kwargs)
    assert ei.value.param == param


def test_iter_periods_week_and_month_t_p3_10():
    weeks = iter_periods(datetime.date(2026, 11, 4), datetime.date(2026, 11, 20), "week")
    assert weeks[0] == datetime.date(2026, 11, 2)  # 週一
    assert all(w.weekday() == 0 for w in weeks)
    months = iter_periods(datetime.date(2025, 12, 15), datetime.date(2026, 2, 3), "month")
    assert months == [datetime.date(2025, 12, 1), datetime.date(2026, 1, 1), datetime.date(2026, 2, 1)]


# ---------------------------------------------------------------------------
# T-P3-11：彙總、時區分日、補零、預估值分開
# ---------------------------------------------------------------------------
async def test_usage_report_totals_series_and_timezone_t_p3_11(session_maker):
    await _seed(session_maker)
    async with session_maker() as db:
        report = (await build_usage_report(db, build_usage_query(range_key="7d", now=NOW))).to_dict()

    assert report["timezone"] == "Asia/Taipei"
    assert report["cost_is_estimated"] is True
    t = report["totals"]
    assert t["calls"] == 6  # 範圍外的 11/22 不計
    assert t["total_tokens"] == 150 + 10 + 1200 + 600 + 330 + 80
    assert t["estimated_tokens"] == 1200 + 80
    assert t["actual_tokens"] == t["total_tokens"] - t["estimated_tokens"]
    assert t["failed"] == 1 and t["aborted"] == 1 and t["success"] == 4
    assert t["rate_limited"] == 1
    assert t["unknown_cost_calls"] == 2
    assert t["cost_usd"] == pytest.approx(0.012)
    assert t["avg_latency_ms"] == 300

    series = {s["period"]: s for s in report["series"]}
    assert len(series) == 7  # 沒有紀錄的日子也補零
    assert series["2026-11-24"]["calls"] == 0
    # UTC 11/28 23:30 的 429 屬於台北 11/29
    assert series["2026-11-29"]["calls"] == 2
    assert series["2026-11-29"]["rate_limited"] == 1
    assert series["2026-11-28"]["estimated_tokens"] == 1200


async def test_usage_report_group_by_week_t_p3_11(session_maker):
    await _seed(session_maker)
    async with session_maker() as db:
        q = build_usage_query(range_key="7d", group_by="week", now=NOW)
        report = (await build_usage_report(db, q)).to_dict()
    periods = [s["period"] for s in report["series"]]
    assert periods == ["2026-11-23"]  # 11/23 是週一，整個範圍同一週
    assert report["series"][0]["calls"] == 6


async def test_usage_report_empty_t_p3_11(session_maker):
    async with session_maker() as db:
        report = (await build_usage_report(db, build_usage_query(range_key="30d", now=NOW))).to_dict()
    assert report["totals"]["calls"] == 0
    assert report["totals"]["avg_latency_ms"] is None
    assert len(report["series"]) == 30
    assert report["by_key"] == [] and report["by_model"] == []


# ---------------------------------------------------------------------------
# T-P3-12：依 Key 分帳（含已刪除 Key、無 Key 的自架端點）與篩選
# ---------------------------------------------------------------------------
async def test_usage_report_by_key_includes_deleted_t_p3_12(session_maker):
    ids = await _seed(session_maker)
    async with session_maker() as db:
        report = (await build_usage_report(db, build_usage_query(range_key="7d", now=NOW))).to_dict()

    by_key = {k["api_key_id"]: k for k in report["by_key"]}
    assert by_key[ids["k2"]]["alias"] == "實驗室 Claude"
    assert by_key[ids["k2"]]["total_tokens"] == 1800
    assert by_key[ids["k3"]]["is_deleted"] is True
    assert by_key[ids["k3"]]["total_tokens"] == 330
    assert by_key[None]["alias"].startswith("未綁定金鑰")
    # 依 Token 由大到小
    assert report["by_key"][0]["api_key_id"] == ids["k2"]

    opt_ids = [k["api_key_id"] for k in report["filter_options"]["keys"]]
    assert set(opt_ids) == {ids["k1"], ids["k2"], ids["k3"]}
    assert report["filter_options"]["keys"][-1]["is_deleted"] is True  # 已刪除排最後
    assert "openai/local-model" in report["filter_options"]["models"]


async def test_usage_report_filters_t_p3_12(session_maker):
    ids = await _seed(session_maker)
    async with session_maker() as db:
        q = build_usage_query(range_key="7d", api_key_id=ids["k1"], now=NOW)
        r1 = (await build_usage_report(db, q)).to_dict()
        q2 = build_usage_query(range_key="7d", model="claude-sonnet-5-5", status="success", now=NOW)
        r2 = (await build_usage_report(db, q2)).to_dict()
    assert r1["totals"]["calls"] == 2
    assert r2["totals"]["calls"] == 1 and r2["totals"]["total_tokens"] == 600


# ---------------------------------------------------------------------------
# T-P3-13：回應與 CSV 不含金鑰（#6），CSV 防公式注入
# ---------------------------------------------------------------------------
async def test_usage_report_and_csv_never_contain_secret_t_p3_13(session_maker):
    await _seed(session_maker)
    async with session_maker() as db:
        report = await build_usage_report(db, build_usage_query(range_key="7d", now=NOW))
    payload = str(report.to_dict())
    text = render_csv(report)
    assert SECRET_PLAINTEXT not in payload
    assert SECRET_PLAINTEXT not in text
    assert "encrypted_key" not in payload

    assert text.startswith("﻿")  # BOM，Excel 可正確顯示中文
    rows = list(csv.reader(io.StringIO(text.lstrip("﻿"))))
    assert rows[0][0] == "時段起始日"
    data = rows[1:]
    assert len(data) == 5  # 時段 × 金鑰 × 模型 一列（11/29 的兩筆同 Key 同模型合併）
    deleted_row = next(r for r in data if r[2] == "****5555")
    assert deleted_row[1] == "'=舊的金鑰"  # 以 = 開頭的別名被加上單引號
    assert deleted_row[4] == "是"
    assert all(not r[2] or (r[2].startswith("****") and len(r[2]) == 8) for r in data)


# ---------------------------------------------------------------------------
# T-P3-14：HTTP 端點（422 錯誤格式、CSV 標頭）
# ---------------------------------------------------------------------------
async def test_usage_endpoints_http_t_p3_14(session_maker):
    await _seed(session_maker)

    async def _override_db():
        async with session_maker() as s:
            yield s

    app.dependency_overrides[get_db] = _override_db
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1") as client:
            ok = await client.get("/api/dashboard/usage", params={"range": "90d", "group_by": "month"})
            assert ok.status_code == 200
            body = ok.json()
            assert body["range"]["group_by"] == "month"
            assert "totals" in body and "by_key" in body

            bad = await client.get("/api/dashboard/usage", params={"range": "1y"})
            assert bad.status_code == 422
            assert bad.json()["detail"]["code"] == "USAGE_QUERY_INVALID"
            assert bad.json()["detail"]["param"] == "range"

            exp = await client.get(
                "/api/dashboard/usage/export",
                params={"range": "custom", "start": "2026-11-01", "end": "2026-11-30"},
            )
            assert exp.status_code == 200
            assert exp.headers["content-type"].startswith("text/csv")
            assert 'filename="usage_2026-11-01_2026-11-30_day.csv"' in exp.headers["content-disposition"]
            assert SECRET_PLAINTEXT not in exp.text
    finally:
        app.dependency_overrides.pop(get_db, None)
