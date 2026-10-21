"""add health profiles and dual-channel medical documents

Revision ID: 20260920_0002
Revises: 20260920_0001
Create Date: 2026-09-20
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "20260920_0002"
down_revision: Union[str, Sequence[str], None] = "20260920_0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "health_profiles",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("birth_date", sa.Date(), nullable=True),
        sa.Column("sex", sa.String(length=20), nullable=True),
        sa.Column("blood_type", sa.String(length=10), nullable=True),
        sa.Column("height_cm", sa.Float(), nullable=True),
        sa.Column("weight_kg", sa.Float(), nullable=True),
        sa.Column("allergies", postgresql.JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column("chronic_conditions", postgresql.JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column("current_medications", postgresql.JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("consent_to_personalization", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("sex IS NULL OR sex IN ('female', 'male', 'other', 'unknown')", name="valid_sex"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="fk_health_profiles_user_id_users", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id", name="pk_health_profiles"),
    )

    op.create_table(
        "medical_documents",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("uploaded_by_user_id", sa.Uuid(), nullable=False),
        sa.Column("owner_user_id", sa.Uuid(), nullable=True),
        sa.Column("scope", sa.String(length=20), nullable=False),
        sa.Column("trust_level", sa.String(length=32), nullable=False),
        sa.Column("ingestion_status", sa.String(length=20), server_default="processing", nullable=False),
        sa.Column("review_status", sa.String(length=20), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("original_filename", sa.String(length=255), nullable=False),
        sa.Column("media_type", sa.String(length=100), nullable=False),
        sa.Column("storage_path", sa.String(length=500), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("dedup_key", sa.String(length=160), nullable=False),
        sa.Column("source_name", sa.String(length=255), nullable=True),
        sa.Column("source_url", sa.String(length=1000), nullable=True),
        sa.Column("document_date", sa.Date(), nullable=True),
        sa.Column("version", sa.String(length=64), nullable=True),
        sa.Column("language", sa.String(length=16), server_default="zh", nullable=False),
        sa.Column("page_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("chunk_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("character_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("scope IN ('authoritative', 'private')", name="valid_scope"),
        sa.CheckConstraint("trust_level IN ('verified_authoritative', 'unverified', 'user_provided')", name="valid_trust_level"),
        sa.CheckConstraint("ingestion_status IN ('processing', 'ready', 'failed')", name="valid_ingestion_status"),
        sa.CheckConstraint("review_status IN ('not_required', 'pending', 'approved', 'rejected', 'superseded')", name="valid_review_status"),
        sa.CheckConstraint("(scope = 'private' AND owner_user_id IS NOT NULL) OR (scope = 'authoritative' AND owner_user_id IS NULL)", name="valid_scope_owner"),
        sa.ForeignKeyConstraint(["owner_user_id"], ["users.id"], name="fk_medical_documents_owner_user_id_users", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["uploaded_by_user_id"], ["users.id"], name="fk_medical_documents_uploaded_by_user_id_users", ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name="pk_medical_documents"),
        sa.UniqueConstraint("storage_path", name="uq_medical_documents_storage_path"),
        sa.UniqueConstraint("dedup_key", name="uq_medical_documents_dedup_key"),
    )
    op.create_index("ix_medical_documents_owner_created", "medical_documents", ["owner_user_id", "created_at"])
    op.create_index("ix_medical_documents_scope_review", "medical_documents", ["scope", "review_status"])

    op.create_table(
        "document_chunks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("page_start", sa.Integer(), nullable=True),
        sa.Column("page_end", sa.Integer(), nullable=True),
        sa.Column("section_title", sa.String(length=255), nullable=True),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("character_count", sa.Integer(), nullable=False),
        sa.Column("metadata", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["document_id"], ["medical_documents.id"], name="fk_document_chunks_document_id_medical_documents", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_document_chunks"),
        sa.UniqueConstraint("document_id", "chunk_index", name="uq_document_chunks_document_index"),
    )
    op.create_index("ix_document_chunks_document", "document_chunks", ["document_id", "chunk_index"])

    op.create_table(
        "ingestion_jobs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=20), server_default="running", nullable=False),
        sa.Column("parser_name", sa.String(length=64), nullable=False),
        sa.Column("statistics", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("status IN ('running', 'succeeded', 'failed')", name="valid_status"),
        sa.ForeignKeyConstraint(["document_id"], ["medical_documents.id"], name="fk_ingestion_jobs_document_id_medical_documents", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_ingestion_jobs"),
    )
    op.create_index("ix_ingestion_jobs_document_created", "ingestion_jobs", ["document_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_ingestion_jobs_document_created", table_name="ingestion_jobs")
    op.drop_table("ingestion_jobs")
    op.drop_index("ix_document_chunks_document", table_name="document_chunks")
    op.drop_table("document_chunks")
    op.drop_index("ix_medical_documents_scope_review", table_name="medical_documents")
    op.drop_index("ix_medical_documents_owner_created", table_name="medical_documents")
    op.drop_table("medical_documents")
    op.drop_table("health_profiles")
