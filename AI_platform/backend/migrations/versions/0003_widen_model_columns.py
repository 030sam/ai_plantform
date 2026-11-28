"""Widen model name columns from String(64) to String(255) for long self-hosted model IDs (P-05)

Revision ID: 0003_widen_model_columns
Revises: 0002_p1_remediation
Create Date: 2026-11-28 22:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0003_widen_model_columns"
down_revision: Union[str, None] = "0002_p1_remediation"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TARGET_COLUMNS = (
    ("messages", "model", True),
    ("usage_logs", "model", False),
    ("chat_modes", "default_model", True),
    ("model_pricing", "model", False),
    ("rate_limit_profiles", "model", False),
)


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    for table_name, col_name, is_nullable in _TARGET_COLUMNS:
        if table_name not in tables:
            continue
        cols = {c["name"]: c for c in inspector.get_columns(table_name)}
        col_info = cols.get(col_name)
        if not col_info:
            continue
        curr_len = getattr(col_info.get("type"), "length", None)
        if curr_len is not None and curr_len >= 255:
            continue
        with op.batch_alter_table(table_name) as batch_op:
            batch_op.alter_column(
                col_name,
                existing_type=sa.String(length=curr_len or 64),
                type_=sa.String(length=255),
                existing_nullable=is_nullable,
                nullable=is_nullable,
            )


def downgrade() -> None:
    # P-24：刻意不縮回 String(64)。
    # 縮短欄位會讓既有的長模型名稱（例如 LM Studio 的 org/xxx-GGUF）被截斷或使 ALTER 失敗，造成資料遺失；
    # 放寬到 255 對舊版程式完全相容，因此回退版本時保留較寬的欄位即可，不需要任何資料庫變更。
    pass
