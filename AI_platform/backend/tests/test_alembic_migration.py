import sqlite3
from pathlib import Path

from alembic import command
from alembic.config import Config

BACKEND_DIR = Path(__file__).resolve().parent.parent


def _alembic_cfg(db_url: str) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


def test_alembic_upgrade_head_on_fresh_sqlite_test_db(tmp_path: Path):
    """P1-30: 驗證全新 _test 資料庫執行 alembic upgrade head 可完整建出 8 張資料表與新欄位。"""
    db_file = tmp_path / "alembic_fresh_test.db"
    db_url = f"sqlite:///{db_file.as_posix()}"

    command.upgrade(_alembic_cfg(db_url), "head")

    conn = sqlite3.connect(str(db_file))
    try:
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        expected = {
            "api_keys",
            "attachments",
            "chat_modes",
            "conversations",
            "messages",
            "rate_limit_profiles",
            "usage_logs",
            "model_pricing",
            "alembic_version",
        }
        assert expected.issubset(tables)

        key_cols = {row[1] for row in conn.execute("PRAGMA table_info(api_keys)").fetchall()}
        assert "allow_unknown_price" in key_cols

        pricing_cols = {row[1] for row in conn.execute("PRAGMA table_info(model_pricing)").fetchall()}
        assert "source_note" in pricing_cols

        usage_cols = {row[1]: row[3] for row in conn.execute("PRAGMA table_info(usage_logs)").fetchall()}
        assert usage_cols.get("estimated_cost") == 0

        # D-049（Alembic 0005）：生成圖片的來源與提示詞
        att_cols = {row[1]: row for row in conn.execute("PRAGMA table_info(attachments)").fetchall()}
        assert "source" in att_cols and "prompt" in att_cols
        assert att_cols["source"][3] == 1  # NOT NULL
    finally:
        conn.close()


def test_alembic_stamp_baseline_and_upgrade_preserves_existing_data(tmp_path: Path):
    """P1-30: 模擬既有資料庫執行 alembic stamp 0001_initial 後升級 head，既有資料不遺失且欄位補齊。"""
    db_file = tmp_path / "alembic_legacy_test.db"
    db_url = f"sqlite:///{db_file.as_posix()}"

    conn = sqlite3.connect(str(db_file))
    try:
        conn.execute(
            """
            CREATE TABLE api_keys (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                alias VARCHAR(64) NOT NULL,
                provider VARCHAR(32) NOT NULL,
                encrypted_key TEXT,
                key_last4 VARCHAR(8) NOT NULL,
                billing_mode VARCHAR(16) NOT NULL DEFAULT 'free',
                created_at DATETIME NOT NULL,
                updated_at DATETIME NOT NULL,
                deleted_at DATETIME
            )
            """
        )
        conn.execute(
            "INSERT INTO api_keys (alias, provider, key_last4, billing_mode, created_at, updated_at) "
            "VALUES ('legacy-key', 'gemini', '9999', 'free', '2026-11-23T00:00:00', '2026-11-23T00:00:00')"
        )
        conn.commit()
    finally:
        conn.close()

    cfg = _alembic_cfg(db_url)
    command.stamp(cfg, "0001_initial")
    command.upgrade(cfg, "head")

    conn = sqlite3.connect(str(db_file))
    try:
        rows = conn.execute("SELECT alias, allow_unknown_price FROM api_keys").fetchall()
        assert rows == [("legacy-key", 0)]
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        assert "attachments" in tables
    finally:
        conn.close()
