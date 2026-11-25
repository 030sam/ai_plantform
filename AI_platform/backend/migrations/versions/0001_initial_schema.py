"""Initial Phase 1 baseline schema (8 tables)

Revision ID: 0001_initial
Revises:
Create Date: 2026-11-25 21:25:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0001_initial"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "api_keys" not in existing_tables:
        op.create_table(
            "api_keys",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("alias", sa.String(length=64), nullable=False),
            sa.Column(
                "active_alias",
                sa.String(length=64),
                sa.Computed("CASE WHEN deleted_at IS NULL THEN alias ELSE NULL END"),
                nullable=True,
            ),
            sa.Column("provider", sa.String(length=32), nullable=False),
            sa.Column("encrypted_key", sa.Text(), nullable=True),
            sa.Column("key_last4", sa.String(length=8), nullable=False),
            sa.Column("base_url", sa.String(length=255), nullable=True),
            sa.Column("billing_mode", sa.String(length=16), nullable=False, server_default="free"),
            sa.Column("soft_limit_tokens", sa.Integer(), nullable=True),
            sa.Column("hard_limit_tokens", sa.Integer(), nullable=True),
            sa.Column("soft_limit_usd", sa.Numeric(precision=10, scale=4), nullable=True),
            sa.Column("hard_limit_usd", sa.Numeric(precision=10, scale=4), nullable=True),
            sa.Column("allow_unknown_price", sa.Boolean(), nullable=False, server_default=sa.text("0")),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("active_alias"),
        )
        op.create_index("ix_api_keys_deleted_at", "api_keys", ["deleted_at"], unique=False)

    if "chat_modes" not in existing_tables:
        op.create_table(
            "chat_modes",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("name", sa.String(length=64), nullable=False),
            sa.Column("mode_type", sa.String(length=32), nullable=False, server_default="custom"),
            sa.Column("system_prompt", sa.Text(), nullable=False),
            sa.Column("default_api_key_id", sa.Integer(), nullable=True),
            sa.Column("default_model", sa.String(length=64), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["default_api_key_id"], ["api_keys.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )

    if "conversations" not in existing_tables:
        op.create_table(
            "conversations",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("title", sa.String(length=128), nullable=False, server_default="新對話"),
            sa.Column("mode_id", sa.Integer(), nullable=True),
            sa.Column("is_pinned", sa.Boolean(), nullable=False, server_default=sa.text("0")),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["mode_id"], ["chat_modes.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )

    if "messages" not in existing_tables:
        op.create_table(
            "messages",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("conversation_id", sa.Integer(), nullable=False),
            sa.Column("role", sa.String(length=16), nullable=False),
            sa.Column("status", sa.String(length=16), nullable=False, server_default="completed"),
            sa.Column("content_blocks", sa.JSON(), nullable=False),
            sa.Column("api_key_id", sa.Integer(), nullable=True),
            sa.Column("model", sa.String(length=64), nullable=True),
            sa.Column("usage", sa.JSON(), nullable=True),
            sa.Column("metadata", sa.JSON(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["api_key_id"], ["api_keys.id"], ondelete="RESTRICT"),
            sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_messages_conversation_id", "messages", ["conversation_id"], unique=False)

    if "rate_limit_profiles" not in existing_tables:
        op.create_table(
            "rate_limit_profiles",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("api_key_id", sa.Integer(), nullable=False),
            sa.Column("model", sa.String(length=64), nullable=False),
            sa.Column("rpm", sa.Integer(), nullable=True),
            sa.Column("tpm", sa.Integer(), nullable=True),
            sa.Column("rpd", sa.Integer(), nullable=True),
            sa.Column("tpm_counts", sa.String(length=16), nullable=False, server_default="input"),
            sa.Column("tier", sa.String(length=16), nullable=False, server_default="free"),
            sa.Column("reset_timezone", sa.String(length=64), nullable=False, server_default="America/Los_Angeles"),
            sa.Column("source_note", sa.String(length=128), nullable=True),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["api_key_id"], ["api_keys.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("api_key_id", "model", name="uq_key_model"),
        )

    if "usage_logs" not in existing_tables:
        op.create_table(
            "usage_logs",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("api_key_id", sa.Integer(), nullable=True),
            sa.Column("model", sa.String(length=64), nullable=False),
            sa.Column("input_tokens", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("output_tokens", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("total_tokens", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("is_estimated", sa.Boolean(), nullable=False, server_default=sa.text("0")),
            sa.Column("estimated_cost", sa.Numeric(precision=10, scale=6), nullable=True),
            sa.Column("status", sa.String(length=16), nullable=False, server_default="success"),
            sa.Column("http_status", sa.Integer(), nullable=True),
            sa.Column("error_code", sa.String(length=64), nullable=True),
            sa.Column("error_message", sa.Text(), nullable=True),
            sa.Column("retry_after_seconds", sa.Integer(), nullable=True),
            sa.Column("latency_ms", sa.Integer(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["api_key_id"], ["api_keys.id"], ondelete="RESTRICT"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_usage_logs_created_at", "usage_logs", ["created_at"], unique=False)
        op.create_index("idx_usage_key_model_time", "usage_logs", ["api_key_id", "model", "created_at"], unique=False)

    if "model_pricing" not in existing_tables:
        op.create_table(
            "model_pricing",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("provider", sa.String(length=32), nullable=False),
            sa.Column("model", sa.String(length=64), nullable=False),
            sa.Column("input_price_per_m", sa.Numeric(precision=10, scale=4), nullable=False),
            sa.Column("output_price_per_m", sa.Numeric(precision=10, scale=4), nullable=False),
            sa.Column("source_note", sa.String(length=255), nullable=True),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("model"),
        )

    if "attachments" not in existing_tables:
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
    for tbl in (
        "attachments",
        "model_pricing",
        "usage_logs",
        "rate_limit_profiles",
        "messages",
        "conversations",
        "chat_modes",
        "api_keys",
    ):
        op.drop_table(tbl)
