"""add semantic and episodic memory records

Revision ID: 20260921_0007
Revises: 20260921_0006
Create Date: 2026-09-21
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "20260921_0007"
down_revision: Union[str, Sequence[str], None] = "20260921_0006"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "memory_records",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("memory_type", sa.String(length=20), nullable=False),
        sa.Column("category", sa.String(length=50), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("source_type", sa.String(length=20), nullable=False),
        sa.Column("source_conversation_id", sa.Uuid(), nullable=True),
        sa.Column("source_message_ids", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("confirmation_status", sa.String(length=20), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=20), server_default="active", nullable=False),
        sa.Column("vector_status", sa.String(length=20), server_default="disabled", nullable=False),
        sa.Column("embedding_model", sa.String(length=100), nullable=True),
        sa.Column("embedding_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "memory_type IN ('semantic', 'episodic')",
            name="ck_memory_records_valid_memory_type",
        ),
        sa.CheckConstraint(
            "source_type IN ('manual', 'conversation')",
            name="ck_memory_records_valid_source_type",
        ),
        sa.CheckConstraint(
            "confirmation_status IN ('pending', 'confirmed')",
            name="ck_memory_records_valid_confirmation_status",
        ),
        sa.CheckConstraint(
            "status IN ('active', 'disabled')", name="ck_memory_records_valid_status"
        ),
        sa.CheckConstraint(
            "vector_status IN ('disabled', 'pending', 'indexed', 'failed')",
            name="ck_memory_records_valid_vector_status",
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["source_conversation_id"], ["conversations.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_memory_records_user_type_status",
        "memory_records",
        ["user_id", "memory_type", "status"],
    )
    op.create_index(
        "ix_memory_records_conversation", "memory_records", ["source_conversation_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_memory_records_conversation", table_name="memory_records")
    op.drop_index("ix_memory_records_user_type_status", table_name="memory_records")
    op.drop_table("memory_records")
