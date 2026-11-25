"""Ensure Phase 1 remediation columns and attachments table for stamped pre-Alembic DBs

Revision ID: 0002_p1_remediation
Revises: 0001_initial
Create Date: 2026-11-25 21:26:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0002_p1_remediation"
down_revision: Union[str, None] = "0001_initial"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _col_names(inspector: sa.Inspector, table_name: str) -> set[str]:
    return {c["name"] for c in inspector.get_columns(table_name)}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if "api_keys" in tables and "allow_unknown_price" not in _col_names(inspector, "api_keys"):
        op.add_column(
            "api_keys",
            sa.Column("allow_unknown_price", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        )

    if "rate_limit_profiles" in tables and "tier" not in _col_names(inspector, "rate_limit_profiles"):
        op.add_column(
            "rate_limit_profiles",
            sa.Column("tier", sa.String(length=16), nullable=False, server_default="free"),
        )

    if "conversations" in tables and "is_pinned" not in _col_names(inspector, "conversations"):
        op.add_column(
            "conversations",
            sa.Column("is_pinned", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        )

    if "model_pricing" in tables and "source_note" not in _col_names(inspector, "model_pricing"):
        op.add_column(
            "model_pricing",
            sa.Column("source_note", sa.String(length=255), nullable=True),
        )

    if "usage_logs" in tables:
        for col in inspector.get_columns("usage_logs"):
            if col["name"] == "estimated_cost" and not col.get("nullable", True):
                with op.batch_alter_table("usage_logs") as batch_op:
                    batch_op.alter_column(
                        "estimated_cost",
                        existing_type=sa.Numeric(precision=10, scale=6),
                        nullable=True,
                    )
                break

    if "attachments" not in tables:
        op.create_table(
            "attachments",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("conversation_id", sa.Integer(), nullable=False),
            sa.Column("message_id", sa.Integer(), nullable=True),
            sa.Column("attachment_type", sa.String(length=32), nullable=False, server_default="file"),
            sa.Column("original_filename", sa.String(length=255), nullable=False),
            sa.Column("mime_type", sa.String(length=128), nullable=False),
            sa.Column("file_size_bytes", sa.BigInteger(), nullable=False, server_default="0"),
            sa.Column("storage_relpath", sa.String(length=512), nullable=False),
            sa.Column("sha256", sa.String(length=64), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["message_id"], ["messages.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_attachments_conversation_id", "attachments", ["conversation_id"], unique=False)


def downgrade() -> None:
    pass
