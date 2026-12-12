"""
P3-06：完整用量儀表板的彙總服務（第三階段模組 B，D-038 / D-039 / D-040）。

- 只讀 `usage_logs` 與 `api_keys` 的「非機密欄位」（別名、末 4 碼、供應商、billing_mode、deleted_at）；
  不讀取 `encrypted_key`（硬性規範 #6），也不載入 ORM 實體（避免 `APIKey.usage_logs` 的 selectin 關聯把整張表載入）。
- 分日以本機時區 `Asia/Taipei` 計算；RPD 仍以 `America/Los_Angeles` 重置（#17，限流卡片不受影響）。
- 為了同時支援 MySQL 與 SQLite 測試庫，SQL 只做時間範圍與篩選條件，時段分組在 Python 進行，
  並只選取需要的欄位；可查詢的範圍上限 `MAX_RANGE_DAYS` 天（D-040）。
- 已軟刪除的 Key 仍列入歷史統計並標示 `is_deleted`（#18）。
- 費用一律是依單價計算的估算值；`estimated_cost IS NULL` 且有 Token 的呼叫另計為「單價未知」。
"""
from __future__ import annotations

import csv
import datetime
import io
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Tuple
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.api_keys import APIKey
from app.models.usage_logs import UsageLog

LOCAL_TZ_NAME = "Asia/Taipei"
LOCAL_TZ = ZoneInfo(LOCAL_TZ_NAME)
UTC = datetime.timezone.utc

RANGE_DAYS = {"7d": 7, "30d": 30, "90d": 90}
ALLOWED_RANGES = set(RANGE_DAYS) | {"custom"}
ALLOWED_GROUP_BY = {"day", "week", "month"}
ALLOWED_STATUS = {"success", "failed", "aborted"}
MAX_RANGE_DAYS = 366

NO_KEY_LABEL = "未綁定金鑰（自架端點）"


class UsageQueryError(ValueError):
    """查詢參數不合法（API 層轉為 HTTP 422 `USAGE_QUERY_INVALID`）。"""

    def __init__(self, message: str, *, param: Optional[str] = None):
        super().__init__(message)
        self.message = message
        self.param = param


@dataclass(frozen=True)
class UsageQuery:
    start_date: datetime.date  # 本機時區，含
    end_date: datetime.date  # 本機時區，含
    group_by: str = "day"
    api_key_id: Optional[int] = None
    model: Optional[str] = None
    status: Optional[str] = None
    range_key: str = "7d"


def _today_local(now: Optional[datetime.datetime]) -> datetime.date:
    now = now or datetime.datetime.now(UTC)
    if now.tzinfo is None:
        now = now.replace(tzinfo=UTC)
    return now.astimezone(LOCAL_TZ).date()


def _parse_date(value: Optional[str], param: str) -> datetime.date:
    if not value:
        raise UsageQueryError(f"自訂範圍必須提供 {param}（格式 YYYY-MM-DD）", param=param)
    try:
        return datetime.date.fromisoformat(value)
    except ValueError:
        raise UsageQueryError(f"{param} 日期格式不正確，請使用 YYYY-MM-DD", param=param)


def build_usage_query(
    *,
    range_key: str = "7d",
    start: Optional[str] = None,
    end: Optional[str] = None,
    group_by: str = "day",
    api_key_id: Optional[int] = None,
    model: Optional[str] = None,
    status: Optional[str] = None,
    now: Optional[datetime.datetime] = None,
) -> UsageQuery:
    """驗證查詢參數並換算成本機日期範圍（白名單驗證，不合法一律拋出 UsageQueryError）。"""
    if range_key not in ALLOWED_RANGES:
        raise UsageQueryError("range 只接受 7d、30d、90d 或 custom", param="range")
    if group_by not in ALLOWED_GROUP_BY:
        raise UsageQueryError("group_by 只接受 day、week 或 month", param="group_by")
    if status is not None and status not in ALLOWED_STATUS:
        raise UsageQueryError("status 只接受 success、failed 或 aborted", param="status")
    if model is not None:
        model = model.strip() or None
        if model is not None and len(model) > 255:
            raise UsageQueryError("model 長度不可超過 255 字", param="model")

    if range_key == "custom":
        start_date = _parse_date(start, "start")
        end_date = _parse_date(end, "end")
        if start_date > end_date:
            raise UsageQueryError("開始日期不可晚於結束日期", param="start")
        if (end_date - start_date).days + 1 > MAX_RANGE_DAYS:
            raise UsageQueryError(f"查詢範圍最多 {MAX_RANGE_DAYS} 天", param="end")
    else:
        end_date = _today_local(now)
        start_date = end_date - datetime.timedelta(days=RANGE_DAYS[range_key] - 1)

    return UsageQuery(
        start_date=start_date,
        end_date=end_date,
        group_by=group_by,
        api_key_id=api_key_id,
        model=model,
        status=status,
        range_key=range_key,
    )


