"""用LangGraph编排医疗Agent的理解、工具路由、生成和引用校验。"""

from __future__ import annotations

import logging
import time
import uuid
from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph

from app.schemas.chat import (
    ChatRequest,
    ChatResponse,
    CitationAudit,
    Evidence,
    PreparedChat,
    StageTimings,
    ToolCallTrace,
)
from app.services.agent_tools import (
    EMERGENCY_SCREEN_TOOL,
    HEALTH_PROFILE_TOOL,
    KNOWLEDGE_SEARCH_TOOL,
    MEMORY_RECALL_TOOL,
    AgentToolRouter,
    EmergencyScreenTool,
    HealthProfileReader,
    MemoryReader,
    ToolDecision,
)
from app.services.answer_policy_service import AnswerPolicyService
from app.services.citation_service import CitationService
from app.services.context_service import ContextService, ConversationContext
from app.services.entity_service import EntityService
from app.services.intent_service import IntentService
from app.services.llm_service import LLMService
from app.services.prompt_service import PromptService
from app.services.query_rewrite_service import QueryRewriteService
from app.services.retrieval_service import RetrievalResult, RetrievalService

logger = logging.getLogger(__name__)
#给当前这个文件，领一个以文件名命名的专属日志器，后面用它分级打日志、并自动标出日志来自哪个文件”。


class AgentState(TypedDict, total=False):
    request: ChatRequest
    execution_mode: Literal["prepare", "complete"]
    started_at: float
    trace_id: str
    context: ConversationContext
    resolved_query: str
    entities: dict[str, str]
    raw_intent: str
    intents: tuple[str, ...]
    decisions: tuple[ToolDecision, ...]
    selected_tools: tuple[str, ...]
    tool_calls: tuple[ToolCallTrace, ...]
    agent_contexts: tuple[str, ...]
    retrieval: RetrievalResult
    evidence: tuple[Evidence, ...]
    retrieval_status: dict[str, str]
    prompt: str
    answer: str
    fixed_answer: str | None
    citation_audit: CitationAudit
    workflow_path: tuple[str, ...]
    context_seconds: float
    rewrite_seconds: float
    intent_seconds: float
    routing_seconds: float
    retrieval_seconds: float
    rerank_seconds: float
    answer_seconds: float
    total_seconds: float


