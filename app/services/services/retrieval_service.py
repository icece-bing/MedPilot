"""BM25、Milvus与Neo4j三路召回及RRF融合。"""

from __future__ import annotations

import hashlib
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Dict, Protocol, Tuple

from app.core.exceptions import ExternalServiceError
from app.repositories.knowledge_graph import KnowledgeGraphRepository
from app.schemas.chat import Evidence
from app.schemas.retrieval import RetrievalCandidate
from app.services.rrf import reciprocal_rank_fusion
from app.services.reranker import CandidateReranker
from intent_router import execute_intents

logger = logging.getLogger(__name__)

_QUERY_INTENT_HINTS = (
    (("症状", "表现", "征兆"), ("症状",)),
    (("病因", "原因", "为什么"), ("病因", "原因")),
    (("预防", "避免", "防止"), ("预防",)),
    (("治疗周期", "多久能好", "多久治好"), ("治疗周期",)),
    (("治愈", "治好概率"), ("治愈概率",)),
    (("易感", "哪些人容易"), ("易感人群",)),
    (("药", "药品", "用药"), ("药品",)),
    (("宜吃", "适合吃", "吃什么"), ("宜吃食物",)),
    (("忌口", "不能吃", "少吃"), ("忌吃食物",)),
    (("检查", "确诊"), ("检查项目",)),
    (("科室", "挂什么科", "所属科"), ("所属科目",)),
    (("治疗", "怎么办"), ("治疗方法",)),
    (("并发", "引发其他疾病"), ("并发疾病",)),
    (("生产商", "厂家", "谁生产"), ("生产商",)),
)


class DocumentRetriever(Protocol):
    def retrieve(self, query: str, user_id: str, top_k: int | None = None) -> list[RetrievalCandidate]: ...


@dataclass(frozen=True)
class RetrievalResult:
    prompt_fragment: str
    intents: Tuple[str, ...]
    entities: Dict[str, str]
    has_intent_evidence: bool
    evidence: Tuple[Evidence, ...] = ()
    channel_status: Dict[str, str] = field(default_factory=dict)
    rerank_seconds: float = 0.0
    symptom_candidates: tuple[str, ...] = ()


