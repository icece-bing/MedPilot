"""短期会话历史选择、限长和安全格式化。"""

from __future__ import annotations

from dataclasses import dataclass
from html import escape
from typing import Sequence, Tuple

from app.schemas.chat import HistoryMessage


@dataclass(frozen=True)
class ConversationContext:
    messages: Tuple[HistoryMessage, ...]
    prompt_text: str
    character_count: int


class ContextService:
    def __init__(self, max_messages: int = 8, max_chars: int = 4000) -> None:
        if max_messages < 1 or max_chars < 100:
            raise ValueError("历史窗口配置不合法")
        self.max_messages = max_messages
        self.max_chars = max_chars

    def build(self, history: Sequence[HistoryMessage]) -> ConversationContext:
        """优先保留最近消息，并按字符预算从后向前截取。"""

        selected_reversed: list[HistoryMessage] = []
        used_chars = 0
        for message in reversed(tuple(history)[-self.max_messages :]):
            content = message.content.strip()
            if not content:
                continue
            remaining = self.max_chars - used_chars
            if remaining <= 0:
                break
            if len(content) > remaining:
                content = content[-remaining:]
            selected_reversed.append(HistoryMessage(role=message.role, content=content))
            used_chars += len(content)

        messages = tuple(reversed(selected_reversed))
        if not messages:
            return ConversationContext((), "", 0)

        lines = ["<对话历史>"]
        for message in messages:
            role = "用户" if message.role == "user" else "助手"
            lines.append(f'<历史消息 role="{role}">{escape(message.content)}</历史消息>')
        lines.append("</对话历史>")
        return ConversationContext(messages, "".join(lines), used_chars)
