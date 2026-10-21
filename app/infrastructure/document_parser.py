"""受控医学资料解析器：支持PDF、TXT和Markdown。"""

from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
import re

from pypdf import PdfReader


ALLOWED_EXTENSIONS = {".pdf", ".txt", ".md"}
MEDIA_TYPES = {
    ".pdf": "application/pdf",
    ".txt": "text/plain",
    ".md": "text/markdown",
}


@dataclass(frozen=True)
class ParsedSection:
    text: str
    page_number: int | None = None
    section_title: str | None = None


@dataclass(frozen=True)
class ParsedDocument:
    parser_name: str
    sections: tuple[ParsedSection, ...]
    page_count: int
    character_count: int


def safe_original_filename(filename: str) -> str:
    """删除调用方传入的目录部分，阻止路径穿越。"""

    name = Path(filename.replace("\\", "/")).name.strip()
    if not name or name in {".", ".."}:
        raise ValueError("文件名无效")
    return name[:255]


def media_type_for(filename: str) -> str:
    suffix = Path(filename).suffix.lower()
    if suffix not in ALLOWED_EXTENSIONS:
        raise ValueError("仅支持 PDF、TXT 和 Markdown 文件")
    return MEDIA_TYPES[suffix]


def _normalize_text(value: str) -> str:
    value = value.replace("\r\n", "\n").replace("\r", "\n")
    paragraphs = []
    for paragraph in re.split(r"\n\s*\n", value):
        normalized = re.sub(r"[ \t]+", " ", paragraph).strip()
        normalized = re.sub(r"\n{2,}", "\n", normalized)
        if normalized:
            paragraphs.append(normalized)
    return "\n\n".join(paragraphs)


def _decode_text(content: bytes) -> str:
    if b"\x00" in content:
        raise ValueError("文本文件包含二进制内容")
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("文本文件必须使用UTF-8编码") from exc


def _parse_markdown(text: str) -> tuple[ParsedSection, ...]:
    sections: list[ParsedSection] = []
    current_title: str | None = None
    current_lines: list[str] = []

    def finish() -> None:
        body = _normalize_text("\n".join(current_lines))
        if body:
            sections.append(ParsedSection(text=body, section_title=current_title))

    for line in text.splitlines():
        match = re.match(r"^#{1,6}\s+(.+?)\s*$", line)
        if match:
            finish()
            current_lines = []
            current_title = match.group(1).strip()[:255]
        else:
            current_lines.append(line)
    finish()
    return tuple(sections)


def parse_document(filename: str, content: bytes) -> ParsedDocument:
    name = safe_original_filename(filename)
    suffix = Path(name).suffix.lower()
    media_type_for(name)
    if not content:
        raise ValueError("文件内容为空")

    if suffix == ".pdf":
        if not content.startswith(b"%PDF-"):
            raise ValueError("文件扩展名是PDF，但内容不是有效PDF")
        try:
            reader = PdfReader(BytesIO(content))
            sections = tuple(
                ParsedSection(text=text, page_number=index)
                for index, page in enumerate(reader.pages, start=1)
                if (text := _normalize_text(page.extract_text() or ""))
            )
        except Exception as exc:
            raise ValueError("PDF解析失败，请确认文件未损坏或加密") from exc
        if not sections:
            raise ValueError("PDF未提取到文本；扫描件暂不支持OCR")
        page_count = len(reader.pages)
        parser_name = "pypdf"
    else:
        text = _decode_text(content)
        if suffix == ".md":
            sections = _parse_markdown(text)
            parser_name = "markdown-heading"
        else:
            normalized = _normalize_text(text)
            sections = (ParsedSection(text=normalized),) if normalized else ()
            parser_name = "utf8-text"
        if not sections:
            raise ValueError("文件没有可入库的文本内容")
        page_count = 1

    return ParsedDocument(
        parser_name=parser_name,
        sections=sections,
        page_count=page_count,
        character_count=sum(len(item.text) for item in sections),
    )