class MedicalAgentWorkflow:
    """LangGraph工作流；节点只更新状态，数据库访问被限制在白名单工具中。"""

    def __init__( #self.xxx = xxx 都是“把东西存到我自己的架子上”，
        self,
        *, #强制后面的参数必须用关键字传
        intent_service: IntentService,#意图识别
        entity_service: EntityService,#实体抽取
        retrieval_service: RetrievalService, #检索（RAG）
        prompt_service: PromptService,#拼prompt
        llm_service: LLMService,#调用大模型
        context_service: ContextService,#多轮上下文
        query_rewrite_service: QueryRewriteService, #query改写/指代消解
        citation_service: CitationService,#引用审计
        tool_router: AgentToolRouter,#工具路由
        health_profile_reader: HealthProfileReader, #健康档案读取工具
        memory_reader: MemoryReader, #记忆读取工具
        emergency_tool: EmergencyScreenTool, #急诊筛查工具
        answer_policy_service: AnswerPolicyService, #回答策略/安全策略
    ) -> None:  #纯搬运，把传进来的参数挂到自己身上 ，左边 self.intent_service 是“我的架子格子”，右边是“传进来的那件东西”
        self.intent_service = intent_service  #存下来之后，图里的各个节点方法（比如 _intent_node）就能用 self.intent_service.predict(...) 调它
        self.entity_service = entity_service
        self.retrieval_service = retrieval_service
        self.prompt_service = prompt_service
        self.llm_service = llm_service
        self.context_service = context_service
        self.query_rewrite_service = query_rewrite_service
        self.citation_service = citation_service
        self.tool_router = tool_router
        self.health_profile_reader = health_profile_reader
        self.memory_reader = memory_reader
        self.emergency_tool = emergency_tool
        self.answer_policy_service = answer_policy_service
        self.graph = self._compile()  # 调的是这个类自己的另一个方法（名字带下划线，意思是“内部用”）  具体就是创建节点、边、等，并编译成可运行图

    def _compile(self):
        graph = StateGraph(AgentState)
        graph.add_node("understand_query", self._understand_query)
        graph.add_node("recognize_intent", self._recognize_intent)
        graph.add_node("route_tools", self._route_tools)
        graph.add_node("search_medical_knowledge", self._search_medical_knowledge)
        graph.add_node("read_health_profile", self._read_health_profile)
        graph.add_node("recall_user_memory", self._recall_user_memory)
        graph.add_node("screen_emergency_risk", self._screen_emergency_risk)#筛查紧急风险
        graph.add_node("build_prompt", self._build_prompt)
        graph.add_node("generate_answer", self._generate_answer)
        graph.add_node("audit_citations", self._audit_citations)#审计的引用
        graph.add_edge(START, "understand_query")
        graph.add_conditional_edges(
            "understand_query",
            lambda s: "route_tools" if s.get("retrieval") else "recognize_intent",
            ["route_tools", "recognize_intent"],
        )
        graph.add_edge("recognize_intent", "route_tools")
        graph.add_conditional_edges(
            "route_tools",
            self._after_route,
            {
                KNOWLEDGE_SEARCH_TOOL: "search_medical_knowledge",#如果 _after_route 返回了 KNOWLEDGE_SEARCH_TOOL 这个标签，
                #就把流程导向名叫 search_medical_knowledge 的节点。
                MEMORY_RECALL_TOOL: "recall_user_memory",
                HEALTH_PROFILE_TOOL: "read_health_profile",
                EMERGENCY_SCREEN_TOOL: "screen_emergency_risk",
                "build_prompt": "build_prompt",
            },
        )
        graph.add_conditional_edges(
            "search_medical_knowledge",
            self._after_knowledge_search,
            {
                MEMORY_RECALL_TOOL: "recall_user_memory",
                HEALTH_PROFILE_TOOL: "read_health_profile",
                EMERGENCY_SCREEN_TOOL: "screen_emergency_risk",
                "build_prompt": "build_prompt",
            },
        )
        graph.add_conditional_edges(
            "recall_user_memory",
            self._after_memory_recall,
            {
                HEALTH_PROFILE_TOOL: "read_health_profile",
                EMERGENCY_SCREEN_TOOL: "screen_emergency_risk",
                "build_prompt": "build_prompt",
            },
        )
        graph.add_conditional_edges(
            "read_health_profile",
            self._after_health_profile,
            {
                EMERGENCY_SCREEN_TOOL: "screen_emergency_risk",
                "build_prompt": "build_prompt",
            },
        )
        graph.add_edge("screen_emergency_risk", "build_prompt")
        graph.add_conditional_edges(
            "build_prompt",
            self._after_prompt,
            {"complete": "generate_answer", "prepare": END},
        )
        graph.add_edge("generate_answer", "audit_citations")
        graph.add_edge("audit_citations", END)
        return graph.compile()

    def prepare(self, request: ChatRequest) -> PreparedChat:
        state = self.graph.invoke(self._initial_state(request, "prepare"))
        return self._prepared_from_state(state)

    def chat(self, request: ChatRequest) -> ChatResponse:
        state = self.graph.invoke(self._initial_state(request, "complete"))
        return self._response_from_state(state)

    @staticmethod
    def _initial_state(request: ChatRequest, mode: Literal["prepare", "complete"]) -> AgentState:
        return {
            "request": request,
            "execution_mode": mode,
            "started_at": time.perf_counter(),
            "trace_id": uuid.uuid4().hex,
            "workflow_path": (),
            "tool_calls": (),
            "agent_contexts": (),
        }

    @staticmethod
    def _path(state: AgentState, node: str) -> tuple[str, ...]:
        return (*state.get("workflow_path", ()), node)

    def _understand_query(self, state: AgentState) -> AgentState:  #把用户本轮的问话整理成后面能用的干净版本，并记下各步耗时
        started = time.perf_counter()#高精度秒表 计时开始
        request = state["request"]
        context = self.context_service.build(request.history)
        resolved_query = request.query.strip()  #去掉首尾的空格 "  那能吃这个药吗  ".strip()   # → "那能吃这个药吗"
        # 高风险请求先按原文分流，不依赖改写、模型、知识库或生成成功。
        policy = self._risk_policy(resolved_query)
        if policy:
            return self._risk_state(state, context, resolved_query, policy, started)
        entities = self.entity_service.extract(resolved_query)
        rewrite_seconds = 0.0
        if context.messages and not entities:
            rewrite_started = time.perf_counter()
            if isinstance(self.entity_service, EntityService):
                resolved_query = self.entity_service.resolve_pronoun(resolved_query, context.messages)
            if resolved_query == request.query.strip():
                resolved_query = self.query_rewrite_service.rewrite(
                    resolved_query, context, request.model,
                )
            rewrite_seconds = time.perf_counter() - rewrite_started
            if resolved_query != request.query.strip():
                policy = self._risk_policy(resolved_query)
                if policy:
                    return self._risk_state(state, context, resolved_query, policy, started)
                entities = self.entity_service.extract(resolved_query)
        total = time.perf_counter() - started  #当前计时-开始时间
        return {
            "context": context,
            "resolved_query": resolved_query,
            "entities": entities,
            "context_seconds": round(max(0.0, total - rewrite_seconds), 4),
            "rewrite_seconds": round(rewrite_seconds, 4),
            "workflow_path": self._path(state, "understand_query"),
        }

    def _risk_policy(self, query: str) -> str | None:
        if self.tool_router.emergency_enabled and self.tool_router.emergency_hits(query):
            return "emergency"
        if self.answer_policy_service.medication_change(query):
            return "medication_change"
        return None

    def _risk_state(self, state, context, query, policy, started) -> AgentState:
        return {
            "context": context, "resolved_query": query, "entities": {}, "intents": (),
            "raw_intent": "", "retrieval": RetrievalResult("", (), {}, False, channel_status={"policy": policy}),
            "workflow_path": self._path(state, "understand_query"),
            "context_seconds": round(time.perf_counter() - started, 4), "rewrite_seconds": 0.0,
        }

    def _recognize_intent(self, state: AgentState) -> AgentState:
        started = time.perf_counter()
        if state["entities"].get("疾病症状") and not state["entities"].get("疾病"):
            return {"raw_intent": "", "intents": (), "intent_seconds": 0.0,
                    "workflow_path": self._path(state, "recognize_intent")}
        result = self.intent_service.recognize(
            state["resolved_query"],
            state["request"].model,
        )
        return {
            "raw_intent": result.raw_output,
            "intents": result.intents,
            "intent_seconds": round(time.perf_counter() - started, 4),
            "workflow_path": self._path(state, "recognize_intent"),
        }

    def _route_tools(self, state: AgentState) -> AgentState:
        started = time.perf_counter()
        decisions = self.tool_router.route(
            state["resolved_query"],
            user_id=state["request"].user_id,
            intents=state.get("intents", ()),
            entities=state.get("entities", {}),
        )
        if state.get("retrieval"):
            decisions = tuple(d for d in decisions if d.tool_name == EMERGENCY_SCREEN_TOOL)
        return {
            "decisions": decisions,
            "selected_tools": tuple(item.tool_name for item in decisions),
            "routing_seconds": round(time.perf_counter() - started, 4),
            "workflow_path": self._path(state, "route_tools"),
        }

    @staticmethod
    def _after_route(state: AgentState) -> str:
        selected = state.get("selected_tools", ())
        # 急症优先短路普通检索，避免把症状反查扩展为超长证据后再交给小模型。
        for tool_name in (
            EMERGENCY_SCREEN_TOOL,
            KNOWLEDGE_SEARCH_TOOL,
            MEMORY_RECALL_TOOL,
            HEALTH_PROFILE_TOOL,
        ):
            if tool_name in selected:
                return tool_name
        return "build_prompt"

    @staticmethod
    def _after_knowledge_search(state: AgentState) -> str:
        selected = state.get("selected_tools", ())
        if MEMORY_RECALL_TOOL in selected:
            return MEMORY_RECALL_TOOL
        if HEALTH_PROFILE_TOOL in selected:
            return HEALTH_PROFILE_TOOL
        if EMERGENCY_SCREEN_TOOL in selected:
            return EMERGENCY_SCREEN_TOOL
        return "build_prompt"

    @staticmethod
    def _after_memory_recall(state: AgentState) -> str:
        selected = state.get("selected_tools", ())
        if HEALTH_PROFILE_TOOL in selected:
            return HEALTH_PROFILE_TOOL
        if EMERGENCY_SCREEN_TOOL in selected:
            return EMERGENCY_SCREEN_TOOL
        return "build_prompt"

    @staticmethod
    def _after_health_profile(state: AgentState) -> str:
        if EMERGENCY_SCREEN_TOOL in state.get("selected_tools", ()):
            return EMERGENCY_SCREEN_TOOL
        return "build_prompt"

    @staticmethod
    def _decision(state: AgentState, tool_name: str) -> ToolDecision:
        return next(
            (item for item in state.get("decisions", ()) if item.tool_name == tool_name),
            ToolDecision(tool_name, "由Agent工作流选择"),
        )

    def _search_medical_knowledge(self, state: AgentState) -> AgentState:
        request = state["request"]
        decision = self._decision(state, KNOWLEDGE_SEARCH_TOOL)
        started = time.perf_counter()
        retrieval = self.retrieval_service.retrieve(
            state["raw_intent"],
            state.get("entities", {}),
            query=state["resolved_query"],
            user_id=request.user_id,
        )
        elapsed = time.perf_counter() - started
        rerank_seconds = retrieval.rerank_seconds
        trace = ToolCallTrace(
            tool_name=KNOWLEDGE_SEARCH_TOOL,
            status=next((v for v in retrieval.channel_status.values() if v.startswith("unavailable")),
                        "ok" if retrieval.evidence or retrieval.prompt_fragment or retrieval.symptom_candidates else "empty"),
            reason=decision.reason,
            latency_seconds=round(elapsed, 4),
            output_summary=f"返回{len(retrieval.evidence)}条结构化候选证据",
        )
        logger.info(
            "agent.tool trace_id=%s tool=%s status=%s",
            state["trace_id"],
            trace.tool_name,
            trace.status,
        )
        return {
            "retrieval": retrieval,
            "tool_calls": (*state.get("tool_calls", ()), trace),
            "retrieval_status": retrieval.channel_status,
            "retrieval_seconds": round(max(0.0, elapsed - rerank_seconds), 4),
            "rerank_seconds": round(rerank_seconds, 4),
            "workflow_path": self._path(state, "search_medical_knowledge"),
        }

    def _read_health_profile(self, state: AgentState) -> AgentState:
        output = self.health_profile_reader.read(state["request"].user_id)
        contexts = state.get("agent_contexts", ())
        if output.prompt_context:
            contexts = (*contexts, output.prompt_context)
        return {
            "tool_calls": (*state.get("tool_calls", ()), output.trace),
            "agent_contexts": contexts,
            "workflow_path": self._path(state, "read_health_profile"),
        }

    def _recall_user_memory(self, state: AgentState) -> AgentState:
        output = self.memory_reader.read(
            state["request"].user_id,
            state["resolved_query"],
        )
        contexts = state.get("agent_contexts", ())
        if output.prompt_context:
            contexts = (*contexts, output.prompt_context)
        return {
            "tool_calls": (*state.get("tool_calls", ()), output.trace),
            "agent_contexts": contexts,
            "workflow_path": self._path(state, "recall_user_memory"),
        }

    def _screen_emergency_risk(self, state: AgentState) -> AgentState:
        decision = self._decision(state, EMERGENCY_SCREEN_TOOL)
        output = self.emergency_tool.run(state["resolved_query"], decision.reason)
        contexts = state.get("agent_contexts", ())
        if output.prompt_context:
            contexts = (*contexts, output.prompt_context)
        return {
            "tool_calls": (*state.get("tool_calls", ()), output.trace),
            "agent_contexts": contexts,
            "workflow_path": self._path(state, "screen_emergency_risk"),
        }

    def _build_prompt(self, state: AgentState) -> AgentState:
        retrieval = state.get("retrieval") or RetrievalResult(
            prompt_fragment="",
            intents=state.get("intents", ()),
            entities=state.get("entities", {}),
            has_intent_evidence=False,
            channel_status={"agent": "no_knowledge_tool"},
        )
        prompt, evidence = self.prompt_service.build(
            state["request"].query,
            retrieval,
            context=state["context"],
            resolved_query=state["resolved_query"],
            agent_contexts=state.get("agent_contexts", ()),
        )
        policy = retrieval.channel_status.get("policy", "")
        fixed = self.answer_policy_service.fixed_answer(policy, state["resolved_query"], evidence)
        if evidence and state.get("agent_contexts") and not policy:
            # 需要结合个人背景时，不能直接返回通用图谱片段。
            fixed = None
        updates: AgentState = {
            "fixed_answer": fixed,
            "prompt": prompt,
            "evidence": evidence,
            "retrieval": retrieval,
            "retrieval_status": retrieval.channel_status,
            "workflow_path": self._path(state, "build_prompt"),
        }
        if state["execution_mode"] == "prepare":
            updates["total_seconds"] = round(time.perf_counter() - state["started_at"], 4)
        return updates

    @staticmethod
    def _after_prompt(state: AgentState) -> Literal["prepare", "complete"]:
        return state["execution_mode"]

    def _generate_answer(self, state: AgentState) -> AgentState:
        started = time.perf_counter()
        raw_answer = state.get("fixed_answer") or self.llm_service.generate(state["request"].model, state["prompt"])
        answer = self.answer_policy_service.normalize(
            raw_answer,
            state["evidence"],
            emergency=EMERGENCY_SCREEN_TOOL in state.get("selected_tools", ()),
        )
        return {
            "answer": answer,
            "answer_seconds": round(time.perf_counter() - started, 4),
            "workflow_path": self._path(state, "generate_answer"),
        }

    def _audit_citations(self, state: AgentState) -> AgentState:
        return {
            "citation_audit": self.citation_service.audit(state["answer"], state["evidence"]),
            "total_seconds": round(time.perf_counter() - state["started_at"], 4),
            "workflow_path": self._path(state, "audit_citations"),
        }

    @staticmethod
    def _timings(state: AgentState) -> StageTimings:
        return StageTimings(
            context_seconds=state.get("context_seconds", 0.0),
            rewrite_seconds=state.get("rewrite_seconds", 0.0),
            intent_seconds=state.get("intent_seconds", 0.0),
            routing_seconds=state.get("routing_seconds", 0.0),
            retrieval_seconds=state.get("retrieval_seconds", 0.0),
            rerank_seconds=state.get("rerank_seconds", 0.0),
            answer_seconds=state.get("answer_seconds", 0.0),
            total_seconds=state.get("total_seconds", 0.0),
        )

    def _prepared_from_state(self, state: AgentState) -> PreparedChat:
        return PreparedChat(
            trace_id=state["trace_id"],
            request=state["request"],
            fixed_answer=state.get("fixed_answer"),
            resolved_query=state["resolved_query"],
            history=state["context"].messages,
            raw_intent=state["raw_intent"],
            intents=state["retrieval"].intents,
            entities=state["retrieval"].entities,
            evidence=state["evidence"],
            retrieval_status=state["retrieval_status"],
            selected_tools=state["selected_tools"],
            tool_calls=state["tool_calls"],
            workflow_path=state["workflow_path"],
            prompt=state["prompt"],
            timings=self._timings(state),
        )

    def _response_from_state(self, state: AgentState) -> ChatResponse:
        return ChatResponse(
            trace_id=state["trace_id"],
            answer=state["answer"],
            answer_mode=self.answer_policy_service.answer_mode(
                state.get("fixed_answer"), state["retrieval_status"], state["evidence"],
            ),
            resolved_query=state["resolved_query"],
            history_message_count=len(state["context"].messages),
            raw_intent=state["raw_intent"],
            intents=state["retrieval"].intents,
            entities=state["retrieval"].entities,
            evidence=state["evidence"],
            retrieval_status=state["retrieval_status"],
            selected_tools=state["selected_tools"],
            tool_calls=state["tool_calls"],
            workflow_path=state["workflow_path"],
            citation_audit=state["citation_audit"],
            prompt=state["prompt"],
            timings=self._timings(state),
        )
