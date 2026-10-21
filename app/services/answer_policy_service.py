"""修正小模型偶发的“先拒答、后引用证据回答”矛盾输出。"""

from __future__ import annotations

import logging
import re
from typing import Sequence

from app.schemas.chat import Evidence

logger = logging.getLogger(__name__)

_FALLBACK = "根据已知信息无法回答该问题"
_CONFLICTING_PREFIX = re.compile(
    rf"^\s*{re.escape(_FALLBACK)}[。！!，,：:；;\s]*"
    r"(?:请参考以下信息[：:]?[\s]*)?"
)
_CITATION_PATTERN = re.compile(r"\[(S\d+)\]")
_EMERGENCY_PREFIX = "检测到可能的急症风险，请立即联系当地急救服务或尽快前往急诊，不要等待在线问答。"


class AnswerPolicyService:
    """只做保守的格式修复，不添加或改写任何医学事实。"""

    @staticmethod
    def normalize(
        answer: str,
        evidence: Sequence[Evidence],
        *,
        emergency: bool = False,
    ) -> str:
        cleaned = answer.strip()
        if emergency and not any(term in cleaned for term in ("急救", "急诊", "立即")):
            cleaned = f"{_EMERGENCY_PREFIX}{cleaned}"

        available = {item.citation_id for item in evidence if item.citation_id}
        cited = set(_CITATION_PATTERN.findall(cleaned))
        if available and not cited and len(available) == 1 and not cleaned.startswith(_FALLBACK):
            cleaned = f"{cleaned}[{next(iter(available))}]"
            cited = set(_CITATION_PATTERN.findall(cleaned))

        if not cleaned.startswith(_FALLBACK):
            return cleaned
        if not available.intersection(cited):
            return cleaned

        remainder = _CONFLICTING_PREFIX.sub("", cleaned, count=1).strip()
        substantive = _CITATION_PATTERN.sub("", remainder).strip()
        if len(substantive) < 8:
            return cleaned

        logger.warning(
            "answer_policy.removed_conflicting_fallback cited=%s",
            sorted(available.intersection(cited)),
        )
        return remainder
