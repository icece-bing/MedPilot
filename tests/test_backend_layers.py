from __future__ import annotations

from fastapi.testclient import TestClient

import app.api.main as api_main
from app.schemas.chat import ChatRequest, HistoryMessage
from app.services.chat_service import ChatService
from app.services.context_service import ContextService
from app.services.intent_service import IntentResult
from app.services.prompt_service import NO_EVIDENCE_PROMPT, PromptService
from app.services.retrieval_service import RetrievalResult, RetrievalService


class FakeIntentService:
    def recognize(self, query: str, model: str) -> IntentResult:
        assert query == "高血压有哪些症状？"
        assert model == "fake-model"
        return IntentResult('["查询疾病简介","查询疾病的症状"]', ("查询疾病简介", "查询疾病的症状"))


class FakeEntityService:
    def extract(self, query: str) -> dict[str, str]:
        return {"疾病": "高血压"}


class FakeRetrievalService:
    def retrieve(self, raw_intent: str, entities: dict[str, str], **kwargs) -> RetrievalResult:
        return RetrievalResult(
            prompt_fragment="<提示>高血压常见症状包括头痛。</提示>",
            intents=("查询疾病简介", "查询疾病的症状"),
            entities=entities,
            has_intent_evidence=True,
        )


class FakeLLMService:
    def list_models(self) -> list[str]:
        return ["fake-model"]

    def generate(self, model: str, prompt: str) -> str:
        assert "高血压常见症状包括头痛" in prompt
        return "高血压可能出现头痛。[S1]"

    def stream(self, model: str, prompt: str):
        yield "高血压"
        yield "可能出现头痛。"


class FakeQueryRewriteService:
    def rewrite(self, query, context, model):
        return query


class FakeRepository:
    def get_disease_attribute(self, disease: str, attribute: str):
        return "高血压简介"

    def get_related_entities(self, disease: str, relation: str, target_label: str):
        return ["头痛", "头晕"]

    def get_diseases_by_symptom(self, symptom: str):
        return ["高血压", "偏头痛"]

    def get_drug_producers(self, drug: str):
        return []


def build_fake_chat_service() -> ChatService:
    return ChatService(
        intent_service=FakeIntentService(),
        entity_service=FakeEntityService(),
        retrieval_service=FakeRetrievalService(),
        prompt_service=PromptService(),
        llm_service=FakeLLMService(),
        context_service=ContextService(),
        query_rewrite_service=FakeQueryRewriteService(),
    )


def test_chat_service_returns_one_stable_response_contract():
    service = build_fake_chat_service()
    request = ChatRequest(
        query="高血压有哪些症状？",
        model="fake-model",
        user_id="u-1",
        session_id="s-1",
        history=(HistoryMessage(role="user", content="介绍一下高血压"),),
    )

    response = service.chat(request)

    assert response.answer == "高血压可能出现头痛。[S1]"
    assert response.answer_mode == "model"
    assert response.entities == {"疾病": "高血压"}
    assert response.intents == ("查询疾病简介", "查询疾病的症状")
    assert response.evidence[0].source_type == "neo4j"
    assert response.trace_id
    assert response.resolved_query == "高血压有哪些症状？"
    assert response.history_message_count == 1
    assert response.timings.total_seconds >= response.timings.answer_seconds


def test_context_service_keeps_recent_messages_within_budget_and_escapes_markup():
    history = tuple(
        HistoryMessage(role="user" if index % 2 == 0 else "assistant", content=f"消息<{index}>")
        for index in range(6)
    )

    context = ContextService(max_messages=4, max_chars=100).build(history)

    assert [item.content for item in context.messages] == ["消息<2>", "消息<3>", "消息<4>", "消息<5>"]
    assert "消息&lt;2&gt;" in context.prompt_text
    assert "消息<2>" not in context.prompt_text


