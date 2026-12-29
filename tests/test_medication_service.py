from __future__ import annotations

from typing import Any

import pytest
from argon2 import PasswordHasher
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.cli.db import ensure_roles
from app.core.exceptions import AuthorizationError, NotFoundError
from app.models import Base
from app.repositories.medical import SqlAlchemyMedicalRepository
from app.repositories.medications import SqlAlchemyMedicationRepository
from app.repositories.users import SqlAlchemyUserRepository
from app.services.health_profile_service import HealthProfileInput, HealthProfileService
from app.services.medication_service import MedicationRuleInput, MedicationService
from app.services.user_service import PasswordService, UserService


class FakeExtractor:
    def __init__(self, medications: list[dict[str, Any]]) -> None:
        self.medications = medications
        self.prompt = ""

    def chat_json(self, model: str, prompt: str) -> dict[str, Any]:
        self.prompt = prompt
        return {"medications": self.medications}


@pytest.fixture()
def session() -> Session:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as db:
        ensure_roles(db)
        db.commit()
        yield db
    Base.metadata.drop_all(engine)


@pytest.fixture()
def setup_services(session: Session):
    users_repo = SqlAlchemyUserRepository(session)
    users = UserService(
        users_repo,
        PasswordService(PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1)),
    )
    medical = SqlAlchemyMedicalRepository(session)
    medications = SqlAlchemyMedicationRepository(session)
    return users_repo, users, medical, medications


def test_extraction_only_supplies_data_and_rules_make_decisions(setup_services):
    users_repo, users, medical, repository = setup_services
    admin = users.register("med_admin", "password123", role_code="admin")
    user = users.register("med_user", "password123")
    HealthProfileService(medical, users_repo).upsert(
        user.id,
        HealthProfileInput(
            allergies=("药品甲",),
            chronic_conditions=("情况丙",),
            consent_to_personalization=True,
        ),
    )
    extractor = FakeExtractor(
        [
            {"drug_name": "药品甲", "dose_value": "5", "dose_unit": "mg", "frequency": "每日一次"},
            {"drug_name": "药品乙", "dose_value": "", "dose_unit": "", "frequency": ""},
        ]
    )
    service = MedicationService(repository, medical, users_repo, extractor)
    rule = service.create_rule(
        admin.id,
        MedicationRuleInput(
            rule_type="interaction",
            medication_a="药品甲",
            medication_b="药品乙",
            condition_name=None,
            severity="high",
            title="测试相互作用",
            description="测试规则命中",
            guidance="联系医生或药师核对",
            source_title="测试权威来源",
            source_url="https://example.org/rule",
            source_version="2026",
        ),
    )

    check = service.save_and_check(user.id, "药品甲5mg每日一次，药品乙。", "qwen2.5:3b")
    types = [item["finding_type"] for item in check.findings]

    assert "interaction" in types
    assert "exact_allergy_match" in types
    assert "incomplete_information" in types
    matched_rule = next(item for item in check.findings if item["finding_type"] == "interaction")
    assert matched_rule["rule_id"] == str(rule.id)
    assert matched_rule["source_url"] == "https://example.org/rule"
    assert "不判断相互作用" in extractor.prompt
    assert check.profile_snapshot["used_for_check"] is True


def test_unconsented_profile_is_not_used(setup_services):
    users_repo, users, medical, repository = setup_services
    user = users.register("no_consent_med", "password123")
    HealthProfileService(medical, users_repo).upsert(
        user.id,
        HealthProfileInput(allergies=("药品甲",), consent_to_personalization=False),
    )
    service = MedicationService(
        repository,
        medical,
        users_repo,
        FakeExtractor(
            [{"drug_name": "药品甲", "dose_value": "5", "dose_unit": "mg", "frequency": "每日一次"}]
        ),
    )

    check = service.save_and_check(user.id, "药品甲5mg每日一次", "qwen2.5:3b")

    assert check.profile_snapshot["used_for_check"] is False
    assert "exact_allergy_match" not in [item["finding_type"] for item in check.findings]


def test_check_history_is_user_isolated_and_deletable(setup_services):
    users_repo, users, medical, repository = setup_services
    owner = users.register("check_owner", "password123")
    stranger = users.register("check_stranger", "password123")
    service = MedicationService(
        repository,
        medical,
        users_repo,
        FakeExtractor([{"drug_name": "药品甲"}]),
    )
    check = service.save_and_check(owner.id, "药品甲", "qwen2.5:3b")

    assert service.list_checks(stranger.id) == []
    with pytest.raises(NotFoundError):
        service.delete_check(stranger.id, check.id)
    service.delete_check(owner.id, check.id)
    assert service.list_checks(owner.id) == []


def test_only_admin_can_create_source_grounded_rules(setup_services):
    users_repo, users, medical, repository = setup_services
    user = users.register("rule_user", "password123")
    service = MedicationService(repository, medical, users_repo, FakeExtractor([]))
    data = MedicationRuleInput(
        rule_type="interaction",
        medication_a="药品甲",
        medication_b="药品乙",
        condition_name=None,
        severity="warning",
        title="规则",
        description="说明",
        guidance="建议",
        source_title="来源",
        source_url="https://example.org/source",
    )

    with pytest.raises(AuthorizationError):
        service.create_rule(user.id, data)
