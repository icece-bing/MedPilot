"""为证据分配稳定编号并校验大模型回答中的引用。"""

from __future__ import annotations

import re
from typing import Sequence

from app.schemas.chat import CitationAudit, Evidence


_CITATION_PATTERN = re.compile(r"\[(S\d+)\]")
_NO_ANSWER_PHRASES = (
    "根据已知信息无法回答该问题",
    "我只能回答医疗相关的问题",
)


class CitationService:
    @staticmethod
    def assign(evidence: Sequence[Evidence]) -> tuple[Evidence, ...]:
        result = []
        for index, item in enumerate(evidence, start=1):
            citation_id = item.citation_id or f"S{index}"
            result.append(
                Evidence(
                    content=item.content,
                    source_type=item.source_type,
                    source_id=item.source_id,
                    score=item.score,
                    metadata=item.metadata,
                    citation_id=citation_id,
                )
            )
        return tuple(result)

    @staticmethod
    def audit(answer: str, evidence: Sequence[Evidence]) -> CitationAudit:
        available = tuple(item.citation_id for item in evidence if item.citation_id)
        cited = tuple(dict.fromkeys(_CITATION_PATTERN.findall(answer)))
        invalid = tuple(item for item in cited if item not in available)
        answer_is_fallback = any(phrase in answer for phrase in _NO_ANSWER_PHRASES)
        missing = bool(available) and not any(item in available for item in cited) and not answer_is_fallback
        return CitationAudit(
            available_ids=available,
            cited_ids=cited,
            invalid_ids=invalid,
            missing_required_citation=missing,
            valid=not invalid and not missing,
        )