def _local_midnight_utc_naive(d: datetime.date) -> datetime.datetime:
    """本機日期 00:00 換算為 UTC（naive，與資料庫中 UTC 儲存的 DATETIME 比較）。"""
    local = datetime.datetime(d.year, d.month, d.day, tzinfo=LOCAL_TZ)
    return local.astimezone(UTC).replace(tzinfo=None)


def _to_local(dt: datetime.datetime) -> datetime.datetime:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)  # 資料庫內一律為 UTC
    return dt.astimezone(LOCAL_TZ)


def period_start(d: datetime.date, group_by: str) -> datetime.date:
    if group_by == "week":
        return d - datetime.timedelta(days=d.weekday())  # 週一為一週開始
    if group_by == "month":
        return d.replace(day=1)
    return d


def iter_periods(start: datetime.date, end: datetime.date, group_by: str) -> List[datetime.date]:
    """範圍內每個時段的起始日（含頭尾，供補零）。"""
    periods: List[datetime.date] = []
    cur = period_start(start, group_by)
    while cur <= end:
        periods.append(cur)
        if group_by == "day":
            cur = cur + datetime.timedelta(days=1)
        elif group_by == "week":
            cur = cur + datetime.timedelta(days=7)
        else:
            cur = (cur.replace(day=28) + datetime.timedelta(days=4)).replace(day=1)
    return periods


@dataclass
class _Bucket:
    calls: int = 0
    success: int = 0
    failed: int = 0
    aborted: int = 0
    rate_limited: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    estimated_tokens: int = 0  # is_estimated=True 的 Token（介面以 ~ 標示，#8）
    cost_usd: float = 0.0
    unknown_cost_calls: int = 0
    latency_sum: int = 0
    latency_count: int = 0

    def add(self, row: "_Row") -> None:
        self.calls += 1
        if row.status == "success":
            self.success += 1
        elif row.status == "failed":
            self.failed += 1
        elif row.status == "aborted":
            self.aborted += 1
        if row.http_status == 429 or row.error_code == "RATE_LIMITED":
            self.rate_limited += 1
        self.input_tokens += row.input_tokens
        self.output_tokens += row.output_tokens
        self.total_tokens += row.total_tokens
        if row.is_estimated:
            self.estimated_tokens += row.total_tokens
        if row.cost is None:
            if row.total_tokens > 0:
                self.unknown_cost_calls += 1
        else:
            self.cost_usd += row.cost
        if row.latency_ms is not None:
            self.latency_sum += row.latency_ms
            self.latency_count += 1

    def to_dict(self) -> Dict[str, Any]:
        return {
            "calls": self.calls,
            "success": self.success,
            "failed": self.failed,
            "aborted": self.aborted,
            "rate_limited": self.rate_limited,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "total_tokens": self.total_tokens,
            "estimated_tokens": self.estimated_tokens,
            "actual_tokens": self.total_tokens - self.estimated_tokens,
            "cost_usd": round(self.cost_usd, 6),
            "unknown_cost_calls": self.unknown_cost_calls,
            "avg_latency_ms": (
                round(self.latency_sum / self.latency_count) if self.latency_count else None
            ),
        }


@dataclass
class _Row:
    local_date: datetime.date
    api_key_id: Optional[int]
    model: str
    status: str
    is_estimated: bool
    input_tokens: int
    output_tokens: int
    total_tokens: int
    cost: Optional[float]
    http_status: Optional[int]
    error_code: Optional[str]
    latency_ms: Optional[int]


