"""add vector indexing state to document chunks

Revision ID: 20260920_0004
Revises: 20260920_0003
Create Date: 2026-09-20
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20260920_0004"
down_revision: Union[str, Sequence[str], None] = "20260920_0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "document_chunks",
        sa.Column("embedding_status", sa.String(length=20), server_default="pending", nullable=False),
    )
    op.add_column("document_chunks", sa.Column("embedding_model", sa.String(length=100), nullable=True))
    op.add_column("document_chunks", sa.Column("embedded_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("document_chunks", sa.Column("embedding_error", sa.Text(), nullable=True))
    op.create_check_constraint(
        "ck_document_chunks_valid_embedding_status",
        "document_chunks",
        "embedding_status IN ('pending', 'indexed', 'failed')",
    )
    op.create_index("ix_document_chunks_embedding_status", "document_chunks", ["embedding_status"])


def downgrade() -> None:
    op.drop_index("ix_document_chunks_embedding_status", table_name="document_chunks")
    op.drop_constraint("ck_document_chunks_valid_embedding_status", "document_chunks", type_="check")
    op.drop_column("document_chunks", "embedding_error")
    op.drop_column("document_chunks", "embedded_at")
    op.drop_column("document_chunks", "embedding_model")
    op.drop_column("document_chunks", "embedding_status")
