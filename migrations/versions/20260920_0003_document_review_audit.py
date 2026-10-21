"""add medical document review audit fields

Revision ID: 20260920_0003
Revises: 20260920_0002
Create Date: 2026-09-20
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20260920_0003"
down_revision: Union[str, Sequence[str], None] = "20260920_0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("medical_documents", sa.Column("reviewed_by_user_id", sa.Uuid(), nullable=True))
    op.add_column("medical_documents", sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True))
    op.create_foreign_key(
        "fk_medical_documents_reviewed_by_user_id_users",
        "medical_documents",
        "users",
        ["reviewed_by_user_id"],
        ["id"],
        ondelete="RESTRICT",
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_medical_documents_reviewed_by_user_id_users",
        "medical_documents",
        type_="foreignkey",
    )
    op.drop_column("medical_documents", "reviewed_at")
    op.drop_column("medical_documents", "reviewed_by_user_id")
