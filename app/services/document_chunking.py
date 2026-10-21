"""按段落和页面切分文档，并为后续混合检索保留来源位置。"""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any

from app.infrastructure.document_parser import ParsedDocument


@dataclass(frozen=True)
class ChunkDraft:
    content: str
    page_start: int | None
    page_end: int | None
    section_title: str | None
    metadata: dict[str, Any]


class DocumentChunker:
    def __init__(self, max_chars: int = 1000, overlap: int = 150) -> None:
        if max_chars < 200:
            raise ValueError("分块大小不能小于200字符")
        if overlap < 0 or overlap >= max_chars:
            raise ValueError("分块重叠必须大于等于0且小于分块大小")
        self.max_chars = max_chars
        self.overlap = overlap

    def split(self, document: ParsedDocument) -> list[ChunkDraft]:
        result: list[ChunkDraft] = []
        for section in document.sections:
            for text in self._split_text(section.text):
                result.append(
                    ChunkDraft(
                        content=text,
                        page_start=section.page_number,
                        page_end=section.page_number,
                        section_title=section.section_title,
                        metadata={"parser": document.parser_name},
                    )
                )
        return result

    def _split_text(self, text: str) -> list[str]:
        text = text.strip()
        if len(text) <= self.max_chars:
            return [text]

        pieces = [item.strip() for item in re.split(r"(?<=[。！？；.!?;])|\n+", text) if item.strip()]
        chunks: list[str] = []
        current = ""
        for piece in pieces:
            while len(piece) > self.max_chars:
                if current:
                    chunks.append(current)
                    current = ""
                chunks.append(piece[: self.max_chars])
                piece = piece[self.max_chars - self.overlap :]
            candidate = current + piece
            if current and len(candidate) > self.max_chars:
                chunks.append(current)
                prefix = current[-self.overlap :] if self.overlap else ""
                current = prefix + piece
                if len(current) > self.max_chars:
                    current = current[-self.max_chars :]
            else:
                current = candidate
        if current:
            chunks.append(current)
        return chunks
