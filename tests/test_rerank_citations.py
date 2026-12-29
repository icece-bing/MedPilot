from __future__ import annotations

from app.schemas.chat import Evidence
from app.schemas.retrieval import RetrievalCandidate
from app.services.citation_service import CitationService
from app.services.answer_policy_service import AnswerPolicyService
from app.services.prompt_service import PromptService
from app.services.retrieval_service import RetrievalResult, RetrievalService


class EmptyKnowledgeGraph:
    def get_diseases_by_symptom(self, symptom): return []
    def get_disease_attribute(self, disease, attribute): return None
    def get_related_entities(self, disease, relation, target): return []
    def get_drug_producers(self, drug): return []


class FixedRetriever:
    def retrieve(self, query, user_id, top_k=None):
        return [
            RetrievalCandidate("chunk:keyword", "高血压患者需要管理血压。", "bm25", 3.0),
            RetrievalCandidate("chunk:answer", "家庭血压应在早晚固定时间测量并记录。", "bm25", 2.0),
        ]


def test_retrieval_service_uses_reranker_output_and_records_status():
    class SemanticReranker:
        model_name = "fake-reranker"

        def rerank(self, query, candidates, top_k):
            assert query == "家庭血压应该什么时候测量"
            selected = candidates[1]
            return [
                RetrievalCandidate(
                    selected.candidate_id,
                    selected.content,
                    selected.source_type,
                    0.98,
                    {**selected.metadata, "rerank_score": 0.98, "pre_rerank_rank": 2},
                )
            ]

    result = RetrievalService(
        EmptyKnowledgeGraph(),
        bm25_retriever=FixedRetriever(),
        reranker=SemanticReranker(),
        rerank_candidate_k=10,
        rerank_top_k=1,
    ).retrieve("[]", {}, query="家庭血压应该什么时候测量", user_id="u-1")

    assert [item.source_id for item in result.evidence] == ["chunk:answer"]
    assert result.evidence[0].metadata["rerank_score"] == 0.98
    assert result.channel_status["rerank"] == "ok"
    assert result.rerank_seconds >= 0


def test_reranker_failure_degrades_to_rrf_when_not_required():
    class BrokenReranker:
        model_name = "broken"

        def rerank(self, query, candidates, top_k):
            raise RuntimeError("model offline")

    result = RetrievalService(
        EmptyKnowledgeGraph(),
        bm25_retriever=FixedRetriever(),
        reranker=BrokenReranker(),
        rerank_required=False,
        top_k=1,
    ).retrieve("[]", {}, query="高血压", user_id="u-1")

    assert len(result.evidence) == 1
    assert result.channel_status["rerank"] == "unavailable:RuntimeError"


def test_prompt_assigns_traceable_ids_and_requires_inline_citations():
    retrieval = RetrievalResult(
        prompt_fragment="",
        intents=(),
        entities={},
        has_intent_evidence=True,
        evidence=(
            Evidence(
                content="高血压患者应定期监测血压。",
                source_type="hybrid",
                source_id="chunk:1",
                metadata={"title": "高血压指南", "page": 8, "source_url": "https://example.test"},
            ),
        ),
    )

    prompt, evidence = PromptService().build("高血压如何管理？", retrieval)

    assert evidence[0].citation_id == "S1"
    assert '<证据 id="S1">' in prompt
    assert "[S1] 来源：高血压指南，第8页" in prompt
    assert "医学事实必须在对应句末标注" in prompt
    assert "根据已知信息无法回答该问题" not in prompt


def test_citation_audit_detects_valid_missing_and_invented_ids():
    evidence = CitationService.assign((Evidence("医学证据", source_id="chunk:1"),))

    valid = CitationService.audit("应定期监测血压。[S1]", evidence)
    missing = CitationService.audit("应定期监测血压。", evidence)
    invented = CitationService.audit("应定期监测血压。[S9]", evidence)

    assert valid.valid is True
    assert valid.cited_ids == ("S1",)
    assert missing.missing_required_citation is True
    assert missing.valid is False
    assert invented.invalid_ids == ("S9",)
    assert invented.valid is False


def test_answer_policy_removes_only_a_contradictory_fallback_prefix():
    evidence = CitationService.assign((Evidence("高血压可能出现头晕。", source_id="chunk:1"),))
    contradictory = (
        "根据已知信息无法回答该问题。请参考以下信息：\n\n"
        "[S1] 高血压可能出现头晕、头痛。"
    )

    normalized = AnswerPolicyService.normalize(contradictory, evidence)
    genuine_fallback = AnswerPolicyService.normalize("根据已知信息无法回答该问题。", evidence)
    invalid_citation = AnswerPolicyService.normalize(
        "根据已知信息无法回答该问题。\n[S9] 其他内容。",
        evidence,
    )

    assert normalized == "[S1] 高血压可能出现头晕、头痛。"
    assert genuine_fallback == "根据已知信息无法回答该问题。"
    assert invalid_citation.startswith("根据已知信息无法回答该问题")


def test_answer_policy_never_invents_citation_and_adds_emergency_prefix():
    evidence = CitationService.assign((Evidence("高血压定义。", source_id="chunk:1"),))

    cited = AnswerPolicyService.normalize("高血压是一种慢性病。", evidence)
    emergency = AnswerPolicyService.normalize(
        "根据已知信息无法回答该问题。",
        (),
        emergency=True,
    )

    assert cited == "高血压是一种慢性病。"
    assert not CitationService.audit(cited, evidence).valid
    assert "立即联系当地急救服务" in emergency
