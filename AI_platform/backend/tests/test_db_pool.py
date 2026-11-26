import importlib
import sys
from unittest.mock import patch

import sqlalchemy
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DisconnectionError
from sqlalchemy.pool import QueuePool

from app.core.config import settings


def test_mysql_engine_enforces_pool_pre_ping_and_recycle_t08():
    """T-08: 驗證非 SQLite (MySQL) 引擎配置必須包含 pool_pre_ping=True 與 pool_recycle=3600。"""
    captured_kwargs = {}

    def fake_create_async_engine(url, **kwargs):
        captured_kwargs["url"] = url
        captured_kwargs.update(kwargs)
        return object()

    with patch.object(settings, "DATABASE_URL", "mysql+aiomysql://u:p@127.0.0.1:3306/ai_platform_test"), \
         patch("sqlalchemy.ext.asyncio.create_async_engine", side_effect=fake_create_async_engine):
        if "app.core.database" in sys.modules:
            importlib.reload(sys.modules["app.core.database"])
        else:
            importlib.import_module("app.core.database")

    try:
        assert captured_kwargs.get("pool_pre_ping") is True
        assert captured_kwargs.get("pool_recycle") == 3600
    finally:
        # 還原 database 模組與原始設定一致
        importlib.reload(sys.modules["app.core.database"])


def test_pool_pre_ping_recovers_from_closed_connection_t08(tmp_path):
    """T-08: 模擬資料庫連線被伺服器中斷後，pool_pre_ping=True 能自動捨棄舊連線並使下一次查詢成功。"""
    db_path = tmp_path / "pool_test.db"
    engine = create_engine(
        f"sqlite:///{db_path.as_posix()}",
        poolclass=QueuePool,
        pool_size=1,
        max_overflow=0,
        pool_pre_ping=True,
        pool_recycle=3600,
    )

    with engine.connect() as conn:
        assert conn.execute(text("SELECT 1")).scalar() == 1
        old_dbapi = conn.connection.dbapi_connection

    # 模擬既有連線池中的連線在伺服器端已斷線：首次 pre-ping 觸發 DisconnectionError 後自動捨棄舊連線並重建新連線
    ping_calls = {"count": 0}
    orig_do_ping = engine.dialect.do_ping

    def flaky_do_ping(dbapi_connection):
        ping_calls["count"] += 1
        if ping_calls["count"] == 1:
            raise DisconnectionError("模擬 MySQL 伺服器關閉逾時連線 (Lost connection)")
        return orig_do_ping(dbapi_connection)

    with patch.object(engine.dialect, "do_ping", side_effect=flaky_do_ping):
        with engine.connect() as conn2:
            assert conn2.execute(text("SELECT 42")).scalar() == 42
            new_dbapi = conn2.connection.dbapi_connection

    assert ping_calls["count"] == 1
    assert new_dbapi is not old_dbapi
    engine.dispose()