class RetrievalService:
    def __init__(
        self,
        repository: KnowledgeGraphRepository,
        bm25_retriever: DocumentRetriever | None = None,
        vector_retriever: DocumentRetriever | None = None,
        top_k: int = 8,
        rrf_k: int = 60,
        vector_required: bool = False,
        reranker: CandidateReranker | None = None,
        rerank_candidate_k: int = 20,
        rerank_top_k: int = 6,
        rerank_required: bool = False,
    ) -> None:
        self.repository = repository
        self.bm25_retriever = bm25_retriever
        self.vector_retriever = vector_retriever
        self.top_k = top_k
        self.rrf_k = rrf_k
        self.vector_required = vector_required
        self.reranker = reranker
        self.rerank_candidate_k = max(rerank_candidate_k, rerank_top_k)
        self.rerank_top_k = rerank_top_k
        self.rerank_required = rerank_required

    def retrieve(
        self,
        raw_intent: str,
        extracted_entities: Dict[str, str],
        *,
        query: str = "",
        user_id: str = "anonymous",
    ) -> RetrievalResult:
        entities = dict(extracted_entities)
        prompt_parts: list[str] = []
        channel_status: dict[str, str] = {}

        if entities.get("疾病症状") and not entities.get("疾病"):
            # 图谱关联仅供后续澄清，不能把候选写成患者的疾病或可引用的诊断。
            try:
                candidates = sorted(set(self.repository.get_diseases_by_symptom(entities["疾病症状"])))
                status = "ok" if candidates else "empty"
            except Exception as exc:
                logger.exception("symptom lookup unavailable")
                candidates, status = [], f"unavailable:{type(exc).__name__}"
            return RetrievalResult(
                "", (), entities, False, channel_status={"neo4j": status, "policy": "clarify_symptom"},
                symptom_candidates=tuple(candidates),
            )

        intent_prompt, intent_names = execute_intents(raw_intent, entities, self.repository)  # type: ignore[arg-type]
        if intent_prompt:
            prompt_parts.append(intent_prompt)
        graph_fragment = "".join(prompt_parts)
        graph_candidates = self._graph_candidates(graph_fragment, query)
        channel_status["neo4j"] = "ok" if graph_candidates else "empty"

        ranked_lists: list[list[RetrievalCandidate]] = []
        if graph_candidates:
            ranked_lists.append(graph_candidates)
        if query and self.bm25_retriever is not None:
            try:
                bm25 = self.bm25_retriever.retrieve(query, user_id)
                ranked_lists.append(bm25)
                channel_status["bm25"] = "ok" if bm25 else "empty"
            except Exception as exc:
                logger.exception("bm25.retrieve.failed")
                channel_status["bm25"] = f"unavailable:{type(exc).__name__}"
        if query and self.vector_retriever is not None:
            try:
                vector = self.vector_retriever.retrieve(query, user_id)
                ranked_lists.append(vector)
                channel_status["milvus"] = "ok" if vector else "empty"
            except Exception as exc:
                logger.exception("milvus.retrieve.failed")
                channel_status["milvus"] = f"unavailable:{type(exc).__name__}"
                if self.vector_required:
                    if isinstance(exc, ExternalServiceError):
                        raise
                    raise ExternalServiceError(f"Milvus检索失败：{exc}") from exc
        elif self.vector_retriever is None:
            channel_status["milvus"] = "disabled"

        fusion_limit = self.rerank_candidate_k if self.reranker is not None else self.top_k
        fused = reciprocal_rank_fusion(ranked_lists, top_k=fusion_limit, rrf_k=self.rrf_k)
        rerank_seconds = 0.0
        if self.reranker is not None and fused:
            rerank_start = time.perf_counter()
            try:
                fused = self.reranker.rerank(query, fused, self.rerank_top_k)
                channel_status["rerank"] = "ok"
            except Exception as exc:
                logger.exception("rerank.failed")
                channel_status["rerank"] = f"unavailable:{type(exc).__name__}"
                if self.rerank_required:
                    if isinstance(exc, ExternalServiceError):
                        raise
                    raise ExternalServiceError(f"Rerank失败：{exc}") from exc
                fused = fused[: self.top_k]
            rerank_seconds = time.perf_counter() - rerank_start
        elif self.reranker is not None:
            channel_status["rerank"] = "empty"
        else:
            channel_status["rerank"] = "disabled"
        evidence = tuple(
            Evidence(
                content=item.content,
                source_type=item.source_type,
                source_id=item.candidate_id,
                score=item.score,
                metadata=item.metadata,
            )
            for item in fused
        )
        return RetrievalResult(
            prompt_fragment=graph_fragment if graph_candidates else "",
            intents=tuple(intent_names),
            entities=entities,
            has_intent_evidence=bool(evidence),
            evidence=evidence,
            channel_status=channel_status,
            rerank_seconds=round(rerank_seconds, 4),
        )

    @staticmethod
    def _graph_candidates(fragment: str, query: str = "") -> list[RetrievalCandidate]:
        candidates: list[tuple[int, int, RetrievalCandidate]] = []
        for original_index, content in enumerate(
            re.findall(r"<提示>(.*?)</提示>", fragment, flags=re.DOTALL)
        ):
            cleaned = content.strip()
            if not cleaned or cleaned.endswith("图谱中无信息，查找失败。"):
                continue
            digest = hashlib.sha256(cleaned.encode("utf-8")).hexdigest()[:24]
            hint_score = RetrievalService._query_hint_score(query, cleaned)
            candidates.append(
                (
                    hint_score,
                    original_index,
                    RetrievalCandidate(
                        candidate_id=f"neo4j:{digest}",
                        content=cleaned,
                        source_type="neo4j",
                        score=1.0,
                        metadata={
                            "retrieval_channels": ["neo4j"],
                            "query_hint_score": hint_score,
                        },
                    ),
                )
            )
        # Neo4j多意图结果原本跟随LLM输出顺序，常把“疾病简介”放在具体问题之前。
        # 在Rerank关闭或不可用时，先用明确的医疗意图词做稳定排序，避免小模型只读取S1。
        return [
            candidate
            for _, _, candidate in sorted(candidates, key=lambda item: (-item[0], item[1]))
        ]

    @staticmethod
    def _query_hint_score(query: str, content: str) -> int:
        score = 0
        for query_terms, evidence_terms in _QUERY_INTENT_HINTS:
            if any(term in query for term in query_terms) and any(
                term in content for term in evidence_terms
            ):
                score += 1
        return score
