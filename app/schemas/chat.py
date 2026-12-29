"""聊天业务在各层之间使用的稳定数据契约。"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Literal, Optional, Tuple


@dataclass(frozen=True)
class HistoryMessage:
    """一条可供短期会话上下文消费的历史消息。"""

    role: Literal["user", "assistant"]
    content: str


@dataclass(frozen=True)
class ChatRequest:
    """一次问答请求。用户和会话标识为后续权限隔离、记忆预留。"""

    query: str
    model: str
    user_id: str = "anonymous"
    session_id: str = "default"
    history: Tuple[HistoryMessage, ...] = ()

    def __post_init__(self) -> None:
        if not self.query.strip():
            raise ValueError("query 不能为空")
        if not self.model.strip():
            raise ValueError("model 不能为空")


@dataclass(frozen=True)
class Evidence:
    """统一证据结构，可同时承载 Neo4j、BM25、Milvus 和记忆结果。"""

    content: str
    source_type: str = "neo4j"
    source_id: Optional[str] = None
    score: Optional[float] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    citation_id: Optional[str] = None


@dataclass(frozen=True)
class CitationAudit:
    """回答中的引用编号与本轮证据编号是否一致。"""

    available_ids: Tuple[str, ...] = ()
    cited_ids: Tuple[str, ...] = ()
    invalid_ids: Tuple[str, ...] = ()
    missing_required_citation: bool = False
    valid: bool = True


@dataclass(frozen=True)
class ToolCallTrace:
    """一次受控工具调用的可观测记录，不保存健康档案正文等敏感输出。"""

    tool_name: str
    status: str
    reason: str
    latency_seconds: float = 0.0
    output_summary: str = ""


@dataclass
class StageTimings:
    """一次问答的分阶段耗时，单位为秒。"""

    context_seconds: float = 0.0
    rewrite_seconds: float = 0.0
    intent_seconds: float = 0.0
    routing_seconds: float = 0.0
    retrieval_seconds: float = 0.0
    rerank_seconds: float = 0.0
    answer_seconds: float = 0.0
    total_seconds: float = 0.0


@dataclass(frozen=True)
class PreparedChat:
    """已经完成意图、NER、检索和 Prompt 构建的中间结果。"""

    trace_id: str
    request: ChatRequest
    resolved_query: str
    history: Tuple[HistoryMessage, ...]
    raw_intent: str
    intents: Tuple[str, ...]
    entities: Dict[str, str]
    evidence: Tuple[Evidence, ...]
    retrieval_status: Dict[str, str]
    selected_tools: Tuple[str, ...]
    tool_calls: Tuple[ToolCallTrace, ...]
    workflow_path: Tuple[str, ...]
    prompt: str
    timings: StageTimings
    fixed_answer: str | None = None


@dataclass(frozen=True)
class ChatResponse:
    """对 UI、API 和离线评测统一返回的完整结果。"""

    trace_id: str
    answer: str
    resolved_query: str
    history_message_count: int
    raw_intent: str
    intents: Tuple[str, ...]
    entities: Dict[str, str]
    evidence: Tuple[Evidence, ...]
    retrieval_status: Dict[str, str]
    selected_tools: Tuple[str, ...]
    tool_calls: Tuple[ToolCallTrace, ...]
    workflow_path: Tuple[str, ...]
    citation_audit: CitationAudit
    prompt: str
    timings: StageTimings
    answer_mode: str = "unknown"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)
