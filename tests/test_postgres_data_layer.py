from __future__ import annotations

import pytest
from argon2 import PasswordHasher
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.cli.db import ensure_roles
from app.core.exceptions import AuthenticationError, ConflictError, NotFoundError
from app.models import Base, Conversation, Message
from app.repositories.conversations import SqlAlchemyConversationRepository
from app.repositories.users import SqlAlchemyUserRepository
from app.services.conversation_service import ConversationService
from app.services.user_service import PasswordService, UserService


@pytest.fixture()
def session() -> Session:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as db:
        ensure_roles(db)
        db.commit()
        yield db
    Base.metadata.drop_all(engine)


def user_service(session: Session) -> UserService:
    fast_hasher = PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1)
    return UserService(
        SqlAlchemyUserRepository(session),
        PasswordService(fast_hasher),
    )


def test_user_password_is_hashed_and_roles_are_persisted(session: Session):
    service = user_service(session)

    user = service.register("Alice", "password123", display_name="Alice", role_code="user")
    session.commit()

    assert user.username == "alice"
    assert user.password_hash != "password123"
    assert user.password_hash.startswith("$argon2")
    assert [role.code for role in user.roles] == ["user"]
    assert service.authenticate("ALICE", "password123").id == user.id
    with pytest.raises(AuthenticationError):
        service.authenticate("alice", "wrong-password")
    with pytest.raises(ConflictError):
        service.register("alice", "another-password")


def test_legacy_short_password_is_hashed_and_marked_for_change(session: Session):
    service = user_service(session)

    user = service.import_legacy_user("legacy_user", "12345", "user")
    session.commit()

    assert user.password_hash != "12345"
    assert user.must_change_password is True
    assert service.authenticate("legacy_user", "12345").id == user.id


def test_all_legacy_imports_require_password_change(session: Session):
    user = user_service(session).import_legacy_user("legacy_strong", "old-password-123", "user")

    assert user.must_change_password is True


def test_legacy_user_must_change_password_before_normal_use(session: Session):
    service = user_service(session)
    user = service.import_legacy_user("legacy_change", "12345", "user")

    with pytest.raises(AuthenticationError):
        service.change_password(user.id, "wrong-current", "new-password-123")

    service.change_password(user.id, "12345", "new-password-123")
    session.commit()

    assert user.must_change_password is False
    assert service.authenticate("legacy_change", "new-password-123").id == user.id
    with pytest.raises(AuthenticationError):
        service.authenticate("legacy_change", "12345")


def test_conversation_messages_are_ordered_and_isolated_by_user(session: Session):
    users = SqlAlchemyUserRepository(session)
    first = user_service(session).register("first_user", "password123")
    second = user_service(session).register("second_user", "password123")
    conversations = SqlAlchemyConversationRepository(session)
    service = ConversationService(conversations, users)

    conversation = service.create(first.id, "高血压咨询")
    user_message = service.append_message(
        first.id,
        conversation.id,
        "user",
        "高血压有哪些症状？",
    )
    assistant_message = service.append_message(
        first.id,
        conversation.id,
        "assistant",
        "可能出现头晕、眼花等症状。",
        model_name="qwen2.5:3b",
        trace_id="trace-1",
        metadata={"intents": ["查询疾病的症状"]},
    )
    session.commit()

    assert user_message.sequence_no == 1
    assert assistant_message.sequence_no == 2
    assert assistant_message.metadata_json["intents"] == ["查询疾病的症状"]
    assert [item.role for item in service.history(first.id, conversation.id)] == ["user", "assistant"]
    assert service.list_for_user(second.id) == []
    with pytest.raises(NotFoundError):
        service.history(second.id, conversation.id)


def test_archived_conversation_rejects_new_messages(session: Session):
    users = SqlAlchemyUserRepository(session)
    user = user_service(session).register("archive_user", "password123")
    service = ConversationService(SqlAlchemyConversationRepository(session), users)
    conversation = service.create(user.id, "待归档")

    service.archive(user.id, conversation.id)

    assert service.list_for_user(user.id) == []
    with pytest.raises(NotFoundError):
        service.append_message(user.id, conversation.id, "user", "还能继续吗？")


def test_delete_conversation_removes_messages_and_enforces_owner(session: Session):
    users = SqlAlchemyUserRepository(session)
    owner = user_service(session).register("delete_owner", "password123")
    other = user_service(session).register("delete_other", "password123")
    service = ConversationService(SqlAlchemyConversationRepository(session), users)
    conversation = service.create(owner.id, "需要删除的对话")
    service.append_message(owner.id, conversation.id, "user", "高血压有哪些症状？")
    service.append_message(owner.id, conversation.id, "assistant", "可能出现头晕。")

    with pytest.raises(NotFoundError):
        service.delete(other.id, conversation.id)
    assert session.scalar(select(func.count()).select_from(Message)) == 2

    service.delete(owner.id, conversation.id)
    session.flush()

    assert session.get(Conversation, conversation.id) is None
    assert session.scalar(select(func.count()).select_from(Message)) == 0


def test_history_limit_returns_most_recent_messages_in_chronological_order(session: Session):
    users = SqlAlchemyUserRepository(session)
    user = user_service(session).register("recent_user", "password123")
    service = ConversationService(SqlAlchemyConversationRepository(session), users)
    conversation = service.create(user.id, "最近消息")
    for index in range(1, 6):
        service.append_message(user.id, conversation.id, "user", f"消息{index}")

    recent = service.history(user.id, conversation.id, limit=2)

    assert [item.content for item in recent] == ["消息4", "消息5"]
    assert [item.sequence_no for item in recent] == [4, 5]
