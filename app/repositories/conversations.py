"""会话和消息Repository。"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Optional, Protocol, Sequence

from sqlalchemy import delete as sql_delete, desc, select
from sqlalchemy.orm import Session

from app.models import Conversation, Message


class ConversationRepository(Protocol):
    def create(self, user_id: uuid.UUID, title: str | None = None) -> Conversation: ...

    def get_for_user(self, conversation_id: uuid.UUID, user_id: uuid.UUID) -> Optional[Conversation]: ...

    def list_for_user(self, user_id: uuid.UUID, limit: int = 50) -> Sequence[Conversation]: ...

    def append_message(
        self,
        conversation_id: uuid.UUID,
        user_id: uuid.UUID,
        role: str,
        content: str,
        model_name: str | None = None,
        trace_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> Optional[Message]: ...

    def delete(self, conversation_id: uuid.UUID, user_id: uuid.UUID) -> bool: ...

    def list_messages(
        self, conversation_id: uuid.UUID, user_id: uuid.UUID, limit: int = 200
    ) -> Sequence[Message]: ...


class SqlAlchemyConversationRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def create(self, user_id: uuid.UUID, title: str | None = None) -> Conversation:
        conversation = Conversation(user_id=user_id, title=title)
        self.session.add(conversation)
        self.session.flush()
        return conversation

    def get_for_user(self, conversation_id: uuid.UUID, user_id: uuid.UUID) -> Optional[Conversation]:
        return self.session.scalar(
            select(Conversation).where(
                Conversation.id == conversation_id,
                Conversation.user_id == user_id,
            )
        )

    def list_for_user(self, user_id: uuid.UUID, limit: int = 50) -> Sequence[Conversation]:
        return self.session.scalars(
            select(Conversation)
            .where(
                Conversation.user_id == user_id,
                Conversation.status == "active",
            )
            .order_by(desc(Conversation.updated_at))
            .limit(limit)
        ).all()

    def append_message(
        self,
        conversation_id: uuid.UUID,
        user_id: uuid.UUID,
        role: str,
        content: str,
        model_name: str | None = None,
        trace_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> Optional[Message]:
        conversation = self.session.scalar(
            select(Conversation)
            .where(
                Conversation.id == conversation_id,
                Conversation.user_id == user_id,
                Conversation.status == "active",
            )
            .with_for_update()
        )
        if conversation is None:
            return None

        sequence_no = conversation.next_message_sequence
        now = datetime.now(timezone.utc)
        conversation.next_message_sequence += 1
        conversation.last_message_at = now
        conversation.updated_at = now
        message = Message(
            conversation_id=conversation.id,
            sequence_no=sequence_no,
            role=role,
            content=content,
            model_name=model_name,
            trace_id=trace_id,
            metadata_json=metadata or {},
        )
        self.session.add(message)
        self.session.flush()
        return message

    def list_messages(
        self,
        conversation_id: uuid.UUID,
        user_id: uuid.UUID,
        limit: int = 200,
    ) -> Sequence[Message]:
        conversation = self.get_for_user(conversation_id, user_id)
        if conversation is None:
            return []
        newest_first = self.session.scalars(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(desc(Message.sequence_no))
            .limit(limit)
        ).all()
        return list(reversed(newest_first))

    def archive(self, conversation_id: uuid.UUID, user_id: uuid.UUID) -> bool:
        conversation = self.get_for_user(conversation_id, user_id)
        if conversation is None:
            return False
        conversation.status = "archived"
        conversation.updated_at = datetime.now(timezone.utc)
        self.session.flush()
        return True

    def delete(self, conversation_id: uuid.UUID, user_id: uuid.UUID) -> bool:
        """硬删除用户自己的会话及消息；显式删消息以兼容未启用FK的测试数据库。"""

        conversation = self.get_for_user(conversation_id, user_id)
        if conversation is None:
            return False
        self.session.execute(sql_delete(Message).where(Message.conversation_id == conversation_id))
        self.session.delete(conversation)
        self.session.flush()
        return True