@dataclass
class _KeyInfo:
    api_key_id: Optional[int]
    alias: str
    key_last4: Optional[str]
    provider: Optional[str]
    billing_mode: Optional[str]
    is_deleted: bool

    def to_dict(self) -> Dict[str, Any]:
        return {
            "api_key_id": self.api_key_id,
            "alias": self.alias,
            "key_last4": self.key_last4,
            "provider": self.provider,
            "billing_mode": self.billing_mode,
            "is_deleted": self.is_deleted,
        }


async def _load_rows(db: AsyncSession, q: UsageQuery) -> List[_Row]:
    start_utc = _local_midnight_utc_naive(q.start_date)
    end_utc = _local_midnight_utc_naive(q.end_date + datetime.timedelta(days=1))
    stmt = select(
        UsageLog.created_at,
        UsageLog.api_key_id,
        UsageLog.model,
        UsageLog.status,
        UsageLog.is_estimated,
        UsageLog.input_tokens,
        UsageLog.output_tokens,
        UsageLog.total_tokens,
        UsageLog.estimated_cost,
        UsageLog.http_status,
        UsageLog.error_code,
        UsageLog.latency_ms,
    ).where(UsageLog.created_at >= start_utc, UsageLog.created_at < end_utc)
    if q.api_key_id is not None:
        stmt = stmt.where(UsageLog.api_key_id == q.api_key_id)
    if q.model is not None:
        stmt = stmt.where(UsageLog.model == q.model)
    if q.status is not None:
        stmt = stmt.where(UsageLog.status == q.status)

    res = await db.execute(stmt)
    rows: List[_Row] = []
    for r in res.all():
        created = r[0]
        if created is None:
            continue
        local_date = _to_local(created).date()
        # 邊界保護：時區換算後仍須落在本機日期範圍內
        if local_date < q.start_date or local_date > q.end_date:
            continue
        rows.append(
            _Row(
                local_date=local_date,
                api_key_id=r[1],
                model=r[2] or "",
                status=(r[3] or "").lower(),
                is_estimated=bool(r[4]),
                input_tokens=int(r[5] or 0),
                output_tokens=int(r[6] or 0),
                total_tokens=int(r[7] or 0),
                cost=float(r[8]) if r[8] is not None else None,
                http_status=r[9],
                error_code=r[10],
                latency_ms=r[11],
            )
        )
    return rows


async def _load_keys(db: AsyncSession) -> Dict[int, _KeyInfo]:
    """只選取非機密欄位（#6）；含已軟刪除的 Key（#18 歷史統計）。"""
    stmt = select(
        APIKey.id,
        APIKey.alias,
        APIKey.key_last4,
        APIKey.provider,
        APIKey.billing_mode,
        APIKey.deleted_at,
    )
    res = await db.execute(stmt)
    out: Dict[int, _KeyInfo] = {}
    for r in res.all():
        out[int(r[0])] = _KeyInfo(
            api_key_id=int(r[0]),
            alias=r[1],
            key_last4=r[2],
            provider=r[3],
            billing_mode=r[4],
            is_deleted=r[5] is not None,
        )
    return out


def _key_info(keys: Dict[int, _KeyInfo], key_id: Optional[int]) -> _KeyInfo:
    if key_id is None:
        return _KeyInfo(None, NO_KEY_LABEL, None, None, None, False)
    info = keys.get(key_id)
    if info is None:
        return _KeyInfo(key_id, f"金鑰 #{key_id}（已不存在）", None, None, None, True)
    return info


