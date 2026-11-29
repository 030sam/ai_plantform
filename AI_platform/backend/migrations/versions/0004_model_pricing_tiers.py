"""Add optional long-context tier pricing columns to model_pricing (D-034)

Revision ID: 0004_model_pricing_tiers
Revises: 0003_widen_model_columns
Create Date: 2026-11-28 23:30:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0004_model_pricing_tiers"
down_revision: Union[str, None] = "0003_widen_model_columns"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_NEW_COLUMNS = (
    ("tier_threshold_tokens", sa.Integer()),
    ("input_price_per_m_above", sa.Numeric(10, 4)),
    ("output_price_per_m_above", sa.Numeric(10, 4)),
)


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "model_pricing" not in set(inspector.get_table_names()):
        return
    existing = {c["name"] for c in inspector.get_columns("model_pricing")}
    to_add = [(name, col_type) for name, col_type in _NEW_COLUMNS if name not in existing]
    if not to_add:
        return
    with op.batch_alter_table("model_pricing") as batch_op:
        for name, col_type in to_add:
            batch_op.add_column(sa.Column(name, col_type, nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "model_pricing" not in set(inspector.get_table_names()):
        return
    existing = {c["name"] for c in inspector.get_columns("model_pricing")}
    to_drop = [name for name, _ in _NEW_COLUMNS if name in existing]
    if not to_drop:
        return
    with op.batch_alter_table("model_pricing") as batch_op:
        for name in to_drop:
            batch_op.drop_column(name)
