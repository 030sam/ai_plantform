import pytest
import datetime
from pathlib import Path
from app.services.limit_reference import LimitReferenceService


def test_reference_stale_detection_t19(tmp_path: Path):
    """
    T-19: 過期偵測測試
    last_reviewed 距今 <= 30 天不過期、> 30 天回傳 stale=true 與天數
    缺少 last_reviewed 視為過期
    """
    today = datetime.date.today()

    # 1. 20 天前 reviewed (未逾期)
    recent_date = (today - datetime.timedelta(days=20)).isoformat()
    f1 = tmp_path / "recent.json"
    f1.write_text(f'{{"schema_version": 1, "last_reviewed": "{recent_date}", "review_interval_days": 30}}', encoding="utf-8")
    svc1 = LimitReferenceService(f1)
    meta1 = svc1.get_meta()
    assert meta1["stale"] is False
    assert meta1["stale_days"] == 20

    # 2. 45 天前 reviewed (已逾期)
    stale_date = (today - datetime.timedelta(days=45)).isoformat()
    f2 = tmp_path / "stale.json"
    f2.write_text(f'{{"schema_version": 1, "last_reviewed": "{stale_date}", "review_interval_days": 30}}', encoding="utf-8")
    svc2 = LimitReferenceService(f2)
    meta2 = svc2.get_meta()
    assert meta2["stale"] is True
    assert meta2["stale_days"] == 45

    # 3. 缺少 last_reviewed
    f3 = tmp_path / "no_date.json"
    f3.write_text('{"schema_version": 1, "review_interval_days": 30}', encoding="utf-8")
    svc3 = LimitReferenceService(f3)
    meta3 = svc3.get_meta()
    assert meta3["stale"] is True
