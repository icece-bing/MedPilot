from __future__ import annotations

from typing import Any

import pytest
from argon2 import PasswordHasher
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.cli.db import ensure_roles
from app.core.exceptions import NotFoundError
from app.infrastructure.memory_vector_store import MemoryVectorHit
from app.models import Base
from app.repositories.conversations import SqlAlchemyConversationRepository
from app.repositories.memories import SqlAlchemyMemoryRepository
from app.repositories.users import SqlAlchemyUserRepository
from app.services.conversation_service import ConversationService
from app.services.memory_service import MemoryService
from app.services.user_service import PasswordService, UserService


class FakeGenerator:
    def __init__(self) -> None:
        self.response: dict[str, Any] = {}

    def chat_json(self, model: str, prompt: str) -> dict[str, Any]:
        return self.response


class FakeEmbedder:
    def embed_query(self, text: str) -> list[float]:
        return [1.0, 0.0]

    def embed_documents(self, texts):
        return [self.embed_query(item) for item in texts]


class FakeMemoryStore:
    def __init__(self) -> None:
        self.records: dict[str, tuple[str, str]] = {}

    def upsert(self, memory_id: str, user_id: str, content: str, vector) -> None:
        self.records[memory_id] = (user_id, content)

    def search(self, vector, user_id: str, limit: int):
        return [
            MemoryVectorHit(memory_id=memory_id, score=0.9)
            for memory_id, (owner, _) in self.records.items()
            if owner == user_id
        ][:limit]

    def delete(self, memory_id: str) -> None:
        self.records.pop(memory_id, None)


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
def setup_memory(session: Session):
    users_repo = SqlAlchemyUserRepository(session)
    users = UserService(
        users_repo,
        PasswordService(PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1)),
    )
    conversations_repo = SqlAlchemyConversationRepository(session)
    generator = FakeGenerator()
    semantic_store = FakeMemoryStore()
    episodic_store = FakeMemoryStore()
    memories = MemoryService(
        SqlAlchemyMemoryRepository(session),
        users_repo,
        conversations_repo,
        generator,
        embedder=FakeEmbedder(),
        vector_stores={"semantic": semantic_store, "episodic": episodic_store},
        embedding_model="fake-embedding",
    )
    return users, users_repo, conversations_repo, generator, memories, semantic_store, episodic_store


def test_confirmed_semantic_memory_is_vectorized_recalled_and_isolated(setup_memory):
    users, _, _, _, memories, semantic_store, _ = setup_memory
    owner = users.register("memory_owner", "password123")
    stranger = users.register("memory_stranger", "password123")

    record = memories.add_semantic(owner.id, "用户明确表示对青霉素过敏", "health_fact")

    assert record.vector_status == "indexed"
    assert str(record.id) in semantic_store.records
    assert memories.recall(owner.id, "我的青霉素过敏史") [0].memory_id == str(record.id)
    assert memories.recall(stranger.id, "青霉素") == []
    with pytest.raises(NotFoundError):
        memories.delete(stranger.id, record.id)


def test_conversation_candidate_requires_confirmation(setup_memory):
    users, _, conversations_repo, generator, memories, semantic_store, _ = setup_memory
    user = users.register("candidate_user", "password123")
    conversations = ConversationService(conversations_repo, SqlAlchemyUserRepository(conversations_repo.session))
    conversation = conversations.create(user.id, "偏好")
    message = conversations.append_message(user.id, conversation.id, "user", "以后请用简洁方式回答。")
    conversations.append_message(user.id, conversation.id, "assistant", "好的。")
    generator.response = {
        "memories": [
            {
                "category": "preference",
                "content": "用户偏好简洁回答",
                "evidence_message_ids": [str(message.id)],
            }
        ]
    }

    candidates = memories.extract_semantic_candidates(user.id, conversation.id, "fake-model")

    assert len(candidates) == 1
    assert candidates[0].confirmation_status == "pending"
    assert memories.recall(user.id, "回答偏好") == []
    memories.confirm(user.id, candidates[0].id)
    assert candidates[0].confirmation_status == "confirmed"
    assert str(candidates[0].id) in semantic_store.records
    assert memories.recall(user.id, "回答偏好")


def test_episode_uses_separate_collection_and_conversation_delete_cleans_memory(setup_memory):
    users, users_repo, conversations_repo, generator, memories, _, episodic_store = setup_memory
    user = users.register("episode_user", "password123")
    conversations = ConversationService(conversations_repo, users_repo, memory_cleanup=memories)
    conversation = conversations.create(user.id, "高血压咨询")
    conversations.append_message(user.id, conversation.id, "user", "高血压有哪些症状？")
    conversations.append_message(user.id, conversation.id, "assistant", "回答引用了知识库来源。")
    generator.response = {"summary": "用户咨询了高血压症状。", "topics": ["高血压"]}

    episode = memories.create_episode(user.id, conversation.id, "fake-model")

    assert episode.memory_type == "episodic"
    assert str(episode.id) in episodic_store.records
    conversations.delete(user.id, conversation.id)
    assert memories.list_for_user(user.id) == []
    assert str(episode.id) not in episodic_store.records
