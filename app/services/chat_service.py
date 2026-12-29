"""完整医疗问答用例的应用编排服务。"""

from __future__ import annotations

import logging
import time
from typing import Iterator

from app.schemas.chat import ChatRequest, ChatResponse, PreparedChat, StageTimings
from app.services.agent_tools import (
    EMERGENCY_SCREEN_TOOL,
    AgentToolRouter,
    EmergencyScreenTool,
    HealthProfileReader,
    MemoryReader,
    PostgresMemoryReader,
    PostgresHealthProfileReader,
)
from app.services.agent_workflow import MedicalAgentWorkflow
from app.services.answer_policy_service import AnswerPolicyService
from app.services.citation_service import CitationService
from app.services.context_service import ContextService
from app.services.entity_service import EntityService
from app.services.intent_service import IntentService
from app.services.llm_service import LLMService
from app.services.prompt_service import PromptService
from app.services.query_rewrite_service import QueryRewriteService
from app.services.retrieval_service import RetrievalService

logger = logging.getLogger(__name__)


class ChatService:
    """UI、HTTP API 和离线测评共用的唯一问答入口。"""

    def __init__(
        self,
        intent_service: IntentService,
        entity_service: EntityService,
        retrieval_service: RetrievalService,
        prompt_service: PromptService,
        llm_service: LLMService,
        context_service: ContextService,
        query_rewrite_service: QueryRewriteService,
        citation_service: CitationService | None = None,
        tool_router: AgentToolRouter | None = None,
        health_profile_reader: HealthProfileReader | None = None,
        memory_reader: MemoryReader | None = None,
        emergency_tool: EmergencyScreenTool | None = None,
        answer_policy_service: AnswerPolicyService | None = None,
    ) -> None:
        self.intent_service = intent_service
        self.entity_service = entity_service
        self.retrieval_service = retrieval_service
        self.prompt_service = prompt_service
        self.llm_service = llm_service
        self.context_service = context_service
        self.query_rewrite_service = query_rewrite_service
        self.citation_service = citation_service or CitationService()
        self.answer_policy_service = answer_policy_service or AnswerPolicyService()
        self.workflow = MedicalAgentWorkflow(
            intent_service=intent_service,
            entity_service=entity_service,
            retrieval_service=retrieval_service,
            prompt_service=prompt_service,
            llm_service=llm_service,
            context_service=context_service,
            query_rewrite_service=query_rewrite_service,
            citation_service=self.citation_service,
            tool_router=tool_router or AgentToolRouter(),
            health_profile_reader=health_profile_reader or PostgresHealthProfileReader(),
            memory_reader=memory_reader or PostgresMemoryReader(),
            emergency_tool=emergency_tool or EmergencyScreenTool(),
            answer_policy_service=self.answer_policy_service,
        )

    def list_models(self) -> list[str]:
        return self.llm_service.list_models()

    def prepare(self, request: ChatRequest) -> PreparedChat:
        return self.workflow.prepare(request)

    def generate_answer(self, prepared: PreparedChat) -> ChatResponse:
        answer_start = time.perf_counter()
        answer = prepared.fixed_answer or self.llm_service.generate(prepared.request.model, prepared.prompt)
        answer_seconds = time.perf_counter() - answer_start
        timings = StageTimings(
            context_seconds=prepared.timings.context_seconds,
            rewrite_seconds=prepared.timings.rewrite_seconds,
            intent_seconds=prepared.timings.intent_seconds,
            routing_seconds=prepared.timings.routing_seconds,
            retrieval_seconds=prepared.timings.retrieval_seconds,
            rerank_seconds=prepared.timings.rerank_seconds,
            answer_seconds=round(answer_seconds, 4),
            total_seconds=round(prepared.timings.total_seconds + answer_seconds, 4),
        )
        logger.info(
            "chat.answer.done trace_id=%s answer_s=%.4f total_s=%.4f",
            prepared.trace_id,
            timings.answer_seconds,
            timings.total_seconds,
        )
        return self._response(
            prepared,
            answer,
            timings,
            (*prepared.workflow_path, "generate_answer", "audit_citations"),
        )

    def chat(self, request: ChatRequest) -> ChatResponse:
        return self.workflow.chat(request)

    def stream_answer(self, prepared: PreparedChat) -> Iterator[str]:
        if prepared.fixed_answer:
            yield prepared.fixed_answer
            return
        yield from self.llm_service.stream(prepared.request.model, prepared.prompt)

    def response_from_stream(self, prepared: PreparedChat, answer: str, answer_seconds: float) -> ChatResponse:
        timings = StageTimings(
            context_seconds=prepared.timings.context_seconds,
            rewrite_seconds=prepared.timings.rewrite_seconds,
            intent_seconds=prepared.timings.intent_seconds,
            routing_seconds=prepared.timings.routing_seconds,
            retrieval_seconds=prepared.timings.retrieval_seconds,
            rerank_seconds=prepared.timings.rerank_seconds,
            answer_seconds=round(answer_seconds, 4),
            total_seconds=round(prepared.timings.total_seconds + answer_seconds, 4),
        )
        return self._response(
            prepared,
            answer,
            timings,
            (*prepared.workflow_path, "generate_answer_stream", "audit_citations"),
        )

    def _response(
        self,
        prepared: PreparedChat,
        answer: str,
        timings: StageTimings,
        workflow_path: tuple[str, ...],
    ) -> ChatResponse:
        answer = self.answer_policy_service.normalize(
            prepared.fixed_answer or answer,
            prepared.evidence,
            emergency=EMERGENCY_SCREEN_TOOL in prepared.selected_tools,
        )
        return ChatResponse(
            trace_id=prepared.trace_id,
            answer=answer,
            answer_mode=self.answer_policy_service.answer_mode(
                prepared.fixed_answer, prepared.retrieval_status, prepared.evidence,
            ),
            resolved_query=prepared.resolved_query,
            history_message_count=len(prepared.history),
            raw_intent=prepared.raw_intent,
            intents=prepared.intents,
            entities=prepared.entities,
            evidence=prepared.evidence,
            retrieval_status=prepared.retrieval_status,
            selected_tools=prepared.selected_tools,
            tool_calls=prepared.tool_calls,
            workflow_path=workflow_path,
            citation_audit=self.citation_service.audit(answer, prepared.evidence),
            prompt=prepared.prompt,
            timings=timings,
        )
