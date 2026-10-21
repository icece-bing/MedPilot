"""语义记忆和情景记忆Repository。"""

from __future__ import annotations

import uuid
from typing import Optional, Protocol, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import MemoryRecord


class MemoryRepository(Protocol):
    def add(self, record: MemoryRecord) -> MemoryRecord: ...
    def get_for_user(self, user_id: uuid.UUID, memory_id: uuid.UUID) -> Optional[MemoryRecord]: ...
    def find_duplicate(
        self, user_id: uuid.UUID, memory_type: str, content: str
    ) -> Optional[MemoryRecord]: ...
    def list_for_user(
        self, user_id: uuid.UUID, *, memory_type: str | None = None, limit: int = 200
    ) -> list[MemoryRecord]: ...
    def list_recallable(self, user_id: uuid.UUID, limit: int = 500) -> list[MemoryRecord]: ...
    def get_recallable_by_ids(
        self, user_id: uuid.UUID, memory_ids: Sequence[uuid.UUID]
    ) -> dict[uuid.UUID, MemoryRecord]: ...
    def list_for_conversation(
        self, user_id: uuid.UUID, conversation_id: uuid.UUID
    ) -> list[MemoryRecord]: ...
    def delete(self, record: MemoryRecord) -> None: ...
    def flush(self) -> None: ...


class SqlAlchemyMemoryRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def add(self, record: MemoryRecord) -> MemoryRecord:
        self.session.add(record)
        self.session.flush()
        return record

    def get_for_user(self, user_id: uuid.UUID, memory_id: uuid.UUID) -> Optional[MemoryRecord]:
        return self.session.scalar(
            select(MemoryRecord).where(
                MemoryRecord.id == memory_id,
                MemoryRecord.user_id == user_id,
            )
        )

    def find_duplicate(
        self, user_id: uuid.UUID, memory_type: str, content: str
    ) -> Optional[MemoryRecord]:
        return self.session.scalar(
            select(MemoryRecord).where(
                MemoryRecord.user_id == user_id,
                MemoryRecord.memory_type == memory_type,
                MemoryRecord.content == content,
                MemoryRecord.status == "active",
            )
        )

    def list_for_user(
        self, user_id: uuid.UUID, *, memory_type: str | None = None, limit: int = 200
    ) -> list[MemoryRecord]:
        statement = select(MemoryRecord).where(MemoryRecord.user_id == user_id)
        if memory_type:
            statement = statement.where(MemoryRecord.memory_type == memory_type)
        return list(
            self.session.scalars(
                statement.order_by(MemoryRecord.updated_at.desc()).limit(max(1, min(limit, 500)))
            )
        )

    def list_recallable(self, user_id: uuid.UUID, limit: int = 500) -> list[MemoryRecord]:
        return list(
            self.session.scalars(
                select(MemoryRecord)
                .where(
                    MemoryRecord.user_id == user_id,
                    MemoryRecord.status == "active",
                    MemoryRecord.confirmation_status == "confirmed",
                )
                .order_by(MemoryRecord.updated_at.desc())
                .limit(max(1, min(limit, 1000)))
            )
        )

    def get_recallable_by_ids(
        self, user_id: uuid.UUID, memory_ids: Sequence[uuid.UUID]
    ) -> dict[uuid.UUID, MemoryRecord]:
        if not memory_ids:
            return {}
        records = self.session.scalars(
            select(MemoryRecord).where(
                MemoryRecord.id.in_(memory_ids),
                MemoryRecord.user_id == user_id,
                MemoryRecord.status == "active",
                MemoryRecord.confirmation_status == "confirmed",
            )
        )
        return {item.id: item for item in records}

    def list_for_conversation(
        self, user_id: uuid.UUID, conversation_id: uuid.UUID
    ) -> list[MemoryRecord]:
        return list(
            self.session.scalars(
                select(MemoryRecord).where(
                    MemoryRecord.user_id == user_id,
                    MemoryRecord.source_conversation_id == conversation_id,
                )
            )
        )

    def delete(self, record: MemoryRecord) -> None:
        self.session.delete(record)
        self.session.flush()

    def flush(self) -> None:
        self.session.flush()
