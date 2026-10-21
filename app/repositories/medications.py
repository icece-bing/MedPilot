"""用药清单、规则和检查历史Repository。"""

from __future__ import annotations

import uuid
from typing import Optional, Protocol, Sequence

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import MedicationCheck, MedicationEntry, MedicationRule


class MedicationRepository(Protocol):
    def replace_entries(
        self, user_id: uuid.UUID, entries: Sequence[MedicationEntry]
    ) -> list[MedicationEntry]: ...
    def list_entries(self, user_id: uuid.UUID) -> list[MedicationEntry]: ...
    def add_rule(self, rule: MedicationRule) -> MedicationRule: ...
    def list_rules(self, *, include_inactive: bool = False) -> list[MedicationRule]: ...
    def get_rule(self, rule_id: uuid.UUID) -> Optional[MedicationRule]: ...
    def add_check(self, check: MedicationCheck) -> MedicationCheck: ...
    def list_checks(self, user_id: uuid.UUID, limit: int = 50) -> list[MedicationCheck]: ...
    def get_check_for_user(
        self, user_id: uuid.UUID, check_id: uuid.UUID
    ) -> Optional[MedicationCheck]: ...
    def delete_check(self, check: MedicationCheck) -> None: ...
    def flush(self) -> None: ...


class SqlAlchemyMedicationRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def replace_entries(
        self, user_id: uuid.UUID, entries: Sequence[MedicationEntry]
    ) -> list[MedicationEntry]:
        self.session.execute(delete(MedicationEntry).where(MedicationEntry.user_id == user_id))
        self.session.add_all(entries)
        self.session.flush()
        return list(entries)

    def list_entries(self, user_id: uuid.UUID) -> list[MedicationEntry]:
        return list(
            self.session.scalars(
                select(MedicationEntry)
                .where(MedicationEntry.user_id == user_id)
                .order_by(MedicationEntry.created_at, MedicationEntry.id)
            )
        )

    def add_rule(self, rule: MedicationRule) -> MedicationRule:
        self.session.add(rule)
        self.session.flush()
        return rule

    def list_rules(self, *, include_inactive: bool = False) -> list[MedicationRule]:
        statement = select(MedicationRule).order_by(MedicationRule.created_at.desc())
        if not include_inactive:
            statement = statement.where(MedicationRule.status == "active")
        return list(self.session.scalars(statement))

    def get_rule(self, rule_id: uuid.UUID) -> Optional[MedicationRule]:
        return self.session.get(MedicationRule, rule_id)

    def add_check(self, check: MedicationCheck) -> MedicationCheck:
        self.session.add(check)
        self.session.flush()
        return check

    def list_checks(self, user_id: uuid.UUID, limit: int = 50) -> list[MedicationCheck]:
        return list(
            self.session.scalars(
                select(MedicationCheck)
                .where(MedicationCheck.user_id == user_id)
                .order_by(MedicationCheck.created_at.desc())
                .limit(max(1, min(limit, 200)))
            )
        )

    def get_check_for_user(
        self, user_id: uuid.UUID, check_id: uuid.UUID
    ) -> Optional[MedicationCheck]:
        return self.session.scalar(
            select(MedicationCheck).where(
                MedicationCheck.id == check_id,
                MedicationCheck.user_id == user_id,
            )
        )

    def delete_check(self, check: MedicationCheck) -> None:
        self.session.delete(check)
        self.session.flush()

    def flush(self) -> None:
        self.session.flush()
