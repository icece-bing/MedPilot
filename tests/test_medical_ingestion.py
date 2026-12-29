from __future__ import annotations

from datetime import date

import pytest
from argon2 import PasswordHasher
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.cli.db import ensure_roles
from app.core.exceptions import AuthorizationError, ConflictError, NotFoundError
from app.models import Base
from app.repositories.medical import SqlAlchemyMedicalRepository
from app.repositories.users import SqlAlchemyUserRepository
from app.services.health_profile_service import HealthProfileInput, HealthProfileService
from app.services.ingestion_service import IngestionService
from app.services.user_service import PasswordService, UserService


@pytest.fixture()
def session() -> Session:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False, autoflush=False) as db:
        ensure_roles(db)
        db.commit()
        yield db
    Base.metadata.drop_all(engine)


@pytest.fixture()
def services(session: Session, tmp_path):
    users = SqlAlchemyUserRepository(session)
    user_service = UserService(
        users,
        PasswordService(PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1)),
    )
    medical = SqlAlchemyMedicalRepository(session)
    ingestion = IngestionService(
        medical,
        users,
        upload_dir=str(tmp_path / "uploads"),
        max_bytes=1024 * 1024,
        chunk_size=200,
        chunk_overlap=30,
    )
    return user_service, HealthProfileService(medical, users), ingestion, medical


def test_health_profile_is_saved_for_current_user(services):
    users, profiles, _, _ = services
    user = users.register("profile_user", "password123")

    profile = profiles.upsert(
        user.id,
        HealthProfileInput(
            birth_date=date(2000, 1, 2),
            sex="female",
            height_cm=165,
            weight_kg=52,
            allergies=("青霉素", "青霉素", ""),
            chronic_conditions=("高血压",),
            consent_to_personalization=True,
        ),
    )

    assert profiles.get(user.id).user_id == user.id
    assert profile.allergies == ["青霉素"]
    assert profile.consent_to_personalization is True


def test_private_document_is_chunked_and_isolated(services):
    users, _, ingestion, medical = services
    owner = users.register("document_owner", "password123")
    stranger = users.register("document_stranger", "password123")
    admin = users.register("privacy_admin", "password123", role_code="admin")
    content = ("高血压患者应按医嘱监测血压。" * 40).encode("utf-8")

    document = ingestion.ingest(
        owner.id,
        "../我的病历.txt",
        content,
        title="个人血压记录",
    )

    assert document.ingestion_status == "ready"
    assert document.scope == "private"
    assert document.trust_level == "user_provided"
    assert document.owner_user_id == owner.id
    assert document.chunk_count > 1
    assert ".." not in document.storage_path
    assert document in ingestion.list_retrievable(owner.id)
    assert document not in ingestion.list_retrievable(stranger.id)
    assert document not in ingestion.list_visible(admin.id)
    with pytest.raises(NotFoundError):
        ingestion.preview_chunks(stranger.id, document.id)
    with pytest.raises(NotFoundError):
        ingestion.preview_chunks(admin.id, document.id)
    assert [item.chunk_index for item in medical.list_chunks(document.id)] == list(
        range(document.chunk_count)
    )


def test_authoritative_document_requires_admin_review(services):
    users, _, ingestion, _ = services
    normal = users.register("normal_uploader", "password123")
    admin = users.register("medical_admin", "password123", role_code="admin")
    content = "# 指南\n\n高血压诊疗应基于正式指南和临床判断。".encode("utf-8")

    with pytest.raises(AuthorizationError):
        ingestion.ingest(
            normal.id,
            "guide.md",
            content,
            title="高血压指南",
            scope="authoritative",
        )

    with pytest.raises(ValueError, match="来源机构"):
        ingestion.ingest(
            admin.id,
            "guide.md",
            content,
            title="缺少来源的指南",
            scope="authoritative",
        )

    document = ingestion.ingest(
        admin.id,
        "guide.md",
        content,
        title="高血压指南",
        scope="authoritative",
        source_name="示例医学组织",
        source_url="https://example.org/guide",
    )
    assert document.review_status == "pending"
    assert document not in ingestion.list_retrievable(normal.id)

    ingestion.review(admin.id, document.id, "approved")

    assert document.review_status == "approved"
    assert document.trust_level == "verified_authoritative"
    assert document.reviewed_by_user_id == admin.id
    assert document.reviewed_at is not None
    assert document in ingestion.list_retrievable(normal.id)


def test_duplicate_and_failed_pdf_are_auditable(services):
    users, _, ingestion, _ = services
    user = users.register("audit_user", "password123")
    content = "健康记录".encode("utf-8")
    ingestion.ingest(user.id, "record.txt", content, title="记录")

    with pytest.raises(ConflictError):
        ingestion.ingest(user.id, "copy.txt", content, title="重复记录")

    failed = ingestion.ingest(user.id, "broken.pdf", b"not a pdf", title="损坏文件")
    assert failed.ingestion_status == "failed"
    assert "有效PDF" in failed.error_message
