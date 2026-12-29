"""最终回答 Prompt 构建与证据结构化。"""

from __future__ import annotations

import html
import re
from typing import Tuple

from app.schemas.chat import Evidence
from app.services.citation_service import CitationService
from app.services.context_service import ConversationContext
from app.services.retrieval_service import RetrievalResult


SYSTEM_INSTRUCTION = (
    "<指令>你是一个医疗问答机器人，你需要根据给定的证据回答用户的问题。请注意，你的全部回答必须完全基于给定的证据，"
    "不可自由发挥。是否拒绝回答由本轮末尾的输出决策决定。</指令>"
    "<指令>请你仅针对医疗类问题提供简洁和专业的回答。如果问题不是医疗相关的，你一定要回答“我只能回答医疗相关的问题。”，"
    "以明确告知你的回答限制。</指令>"
)
NO_EVIDENCE_PROMPT = "<提示>提示：知识库异常，没有相关信息！请你直接回答“根据已知信息无法回答该问题”！</提示>"
ANSWER_RULES = (
    "<输出决策>本轮已经检索到候选证据。请先逐条检查证据；只要其中存在能够回答用户问题的内容，就直接整理答案并引用它，"
    "严禁输出拒答语或“请参考以下信息”等互相矛盾的前缀。</输出决策>"
    "<注意>你一定要再次检查你的回答是否完全基于证据内容，不可产生证据之外的答案！换而言之，你的任务是根据用户的问题，"
    "将证据整理成有条理、有逻辑的语句。你起到的作用仅仅是整合证据，你一定不可以利用自身已经存在的知识进行回答，"
    "你必须从证据中找到问题的答案！</注意>"
    "<注意>你必须充分利用证据中的知识。你回答的任何医学事实必须在证据中有所体现！</注意>"
)
NO_EVIDENCE_RULES = (
    "<输出决策>本轮没有检索到能够支持回答的证据。只输出“根据已知信息无法回答该问题”，"
    "不要解释原因，不要补充其他内容，也不要添加引用。</输出决策>"
)
HISTORY_RULES = (
    "<指令>对话历史只用于理解当前问题中的省略和指代，不属于医疗知识证据。"
    "不得把历史中的用户陈述或助手回答当作事实；医疗结论仍必须完全来自本轮检索证据。</指令>"
)
CITATION_RULES = (
    "<引用格式>每条证据都有唯一编号[S1]、[S2]等。回答中的医学事实必须在对应句末标注支持它的证据编号，"
    "格式只能是[S1]或[S1][S2]，例如：高血压可能伴有头痛。[S1]。"
    "只能使用本轮提供的证据编号，不得编造编号、来源、链接或页码。"
    "输出前必须逐句检查：只要回答使用了证据且不是拒答，正文中就必须至少出现一个有效证据编号；"
    "如果证据不足，按既定规则拒绝回答，不要添加引用。</引用格式>"
)


class PromptService:
    def build(
        self,
        query: str,
        retrieval: RetrievalResult,
        context: ConversationContext | None = None,
        resolved_query: str | None = None,
        agent_contexts: Tuple[str, ...] = (),
    ) -> tuple[str, Tuple[Evidence, ...]]:
        if retrieval.evidence:
            evidence = CitationService.assign(retrieval.evidence)
            fragment = "".join(self._evidence_prompt(item) for item in evidence)
        else:
            fragment = retrieval.prompt_fragment
            evidence = ()
        # 与原基座保持一致：没有由正式意图产生的查询证据时追加统一兜底提示。
        if not retrieval.has_intent_evidence:
            fragment += NO_EVIDENCE_PROMPT
        if retrieval.has_intent_evidence and not retrieval.evidence:
            legacy_evidence = tuple(
                Evidence(content=item.strip(), source_type="neo4j")
                for item in re.findall(r"<提示>(.*?)</提示>", fragment, flags=re.DOTALL)
                if item.strip()
            )
            evidence = CitationService.assign(legacy_evidence)
        history_text = context.prompt_text if context else ""
        agent_context_text = "".join(agent_contexts)
        resolved = (resolved_query or query).strip()
        resolved_text = (
            f"<独立问题>{resolved}</独立问题>"
            if resolved != query.strip()
            else ""
        )
        output_rules = ANSWER_RULES if retrieval.has_intent_evidence else NO_EVIDENCE_RULES
        prompt = (
            f"{SYSTEM_INSTRUCTION}{HISTORY_RULES}{history_text}{agent_context_text}{resolved_text}"
            f"{fragment}<用户问题>{query}</用户问题>{output_rules}{CITATION_RULES}"
        )
        return prompt, evidence

    @staticmethod
    def _evidence_prompt(item: Evidence) -> str:
        metadata = item.metadata or {}
        title = metadata.get("title") or item.source_type
        page = metadata.get("page")
        channels = metadata.get("retrieval_channels") or [item.source_type]
        location = f"，第{page}页" if page else ""
        source = f"来源：{title}{location}；检索通道：{'/'.join(channels)}"
        citation = f"[{item.citation_id}] " if item.citation_id else ""
        return (
            f'<证据 id="{html.escape(item.citation_id or "")}">'
            f"【{citation}{html.escape(source)}】{html.escape(item.content)}</证据>"
        )

    @staticmethod
    def display_text(evidence: Tuple[Evidence, ...]) -> str:
        lines = []
        for index, item in enumerate(evidence, 1):
            if len(item.content) < 3:
                continue
            metadata = item.metadata or {}
            title = metadata.get("title") or item.source_type
            page = f" 第{metadata['page']}页" if metadata.get("page") else ""
            channels = "/".join(metadata.get("retrieval_channels") or [item.source_type])
            citation = f"[{item.citation_id}]" if item.citation_id else f"证据{index}"
            rerank = metadata.get("rerank_score")
            score_text = f" · Rerank {rerank:.4f}" if isinstance(rerank, (int, float)) else ""
            lines.append(f"{citation} [{channels}] {title}{page}{score_text}\n{item.content}")
        return "\n\n".join(lines)