@dataclass
class UsageReport:
    query: UsageQuery
    rows: List[_Row]
    keys: Dict[int, _KeyInfo] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        q = self.query
        totals = _Bucket()
        by_period: Dict[datetime.date, _Bucket] = {
            p: _Bucket() for p in iter_periods(q.start_date, q.end_date, q.group_by)
        }
        by_key: Dict[Optional[int], _Bucket] = {}
        by_model: Dict[str, _Bucket] = {}
        for row in self.rows:
            totals.add(row)
            by_period.setdefault(period_start(row.local_date, q.group_by), _Bucket()).add(row)
            by_key.setdefault(row.api_key_id, _Bucket()).add(row)
            by_model.setdefault(row.model, _Bucket()).add(row)

        key_rows = []
        for key_id, bucket in by_key.items():
            entry = _key_info(self.keys, key_id).to_dict()
            entry.update(bucket.to_dict())
            key_rows.append(entry)
        key_rows.sort(key=lambda x: (-x["total_tokens"], -x["calls"], str(x["alias"])))

        model_rows = [{"model": m, **b.to_dict()} for m, b in by_model.items()]
        model_rows.sort(key=lambda x: (-x["total_tokens"], -x["calls"], x["model"]))

        # 篩選選單：所有有紀錄或仍存在的 Key（含已刪除者以標示區分）
        filter_keys = [k.to_dict() for k in self.keys.values()]
        filter_keys.sort(key=lambda x: (x["is_deleted"], str(x["alias"])))

        return {
            "generated_at": datetime.datetime.now(UTC).isoformat(),
            "timezone": LOCAL_TZ_NAME,
            "range": {
                "range": q.range_key,
                "start": q.start_date.isoformat(),
                "end": q.end_date.isoformat(),
                "group_by": q.group_by,
            },
            "filters_applied": {
                "api_key_id": q.api_key_id,
                "model": q.model,
                "status": q.status,
            },
            "cost_is_estimated": True,
            "totals": totals.to_dict(),
            "series": [
                {"period": p.isoformat(), **b.to_dict()} for p, b in sorted(by_period.items())
            ],
            "by_key": key_rows,
            "by_model": model_rows,
            "filter_options": {
                "keys": filter_keys,
                "models": sorted({r.model for r in self.rows}),
            },
        }

    def csv_rows(self) -> Iterable[List[Any]]:
        """CSV：時段 × 金鑰 × 模型。只含別名與末 4 碼，不含金鑰（#6）。"""
        q = self.query
        groups: Dict[Tuple[datetime.date, Optional[int], str], _Bucket] = {}
        for row in self.rows:
            k = (period_start(row.local_date, q.group_by), row.api_key_id, row.model)
            groups.setdefault(k, _Bucket()).add(row)

        def _sort_key(item: Tuple[Tuple[datetime.date, Optional[int], str], _Bucket]):
            (p, key_id, model), _ = item
            return (p, -1 if key_id is None else key_id, model)

        for (p, key_id, model), b in sorted(groups.items(), key=_sort_key):
            info = _key_info(self.keys, key_id)
            d = b.to_dict()
            yield [
                p.isoformat(),
                info.alias,
                f"****{info.key_last4}" if info.key_last4 else "",
                info.provider or "",
                "是" if info.is_deleted else "否",
                model,
                d["calls"],
                d["success"],
                d["failed"],
                d["aborted"],
                d["rate_limited"],
                d["input_tokens"],
                d["output_tokens"],
                d["total_tokens"],
                d["estimated_tokens"],
                f"{d['cost_usd']:.6f}",
                d["unknown_cost_calls"],
            ]


CSV_HEADER = [
    "時段起始日",
    "金鑰別名",
    "金鑰末4碼",
    "供應商",
    "金鑰已刪除",
    "模型",
    "呼叫次數",
    "成功",
    "失敗",
    "中斷",
    "429次數",
    "輸入Token",
    "輸出Token",
    "總Token",
    "其中預估Token",
    "估算費用USD",
    "單價未知次數",
]


# D-067：除了 = + - @，Tab／換行開頭（OWASP 建議）與全形 ＝ ＋ － ＠（中文輸入法下 Excel 也可能當成公式）一併處理
_CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r", "\n", "＝", "＋", "－", "＠")


def _csv_safe(value: Any) -> Any:
    """防止試算表公式注入：以 = + - @（含全形）或 Tab／換行開頭的文字前面加單引號。"""
    if isinstance(value, str) and value[:1] in _CSV_FORMULA_PREFIXES:
        return "'" + value
    return value


def render_csv(report: UsageReport) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\r\n")
    writer.writerow(CSV_HEADER)
    for row in report.csv_rows():
        writer.writerow([_csv_safe(v) for v in row])
    # UTF-8 BOM：讓 Windows Excel 正確辨識中文
    return "﻿" + buf.getvalue()


async def build_usage_report(db: AsyncSession, q: UsageQuery) -> UsageReport:
    rows = await _load_rows(db, q)
    keys = await _load_keys(db)
    return UsageReport(query=q, rows=rows, keys=keys)
