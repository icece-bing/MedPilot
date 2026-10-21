"""应用依赖装配；所有入口共享同一套业务服务。"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

from app.infrastructure.neo4j import create_neo4j_graph
from app.infrastructure.database import database_health
from app.infrastructure.embedding_client import OllamaEmbeddingClient
from app.infrastructure.milvus_store import MilvusVectorStore
from app.infrastructure.ner_loader import NerResources, load_ner_resources
from app.infrastructure.ollama_client import OllamaClient
from app.repositories.knowledge_graph import Neo4jKnowledgeGraphRepository
from app.repositories.document_search import PostgresDocumentSearchRepository
from app.services.bm25_retriever import BM25Retriever
from app.services.agent_tools import AgentToolRouter
from app.services.chat_service import ChatService
from app.services.context_service import ContextService
from app.services.entity_service import EntityService
from app.services.intent_service import IntentService
from app.services.llm_service import LLMService
from app.services.prompt_service import PromptService
from app.services.query_rewrite_service import QueryRewriteService
from app.services.reranker import CrossEncoderReranker
from app.services.retrieval_service import RetrievalService
from app.services.vector_retriever import MilvusRetriever
from config import settings


@dataclass(frozen=True)
class ApplicationContainer:
    chat_service: ChatService
    knowledge_graph: Neo4jKnowledgeGraphRepository
    ner_resources: NerResources
    vector_store: MilvusVectorStore | None = None

    def health(self, model: str) -> dict:
        available_models = self.chat_service.list_models()
        postgresql = database_health()
        milvus = self.vector_store.health() if self.vector_store else {"status": "disabled"}
        required_dependencies_ok = (
            model in available_models
            and postgresql["status"] == "ok"
            and (not settings.MILVUS_REQUIRED or milvus["status"] == "ok")
        )
        return {
            "status": "ok" if required_dependencies_ok else "degraded",
            "ollama": {
                "available_models": available_models,
                "configured_model_available": model in available_models,
            },
            "neo4j": self.knowledge_graph.graph_counts(),
            "postgresql": postgresql,
            "milvus": milvus,
            "agent": {
                "framework": "langgraph",
                "profile_tool_enabled": settings.AGENT_PROFILE_TOOL_ENABLED,
                "emergency_tool_enabled": settings.AGENT_EMERGENCY_TOOL_ENABLED,
            },
            "ner": {
                "checkpoint": settings.NER_CHECKPOINT,
                "device": str(self.ner_resources.device),
            },
        }


@lru_cache(maxsize=1)
def get_container() -> ApplicationContainer:
    """延迟创建进程级依赖；便于 Web、API 和测评复用连接及模型。"""

    ollama_client = OllamaClient(settings.OLLAMA_TEMPERATURE, settings.OLLAMA_SEED)
    graph = create_neo4j_graph(settings)
    repository = Neo4jKnowledgeGraphRepository(graph)
    ner_resources = load_ner_resources(settings.NER_CHECKPOINT)
    document_repository = PostgresDocumentSearchRepository(settings.DATABASE_URL)
    bm25_retriever = (
        BM25Retriever(document_repository, top_k=settings.BM25_TOP_K)
        if settings.HYBRID_RETRIEVAL_ENABLED
        else None
    )
    vector_store = None
    vector_retriever = None
    reranker = None
    if settings.HYBRID_RETRIEVAL_ENABLED and settings.MILVUS_ENABLED:
        vector_store = MilvusVectorStore(
            uri=settings.MILVUS_URI,
            token=settings.MILVUS_TOKEN,
            collection_name=settings.MILVUS_COLLECTION,
            dimension=settings.EMBEDDING_DIMENSION,
        )
        vector_retriever = MilvusRetriever(
            document_repository,
            OllamaEmbeddingClient(settings.EMBEDDING_MODEL, settings.EMBEDDING_DIMENSION),
            vector_store,
            top_k=settings.VECTOR_TOP_K,
        )
    if settings.HYBRID_RETRIEVAL_ENABLED and settings.RERANK_ENABLED:
        reranker = CrossEncoderReranker(
            settings.RERANK_MODEL,
            device=settings.RERANK_DEVICE,
            batch_size=settings.RERANK_BATCH_SIZE,
            max_length=settings.RERANK_MAX_LENGTH,
        )

    chat_service = ChatService(
        intent_service=IntentService(ollama_client),
        entity_service=EntityService(ner_resources),
        retrieval_service=RetrievalService(
            repository,
            bm25_retriever=bm25_retriever,
            vector_retriever=vector_retriever,
            top_k=settings.RETRIEVAL_TOP_K,
            rrf_k=settings.RRF_K,
            vector_required=settings.MILVUS_REQUIRED,
            reranker=reranker,
            rerank_candidate_k=settings.RERANK_CANDIDATE_K,
            rerank_top_k=settings.RERANK_TOP_K,
            rerank_required=settings.RERANK_REQUIRED,
        ),
        prompt_service=PromptService(),
        llm_service=LLMService(ollama_client),
        context_service=ContextService(
            max_messages=settings.HISTORY_MAX_MESSAGES,
            max_chars=settings.HISTORY_MAX_CHARS,
        ),
        query_rewrite_service=QueryRewriteService(ollama_client),
        tool_router=AgentToolRouter(
            profile_enabled=settings.AGENT_PROFILE_TOOL_ENABLED,
            emergency_enabled=settings.AGENT_EMERGENCY_TOOL_ENABLED,
            memory_enabled=settings.MEMORY_ENABLED,
        ),
    )
    return ApplicationContainer(chat_service, repository, ner_resources, vector_store)


def get_chat_service() -> ChatService:
    return get_container().chat_service
