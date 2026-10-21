"""add medication lists, reviewed rules and check history

Revision ID: 20260921_0006
Revises: 20260921_0005
Create Date: 2026-09-21
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "20260921_0006"
down_revision: Union[str, Sequence[str], None] = "20260921_0005"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "medication_entries",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("drug_name", sa.String(length=255), nullable=False),
        sa.Column("normalized_name", sa.String(length=255), nullable=False),
        sa.Column("dose_value", sa.String(length=64), nullable=True),
        sa.Column("dose_unit", sa.String(length=64), nullable=True),
        sa.Column("frequency", sa.String(length=255), nullable=True),
        sa.Column("route", sa.String(length=100), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_medication_entries_user_created", "medication_entries", ["user_id", "created_at"]
    )

    op.create_table(
        "medication_rules",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("rule_type", sa.String(length=32), nullable=False),
        sa.Column("medication_a", sa.String(length=255), nullable=False),
        sa.Column("medication_a_aliases", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("medication_b", sa.String(length=255), nullable=True),
        sa.Column("medication_b_aliases", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("condition_name", sa.String(length=255), nullable=True),
        sa.Column("condition_aliases", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("severity", sa.String(length=20), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("guidance", sa.Text(), nullable=False),
        sa.Column("source_title", sa.String(length=500), nullable=False),
        sa.Column("source_url", sa.String(length=1000), nullable=False),
        sa.Column("source_version", sa.String(length=100), nullable=True),
        sa.Column("status", sa.String(length=20), server_default="active", nullable=False),
        sa.Column("reviewed_by_user_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "rule_type IN ('interaction', 'contraindication', 'allergy')",
            name="ck_medication_rules_valid_rule_type",
        ),
        sa.CheckConstraint(
            "severity IN ('info', 'warning', 'high', 'critical')",
            name="ck_medication_rules_valid_severity",
        ),
        sa.CheckConstraint(
            "status IN ('active', 'inactive')", name="ck_medication_rules_valid_status"
        ),
        sa.ForeignKeyConstraint(
            ["reviewed_by_user_id"], ["users.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_medication_rules_status_type", "medication_rules", ["status", "rule_type"]
    )

    op.create_table(
        "medication_checks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("input_text", sa.Text(), nullable=False),
        sa.Column("medications_snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("profile_snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("findings", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("model_name", sa.String(length=100), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_medication_checks_user_created", "medication_checks", ["user_id", "created_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_medication_checks_user_created", table_name="medication_checks")
    op.drop_table("medication_checks")
    op.drop_index("ix_medication_rules_status_type", table_name="medication_rules")
    op.drop_table("medication_rules")
    op.drop_index("ix_medication_entries_user_created", table_name="medication_entries")
    op.drop_table("medication_entries")
