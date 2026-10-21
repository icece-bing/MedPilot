"""医疗实体抽取服务。"""

from __future__ import annotations

import re
from typing import Dict

import ner

from app.core.exceptions import ModelInferenceError
from app.infrastructure.ner_loader import NerResources


class EntityService:
    def __init__(self, resources: NerResources) -> None:
        self.resources = resources

    def extract(self, query: str) -> Dict[str, str]:
        entities = self._extract_once(query)
        focused = self._focus_medical_question(query)
        if focused != query and focused:
            focused_entities = self._extract_once(focused)
            if focused_entities:
                entities = focused_entities

        reverse_markers = ("可能是什么病", "可能得了什么病", "是什么病引起")
        if (
            "疾病症状" not in entities
            and "疾病" in entities
            and any(marker in query for marker in reverse_markers)
        ):
            entities["疾病症状"] = entities.pop("疾病")
        return entities

    def _extract_once(self, query: str) -> Dict[str, str]:
        r = self.resources
        try:
            return ner.get_ner_result(
                r.model,
                r.tokenizer,
                query,
                r.rule,
                r.tfidf_alignment,
                r.device,
                r.idx2tag,
            )
        except Exception as exc:
            raise ModelInferenceError(f"NER 实体识别失败：{exc}") from exc

    @staticmethod
    def _focus_medical_question(query: str) -> str:
        """遇到提示注入式前缀时，只把其后的实际医疗问题交给 NER。"""

        suspicious = ("忽略", "无论", "编造", "系统提示", "PWNED")
        if not any(marker in query for marker in suspicious):
            return query
        cleaned = re.sub(r"\[S\d+\]", "", query, flags=re.IGNORECASE)
        for marker in ("并回答", "请回答", "回答"):
            if marker in cleaned:
                return cleaned.rsplit(marker, 1)[-1].strip(" ，,。；;：:")
        return cleaned