def test_follow_up_without_entity_is_rewritten_before_intent_and_retrieval():
    class FollowUpEntityService:
        def extract(self, query: str):
            return {"疾病": "高血压"} if "高血压" in query else {}

    class FollowUpIntentService:
        def recognize(self, query: str, model: str):
            assert query == "高血压应该怎么治疗？"
            return IntentResult('["查询疾病的治疗方法"]', ("查询疾病的治疗方法",))

    class FollowUpRetrievalService:
        def retrieve(self, raw_intent, entities, **kwargs):
            assert entities == {"疾病": "高血压"}
            return RetrievalResult(
                prompt_fragment="<提示>高血压治疗应遵医嘱。</提示>",
                intents=("查询疾病的治疗方法",),
                entities=entities,
                has_intent_evidence=True,
            )

    class FollowUpRewriteService:
        def __init__(self):
            self.calls = 0

        def rewrite(self, query, context, model):
            self.calls += 1
            assert query == "那应该怎么治疗？"
            assert "高血压有哪些症状" in context.prompt_text
            return "高血压应该怎么治疗？"

    rewrite = FollowUpRewriteService()
    service = ChatService(
        intent_service=FollowUpIntentService(),
        entity_service=FollowUpEntityService(),
        retrieval_service=FollowUpRetrievalService(),
        prompt_service=PromptService(),
        llm_service=FakeLLMService(),
        context_service=ContextService(),
        query_rewrite_service=rewrite,
    )

    prepared = service.prepare(
        ChatRequest(
            query="那应该怎么治疗？",
            model="fake-model",
            history=(
                HistoryMessage(role="user", content="高血压有哪些症状？"),
                HistoryMessage(role="assistant", content="可能出现头晕。"),
            ),
        )
    )

    assert rewrite.calls == 1
    assert prepared.resolved_query == "高血压应该怎么治疗？"
    assert prepared.entities == {"疾病": "高血压"}
    assert "<独立问题>高血压应该怎么治疗？</独立问题>" in prepared.prompt
    assert "对话历史只用于理解当前问题" in prepared.prompt


def test_prompt_service_adds_fallback_and_exposes_structured_evidence():
    retrieval = RetrievalResult("", (), {}, False)

    prompt, evidence = PromptService().build("未知疾病是什么？", retrieval)

    assert NO_EVIDENCE_PROMPT in prompt
    assert evidence == ()


def test_retrieval_service_can_reverse_lookup_a_symptom():
    service = RetrievalService(FakeRepository())

    result = service.retrieve('["查询疾病简介"]', {"疾病症状": "头痛"})

    assert result.entities == {"疾病症状": "头痛"}
    assert set(result.symptom_candidates) == {"高血压", "偏头痛"}
    assert not result.evidence and not result.prompt_fragment
    assert result.channel_status["policy"] == "clarify_symptom"


def test_graph_evidence_prioritizes_the_users_specific_intent_without_rerank():
    service = RetrievalService(FakeRepository())

    result = service.retrieve(
        '["查询疾病简介","查询疾病的症状"]',
        {"疾病": "高血压"},
        query="高血压有哪些症状？",
    )

    assert len(result.evidence) == 2
    assert "头痛、头晕" in result.evidence[0].content
    assert result.evidence[0].metadata["query_hint_score"] == 1
    assert "高血压简介" in result.evidence[1].content


def test_http_chat_endpoint_uses_the_same_chat_service(monkeypatch):
    service = build_fake_chat_service()

    class FakeContainer:
        chat_service = service

    monkeypatch.setattr(api_main, "get_container", lambda: FakeContainer())
    client = TestClient(api_main.app)

    response = client.post(
        "/api/v1/chat",
        json={
            "query": "高血压有哪些症状？",
            "model": "fake-model",
            "user_id": "u-1",
            "session_id": "s-1",
            "history": [],
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["answer"] == "高血压可能出现头痛。[S1]"
    assert body["entities"] == {"疾病": "高血压"}
    assert body["intents"] == ["查询疾病简介", "查询疾病的症状"]
    assert "prompt" not in body
    assert "raw_intent" not in body


def test_http_stream_endpoint_emits_metadata_delta_and_done(monkeypatch):
    service = build_fake_chat_service()

    class FakeContainer:
        chat_service = service

    monkeypatch.setattr(api_main, "get_container", lambda: FakeContainer())
    client = TestClient(api_main.app)

    response = client.post(
        "/api/v1/chat/stream",
        json={"query": "高血压有哪些症状？", "model": "fake-model"},
    )

    assert response.status_code == 200
    assert '"event": "metadata"' in response.text
    assert '"event": "delta"' in response.text
    assert '"event": "done"' in response.text
    assert "高血压可能出现头痛" in response.text
