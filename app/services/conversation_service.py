"""会话与消息业务服务。"""

from __future__ import annotations

import uuid
from typing import Any, Protocol, Sequence

from app.core.exceptions import NotFoundError
from app.models import Conversation, Message
from app.repositories.conversations import ConversationRepository
from app.repositories.users import UserRepository


VALID_MESSAGE_ROLES = {"system", "user", "assistant", "tool"}


class ConversationMemoryCleanup(Protocol):
    def delete_for_conversation(
        self, user_id: uuid.UUID, conversation_id: uuid.UUID
    ) -> None: ...


class ConversationService:
    def __init__(
        self,
        conversations: ConversationRepository,
        users: UserRepository,
        memory_cleanup: ConversationMemoryCleanup | None = None,
    ) -> None:
        self.conversations = conversations
        self.users = users
        self.memory_cleanup = memory_cleanup

    def create(self, user_id: uuid.UUID, title: str | None = None) -> Conversation:
        user = self.users.get_by_id(user_id)
        if user is None or not user.is_active:
            raise NotFoundError("用户不存在或已停用")
        clean_title = title.strip()[:200] if title and title.strip() else None
        return self.conversations.create(user_id, clean_title)

    def list_for_user(self, user_id: uuid.UUID, limit: int = 50) -> Sequence[Conversation]:
        return self.conversations.list_for_user(user_id, max(1, min(limit, 100)))

    def append_message(
        self,
        user_id: uuid.UUID,
        conversation_id: uuid.UUID,
        role: str,
        content: str,
        model_name: str | None = None,
        trace_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> Message:
        if role not in VALID_MESSAGE_ROLES:
            raise ValueError(f"不支持的消息角色：{role}")
        clean_content = content.strip()
        if not clean_content:
            raise ValueError("消息内容不能为空")
        message = self.conversations.append_message(
            conversation_id,
            user_id,
            role,
            clean_content,
            model_name=model_name,
            trace_id=trace_id,
            metadata=metadata,
        )
        if message is None:
            raise NotFoundError("会话不存在、已归档或不属于当前用户")
        return message

    def history(
        self,
        user_id: uuid.UUID,
        conversation_id: uuid.UUID,
        limit: int = 200,
    ) -> Sequence[Message]:
        messages = self.conversations.list_messages(
            conversation_id,
            user_id,
            max(1, min(limit, 500)),
        )
        if not messages and self.conversations.get_for_user(conversation_id, user_id) is None:
            raise NotFoundError("会话不存在或不属于当前用户")
        return messages

    def archive(self, user_id: uuid.UUID, conversation_id: uuid.UUID) -> None:
        if not self.conversations.archive(conversation_id, user_id):
            raise NotFoundError("会话不存在或不属于当前用户")

    def delete(self, user_id: uuid.UUID, conversation_id: uuid.UUID) -> None:
        """删除整个会话；Repository在同一事务内同时删除其短期记忆消息。"""

        if self.memory_cleanup is not None:
            self.memory_cleanup.delete_for_conversation(user_id, conversation_id)
        if not self.conversations.delete(conversation_id, user_id):
            raise NotFoundError("会话不存在或不属于当前用户")
