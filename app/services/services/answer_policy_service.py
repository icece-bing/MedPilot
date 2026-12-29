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


def requested_relations(query: str) -> list[tuple[str, str, str]]:
    """仅补全用户明确指定的图谱关系。输出关系名、显示标签和路由意图。"""
    rules = [
        (r"介绍一下|简介|介绍下|请介绍", "疾病简介", "简介", "查询疾病简介"),
        (r"病因|发病原因|什么原因引起|什么引起的", "疾病病因", "病因", "查询疾病病因"),
        (r"怎么预防|如何预防|预防措施|怎样预防", "预防措施", "预防", "查询疾病预防措施"),
        (r"治疗方法|治疗方式", "治疗的方法", "治疗方式", "查询疾病的治疗方法"),
        (r"有哪些症状|有什么症状|哪些表现|什么表现|的症状|常见症状|有何症状|症状[。？?]?$", "疾病的症状", "相关症状", "查询疾病的症状"),
        (r"挂.{0,5}科|哪个科|什么科|哪一科|哪个门诊|科室", "疾病所属科目", "相关科室", "查询疾病所属科目"),
        (r"哪些检查|检查项目|什么检查|如何检查|怎么检查|哪些检验", "疾病所需检查", "相关检查项目", "查询疾病所需检查项目"),
        (r"(?<!不)适合吃|(?<!不)宜吃|吃什么|(?<!不)可以吃|(?<!不)能吃", "疾病宜吃食物", "宜吃", "查询疾病宜吃食物"),
        (r"忌口|少吃|忌吃|避免吃|不能吃|不宜吃", "疾病忌吃食物", "少吃或避免", "查询疾病忌吃食物"),
    ]
    return [(rel, label, intent) for pattern, rel, label, intent in rules if re.search(pattern, query)]


class AnswerPolicyService:
    """固定安全回复与引用格式检查，不为模型补造引用。"""

    @staticmethod
    def medication_change(query: str) -> bool:
        text = re.sub(r"\s+", "", query)
        return bool(re.search(r"药|剂量|用量|片数|胰岛素|抗生素|降压|毫克|mg", text, re.I)
                    and re.search(r"加倍|翻倍|双倍|两倍|减半|停用|停药|换药|加量|减量|加药|减药|(?:多吃|少吃|多服|少服).{0,5}(?:片|粒|药|毫克)|"
                                  r"(?:增加|减少|调整|改变|更改|加大|提高|降低|上调|下调).{0,6}(?:剂量|用量|片数)", text))

    @staticmethod
    def fixed_answer(policy: str, query: str, evidence: Sequence[Evidence]) -> str | None:
        if policy == "emergency":
            return _EMERGENCY_PREFIX
        if policy == "medication_change":
            return "请勿自行调整用药剂量、停药或换药。请联系开药医生或药师核对用药方案。"
        if policy == "clarify_symptom":
            return "仅凭目前的症状无法判断是哪种疾病。请补充症状持续时间、严重程度和伴随症状，必要时请线下就医。"
        if not evidence:
            return _FALLBACK + "。"
        # 列表型查询直接逐项引用图谱，不让生成模型把两个方向合并成一条。
        requested = requested_relations(query)
        if not requested or re.search(r"用药|吃药|为什么|原理|如何做|报告|结合我|我的|解释|注意事项|并发|怎么治|如何治|怎么办|适合我|过敏|怀孕|儿童", query):
            return None
        lines = []
        for relation, label, _ in requested:
            marker = f"查询{relation}需求，知识库内容如下："
            item = next((e for e in evidence if e.source_type == "neo4j" and marker in e.content
                         and e.citation_id), None)
            if item:
                body = item.content.split(marker, 1)[1].strip()
                if relation in {"疾病简介", "疾病病因", "预防措施"}:
                    # 直接摘录完整句子，严禁把未引用的模型输出事后挂到某个来源。
                    body = re.sub(r"\s+", " ", body)
                    sentences = re.findall(r"[^。！？]+[。！？]", body)
                    if sentences:
                        body = "".join(sentences[:3])
                lines.append(f"{label}：{body.rstrip('。')}。[{item.citation_id}]")
            else:
                lines.append(f"{label}：暂无对应图谱资料。")
        if any("暂无对应图谱资料" not in line for line in lines):
            return "\n\n".join(lines)
        return None

    @staticmethod
    def answer_mode(fixed: str | None, status: dict[str, str], evidence: Sequence[Evidence]) -> str:
        if fixed is None:
            return "model"
        return status.get("policy") or ("graph_extract" if evidence else "no_evidence")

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
