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
        if focused != query and focused:  #只有“确实改写过、且改写结果非空”，才拿新句子再抽一次实体；否则就沿用第一次的保底结果。
            focused_entities = self._extract_once(focused)
            if focused_entities:
                entities = focused_entities

        reverse_markers = ("可能是什么病", "可能得了什么病", "是什么病引起")  #特殊情况，比如：口渴多尿是什么症状
        if (
            "疾病症状" not in entities
            and "疾病" in entities
            and any(marker in query for marker in reverse_markers)
        ):
            entities["疾病症状"] = entities.pop("疾病") #从错误的 {"疾病": "口渴多尿"}，变成正确的 {"疾病症状": "口渴多尿"}
        if not entities and any(marker in query for marker in reverse_markers):
            # 只保留用户明确给出的短症状，不从模糊匹配生成疾病名。
            match = re.fullmatch(
                r"(?:我)?(?:最近|这几天|近来)?(?:经常|一直|总是)?(?:出现|有|感觉)?"
                r"([\u4e00-\u9fff]{2,10})[，,。 ]+(?:可能是什么病|可能得了什么病|是什么病引起的)[？?。]*",
                query.strip(),
            )
            if match and not re.search(r"没有|并非|不是|否认", match[1]):
                entities["疾病症状"] = match[1]
        return entities

    def resolve_pronoun(self, query: str, history) -> str:
        """只从上一条用户消息中找唯一的、明确提及的疾病。"""
        if not query.startswith(("它", "这种病", "这个病", "该病")):
            return query
        previous = next((m.content for m in reversed(history) if m.role == "user"), "")
        names = {word for _, _, kind, word in self.resources.rule.find(previous) if kind == "疾病"}
        if len(names) != 1 or re.search(r"不(?:是|考虑)|排除|否认|没有", previous):
            return query
        return re.sub(r"^(它|这种病|这个病|该病)", names.pop(), query, count=1)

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
