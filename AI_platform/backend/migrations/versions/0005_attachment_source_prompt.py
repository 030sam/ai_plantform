"""Add source / prompt columns to attachments for generated images (D-049, Q44)

Revision ID: 0005_attachment_source_prompt
Revises: 0004_model_pricing_tiers
Create Date: 2026-12-02 22:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0005_attachment_source_prompt"
down_revision: Union[str, None] = "0004_model_pricing_tiers"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _existing_columns() -> set:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "attachments" not in set(inspector.get_table_names()):
        return set()
    return {c["name"] for c in inspector.get_columns("attachments")}


def upgrade() -> None:
    existing = _existing_columns()
    if not existing:
        return
    with op.batch_alter_table("attachments") as batch_op:
        if "source" not in existing:
            # 既有附件全部是使用者上傳，預設值 upload
            batch_op.add_column(sa.Column("source", sa.String(16), nullable=False, server_default="upload"))
        if "prompt" not in existing:
            batch_op.add_column(sa.Column("prompt", sa.Text(), nullable=True))


def downgrade() -> None:
    existing = _existing_columns()
    if not existing:
        return
    with op.batch_alter_table("attachments") as batch_op:
        if "prompt" in existing:
            batch_op.drop_column("prompt")
        if "source" in existing:
            batch_op.drop_column("source")
