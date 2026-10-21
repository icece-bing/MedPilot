"""个人健康档案和医学资料Repository。"""

from __future__ import annotations

import uuid
from typing import Optional, Protocol, Sequence

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.models import DocumentChunk, HealthProfile, IngestionJob, MedicalAnalysis, MedicalDocument


class MedicalRepository(Protocol):
    def flush(self) -> None: ...
    def get_profile(self, user_id: uuid.UUID) -> Optional[HealthProfile]: ...
    def save_profile(self, profile: HealthProfile) -> HealthProfile: ...
    def find_duplicate(self, dedup_key: str) -> Optional[MedicalDocument]: ...
    def add_document(self, document: MedicalDocument) -> MedicalDocument: ...
    def add_job(self, job: IngestionJob) -> IngestionJob: ...
    def add_chunks(self, chunks: Sequence[DocumentChunk]) -> None: ...
    def get_document(self, document_id: uuid.UUID) -> Optional[MedicalDocument]: ...
    def list_visible(self, user_id: uuid.UUID, is_admin: bool) -> list[MedicalDocument]: ...
    def list_retrievable(self, user_id: uuid.UUID) -> list[MedicalDocument]: ...
    def list_chunks(self, document_id: uuid.UUID, limit: int | None = None) -> list[DocumentChunk]: ...
    def add_analysis(self, analysis: MedicalAnalysis) -> MedicalAnalysis: ...
    def get_analysis_for_user(
        self, user_id: uuid.UUID, analysis_id: uuid.UUID
    ) -> Optional[MedicalAnalysis]: ...
    def list_analyses_for_user(
        self, user_id: uuid.UUID, limit: int = 50
    ) -> list[MedicalAnalysis]: ...
    def delete_analysis(self, analysis: MedicalAnalysis) -> None: ...


class SqlAlchemyMedicalRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def flush(self) -> None:
        self.session.flush()

    def get_profile(self, user_id: uuid.UUID) -> Optional[HealthProfile]:
        return self.session.get(HealthProfile, user_id)

    def save_profile(self, profile: HealthProfile) -> HealthProfile:
        self.session.add(profile)
        self.session.flush()
        return profile

    def find_duplicate(self, dedup_key: str) -> Optional[MedicalDocument]:
        return self.session.scalar(
            select(MedicalDocument).where(MedicalDocument.dedup_key == dedup_key)
        )

    def add_document(self, document: MedicalDocument) -> MedicalDocument:
        self.session.add(document)
        self.session.flush()
        return document

    def add_job(self, job: IngestionJob) -> IngestionJob:
        self.session.add(job)
        self.session.flush()
        return job

    def add_chunks(self, chunks: Sequence[DocumentChunk]) -> None:
        self.session.add_all(chunks)
        self.session.flush()

    def get_document(self, document_id: uuid.UUID) -> Optional[MedicalDocument]:
        return self.session.get(MedicalDocument, document_id)

    def list_visible(self, user_id: uuid.UUID, is_admin: bool) -> list[MedicalDocument]:
        statement = select(MedicalDocument).order_by(MedicalDocument.created_at.desc())
        if is_admin:
            statement = statement.where(
                or_(
                    and_(
                        MedicalDocument.scope == "private",
                        MedicalDocument.owner_user_id == user_id,
                    ),
                    MedicalDocument.scope == "authoritative",
                )
            )
        else:
            statement = statement.where(
                or_(
                    and_(
                        MedicalDocument.scope == "private",
                        MedicalDocument.owner_user_id == user_id,
                    ),
                    and_(
                        MedicalDocument.scope == "authoritative",
                        MedicalDocument.review_status == "approved",
                        MedicalDocument.ingestion_status == "ready",
                    ),
                )
            )
        return list(self.session.scalars(statement))

    def list_retrievable(self, user_id: uuid.UUID) -> list[MedicalDocument]:
        return list(
            self.session.scalars(
                select(MedicalDocument)
                .where(
                    MedicalDocument.ingestion_status == "ready",
                    or_(
                        and_(
                            MedicalDocument.scope == "private",
                            MedicalDocument.owner_user_id == user_id,
                            MedicalDocument.review_status == "not_required",
                        ),
                        and_(
                            MedicalDocument.scope == "authoritative",
                            MedicalDocument.review_status == "approved",
                            MedicalDocument.trust_level == "verified_authoritative",
                        ),
                    ),
                )
                .order_by(MedicalDocument.created_at.desc())
            )
        )

    def list_chunks(self, document_id: uuid.UUID, limit: int | None = None) -> list[DocumentChunk]:
        statement = (
            select(DocumentChunk)
            .where(DocumentChunk.document_id == document_id)
            .order_by(DocumentChunk.chunk_index)
        )
        if limit is not None:
            statement = statement.limit(limit)
        return list(self.session.scalars(statement))

    def add_analysis(self, analysis: MedicalAnalysis) -> MedicalAnalysis:
        self.session.add(analysis)
        self.session.flush()
        return analysis

    def get_analysis_for_user(
        self, user_id: uuid.UUID, analysis_id: uuid.UUID
    ) -> Optional[MedicalAnalysis]:
        return self.session.scalar(
            select(MedicalAnalysis).where(
                MedicalAnalysis.id == analysis_id,
                MedicalAnalysis.user_id == user_id,
            )
        )

    def list_analyses_for_user(
        self, user_id: uuid.UUID, limit: int = 50
    ) -> list[MedicalAnalysis]:
        return list(
            self.session.scalars(
                select(MedicalAnalysis)
                .where(MedicalAnalysis.user_id == user_id)
                .order_by(MedicalAnalysis.created_at.desc())
                .limit(max(1, min(limit, 200)))
            )
        )

    def delete_analysis(self, analysis: MedicalAnalysis) -> None:
        self.session.delete(analysis)
        self.session.flush()
