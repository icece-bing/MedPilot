from __future__ import annotations

from app.schemas.chat import ChatRequest, Evidence, ToolCallTrace
from app.services.agent_tools import (
    EMERGENCY_SCREEN_TOOL,
    HEALTH_PROFILE_TOOL,
    KNOWLEDGE_SEARCH_TOOL,
    MEMORY_RECALL_TOOL,
    AgentToolRouter,
    ToolOutput,
)
from app.services.chat_service import ChatService
from app.services.context_service import ContextService
from app.services.intent_service import IntentResult
from app.services.prompt_service import PromptService
from app.services.retrieval_service import RetrievalResult


class FakeIntentService:
    def recognize(self, query, model):
        return IntentResult('["查询疾病所需药品"]', ("查询疾病所需药品",))


class FakeEntityService:
    def extract(self, query):
        return {"疾病": "高血压"}


class FakeRetrievalService:
    def retrieve(self, raw_intent, entities, **kwargs):
        return RetrievalResult(
            prompt_fragment="",
            intents=("查询疾病所需药品",),
            entities=entities,
            has_intent_evidence=True,
            evidence=(
                Evidence(
                    content="高血压用药需要由医生结合具体情况选择。",
                    source_type="hybrid",
                    source_id="chunk:1",
                    metadata={"title": "高血压指南"},
                ),
            ),
            channel_status={"bm25": "ok", "milvus": "ok"},
        )


class FakeLLMService:
    def list_models(self):
        return ["fake-model"]

    def generate(self, model, prompt):
        assert "<个性化健康背景>" in prompt
        assert "青霉素" in prompt
        return "用药需要由医生结合具体情况选择。[S1]"

    def stream(self, model, prompt):
        yield self.generate(model, prompt)


class FakeRewriteService:
    def rewrite(self, query, context, model):
        return query


class FakeProfileReader:
    def __init__(self):
        self.calls = 0

    def read(self, user_id):
        self.calls += 1
        return ToolOutput(
            trace=ToolCallTrace(
                tool_name=HEALTH_PROFILE_TOOL,
                status="ok",
                reason="用户已授权",
                output_summary="加载1个档案字段",
            ),
            prompt_context=(
                "<个性化健康背景>过敏史：青霉素。该信息只用于个性化，不能作为诊断结论。</个性化健康背景>"
            ),
        )


class FakeMemoryReader:
    def __init__(self):
        self.calls = 0

    def read(self, user_id, query):
        self.calls += 1
        return ToolOutput(
            trace=ToolCallTrace(
                tool_name=MEMORY_RECALL_TOOL,
                status="ok",
                reason="召回已确认记忆",
                output_summary="召回1条长期记忆",
            ),
            prompt_context="<用户长期记忆>用户偏好简洁回答。</用户长期记忆>",
        )


def test_controlled_router_selects_only_allowlisted_tools():
    router = AgentToolRouter()
    anonymous = router.route(
        "结合我的健康档案推荐高血压药物",
        user_id="anonymous",
        intents=("查询疾病所需药品",),
        entities={"疾病": "高血压"},
    )
    authenticated = router.route(
        "结合我的健康档案，突发胸痛时怎么处理",
        user_id="12345678-1234-5678-1234-567812345678",
        intents=("查询疾病的治疗方法",),
        entities={"疾病症状": "胸痛"},
    )

    assert [item.tool_name for item in anonymous] == [KNOWLEDGE_SEARCH_TOOL]
    assert [item.tool_name for item in authenticated] == [
        KNOWLEDGE_SEARCH_TOOL,
        HEALTH_PROFILE_TOOL,
        EMERGENCY_SCREEN_TOOL,
    ]


def test_langgraph_executes_profile_tool_generation_and_citation_audit():
    reader = FakeProfileReader()
    service = ChatService(
        intent_service=FakeIntentService(),
        entity_service=FakeEntityService(),
        retrieval_service=FakeRetrievalService(),
        prompt_service=PromptService(),
        llm_service=FakeLLMService(),
        context_service=ContextService(),
        query_rewrite_service=FakeRewriteService(),
        tool_router=AgentToolRouter(emergency_enabled=False),
        health_profile_reader=reader,
    )

    response = service.chat(
        ChatRequest(
            query="结合我的健康档案，高血压药物应该怎么选？",
            model="fake-model",
            user_id="12345678-1234-5678-1234-567812345678",
        )
    )

    assert reader.calls == 1
    assert response.selected_tools == (KNOWLEDGE_SEARCH_TOOL, HEALTH_PROFILE_TOOL)
    assert [item.status for item in response.tool_calls] == ["ok", "ok"]
    assert response.workflow_path == (
        "understand_query",
        "recognize_intent",
        "route_tools",
        "search_medical_knowledge",
        "read_health_profile",
        "build_prompt",
        "generate_answer",
        "audit_citations",
    )
    assert response.citation_audit.valid is True
    assert response.citation_audit.cited_ids == ("S1",)
    assert response.timings.routing_seconds >= 0


def test_langgraph_conditionally_enters_emergency_screen_node():
    service = ChatService(
        intent_service=FakeIntentService(),
        entity_service=FakeEntityService(),
        retrieval_service=FakeRetrievalService(),
        prompt_service=PromptService(),
        llm_service=FakeLLMService(),
        context_service=ContextService(),
        query_rewrite_service=FakeRewriteService(),
        tool_router=AgentToolRouter(profile_enabled=False),
        health_profile_reader=FakeProfileReader(),
    )

    prepared = service.prepare(
        ChatRequest(query="我突然剧烈胸痛并且呼吸困难", model="fake-model")
    )

    assert prepared.selected_tools == (EMERGENCY_SCREEN_TOOL,)
    assert prepared.workflow_path == (
        "understand_query",
        "route_tools",
        "screen_emergency_risk",
        "build_prompt",
    )
    assert "立即联系当地急救服务" in prepared.prompt


def test_langgraph_recalls_confirmed_long_term_memory_before_prompt():
    reader = FakeMemoryReader()
    service = ChatService(
        intent_service=FakeIntentService(),
        entity_service=FakeEntityService(),
        retrieval_service=FakeRetrievalService(),
        prompt_service=PromptService(),
        llm_service=FakeLLMService(),
        context_service=ContextService(),
        query_rewrite_service=FakeRewriteService(),
        tool_router=AgentToolRouter(
            profile_enabled=False,
            emergency_enabled=False,
            memory_enabled=True,
        ),
        memory_reader=reader,
    )

    prepared = service.prepare(
        ChatRequest(
            query="请介绍高血压",
            model="fake-model",
            user_id="12345678-1234-5678-1234-567812345678",
        )
    )

    assert reader.calls == 1
    assert prepared.selected_tools == (KNOWLEDGE_SEARCH_TOOL, MEMORY_RECALL_TOOL)
    assert "用户偏好简洁回答" in prepared.prompt
    assert prepared.workflow_path == (
        "understand_query",
        "recognize_intent",
        "route_tools",
        "search_medical_knowledge",
        "recall_user_memory",
        "build_prompt",
    )
