"""从PostgreSQL读取经过权限过滤的文档块。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import uuid
from typing import Sequence

from sqlalchemy import and_, or_, select, update

from app.infrastructure.database import get_session_factory, session_scope
from app.models import DocumentChunk, MedicalDocument


@dataclass(frozen=True)
class SearchableChunk:
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    content: str
    title: str
    page_start: int | None
    section_title: str | None
    scope: str
    owner_user_id: uuid.UUID | None
    trust_level: str
    source_name: str | None
    source_url: str | None
    version: str | None

    def metadata(self) -> dict:
        return {
            "document_id": str(self.document_id),
            "title": self.title,
            "page": self.page_start,
            "section": self.section_title,
            "scope": self.scope,
            "owner_user_id": str(self.owner_user_id) if self.owner_user_id else None,
            "trust_level": self.trust_level,
            "source_name": self.source_name,
            "source_url": self.source_url,
            "version": self.version,
        }


def _public_condition():
    return and_(
        MedicalDocument.scope == "authoritative",
        MedicalDocument.ingestion_status == "ready",
        MedicalDocument.review_status == "approved",
        MedicalDocument.trust_level == "verified_authoritative",
    )


def _access_condition(user_id: uuid.UUID | None):
    if user_id is None:
        return _public_condition()
    return or_(
        _public_condition(),
        and_(
            MedicalDocument.scope == "private",
            MedicalDocument.owner_user_id == user_id,
            MedicalDocument.ingestion_status == "ready",
            MedicalDocument.review_status == "not_required",
            MedicalDocument.trust_level == "user_provided",
        ),
    )


def _parse_user_id(value: str | uuid.UUID | None) -> uuid.UUID | None:
    if isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value)) if value else None
    except ValueError:
        return None


class PostgresDocumentSearchRepository:
    """每次检索使用短生命周期Session，适合进程级ChatService复用。"""

    def __init__(self, database_url: str | None = None) -> None:
        self.database_url = database_url

    @staticmethod
    def _statement():
        return (
            select(DocumentChunk, MedicalDocument)
            .join(MedicalDocument, DocumentChunk.document_id == MedicalDocument.id)
        )

    @staticmethod
    def _to_chunk(row) -> SearchableChunk:
        chunk, document = row
        return SearchableChunk(
            chunk_id=chunk.id,
            document_id=document.id,
            content=chunk.content,
            title=document.title,
            page_start=chunk.page_start,
            section_title=chunk.section_title,
            scope=document.scope,
            owner_user_id=document.owner_user_id,
            trust_level=document.trust_level,
            source_name=document.source_name,
            source_url=document.source_url,
            version=document.version,
        )

    def accessible_chunks(self, user_id: str | uuid.UUID | None) -> list[SearchableChunk]:
        parsed = _parse_user_id(user_id)
        statement = self._statement().where(_access_condition(parsed)).order_by(DocumentChunk.id)
        with get_session_factory(self.database_url)() as session:
            return [self._to_chunk(row) for row in session.execute(statement).all()]

    def accessible_chunks_by_ids(
        self,
        user_id: str | uuid.UUID | None,
        chunk_ids: Sequence[str],
    ) -> dict[str, SearchableChunk]:
        parsed_ids: list[uuid.UUID] = []
        for value in chunk_ids:
            try:
                parsed_ids.append(uuid.UUID(str(value)))
            except ValueError:
                continue
        if not parsed_ids:
            return {}
        parsed_user = _parse_user_id(user_id)
        statement = self._statement().where(
            DocumentChunk.id.in_(parsed_ids),
            _access_condition(parsed_user),
        )
        with get_session_factory(self.database_url)() as session:
            chunks = [self._to_chunk(row) for row in session.execute(statement).all()]
        return {str(item.chunk_id): item for item in chunks}

    def pending_vector_chunks(self, limit: int = 100) -> list[SearchableChunk]:
        statement = (
            self._statement()
            .where(
                _access_condition(None) | and_(
                    MedicalDocument.scope == "private",
                    MedicalDocument.ingestion_status == "ready",
                    MedicalDocument.review_status == "not_required",
                    MedicalDocument.trust_level == "user_provided",
                ),
                DocumentChunk.embedding_status.in_(("pending", "failed")),
            )
            .order_by(DocumentChunk.created_at)
            .limit(max(1, min(limit, 1000)))
        )
        with get_session_factory(self.database_url)() as session:
            return [self._to_chunk(row) for row in session.execute(statement).all()]

    def mark_indexed(self, chunk_ids: Sequence[uuid.UUID], model: str) -> None:
        if not chunk_ids:
            return
        with session_scope(self.database_url) as session:
            session.execute(
                update(DocumentChunk)
                .where(DocumentChunk.id.in_(chunk_ids))
                .values(
                    embedding_status="indexed",
                    embedding_model=model,
                    embedded_at=datetime.now(timezone.utc),
                    embedding_error=None,
                )
            )

    def mark_failed(self, chunk_ids: Sequence[uuid.UUID], error: str) -> None:
        if not chunk_ids:
            return
        with session_scope(self.database_url) as session:
            session.execute(
                update(DocumentChunk)
                .where(DocumentChunk.id.in_(chunk_ids))
                .values(embedding_status="failed", embedding_error=error[:1000])
            )

    def reset_vector_state(self) -> int:
        with session_scope(self.database_url) as session:
            result = session.execute(
                update(DocumentChunk).values(
                    embedding_status="pending",
                    embedding_model=None,
                    embedded_at=None,
                    embedding_error=None,
                )
            )
            return int(result.rowcount or 0)
