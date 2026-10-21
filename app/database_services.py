"""为界面层提供一次请求范围内的PostgreSQL业务服务。"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from typing import Iterator

from app.infrastructure.database import session_scope
from app.infrastructure.ollama_client import OllamaClient
from app.infrastructure.embedding_client import OllamaEmbeddingClient
from app.infrastructure.memory_vector_store import MilvusMemoryStore
from app.repositories.conversations import SqlAlchemyConversationRepository
from app.repositories.medical import SqlAlchemyMedicalRepository
from app.repositories.medications import SqlAlchemyMedicationRepository
from app.repositories.memories import SqlAlchemyMemoryRepository
from app.repositories.users import SqlAlchemyUserRepository
from app.services.conversation_service import ConversationService
from app.services.health_profile_service import HealthProfileService
from app.services.ingestion_service import IngestionService
from app.services.medical_analysis_service import MedicalAnalysisService
from app.services.medication_service import MedicationService
from app.services.memory_service import MemoryService
from app.services.user_service import UserService
from config import settings


@dataclass(frozen=True)
class DatabaseServices:
    users: UserService
    conversations: ConversationService
    health_profiles: HealthProfileService
    ingestion: IngestionService
    medical_analyses: MedicalAnalysisService
    medications: MedicationService
    memories: MemoryService


@contextmanager
def database_services() -> Iterator[DatabaseServices]:
    """提交成功操作，异常时回滚，并始终关闭数据库Session。"""

    with session_scope() as session:
        users = SqlAlchemyUserRepository(session)
        medical = SqlAlchemyMedicalRepository(session)
        medications = SqlAlchemyMedicationRepository(session)
        conversation_repository = SqlAlchemyConversationRepository(session)
        memory_repository = SqlAlchemyMemoryRepository(session)
        memory_embedder = None
        memory_vector_stores = {}
        if settings.MEMORY_VECTOR_ENABLED:
            memory_embedder = OllamaEmbeddingClient(
                settings.EMBEDDING_MODEL, settings.EMBEDDING_DIMENSION
            )
            memory_vector_stores = {
                "semantic": MilvusMemoryStore(
                    settings.MILVUS_URI,
                    settings.MILVUS_TOKEN,
                    settings.MEMORY_SEMANTIC_COLLECTION,
                    settings.EMBEDDING_DIMENSION,
                ),
                "episodic": MilvusMemoryStore(
                    settings.MILVUS_URI,
                    settings.MILVUS_TOKEN,
                    settings.MEMORY_EPISODIC_COLLECTION,
                    settings.EMBEDDING_DIMENSION,
                ),
            }
        memory_service = MemoryService(
            memory_repository,
            users,
            conversation_repository,
            OllamaClient(settings.OLLAMA_TEMPERATURE, settings.OLLAMA_SEED),
            embedder=memory_embedder,
            vector_stores=memory_vector_stores,
            vector_required=settings.MEMORY_VECTOR_REQUIRED,
            embedding_model=settings.EMBEDDING_MODEL,
            top_k=settings.MEMORY_TOP_K,
            max_records=settings.MEMORY_MAX_RECORDS,
        )
        yield DatabaseServices(
            users=UserService(users),
            conversations=ConversationService(
                conversation_repository,
                users,
                memory_cleanup=memory_service,
            ),
            health_profiles=HealthProfileService(medical, users),
            ingestion=IngestionService(
                medical,
                users,
                upload_dir=settings.UPLOAD_DIR,
                max_bytes=settings.UPLOAD_MAX_BYTES,
                chunk_size=settings.DOCUMENT_CHUNK_SIZE,
                chunk_overlap=settings.DOCUMENT_CHUNK_OVERLAP,
            ),
            medical_analyses=MedicalAnalysisService(
                medical,
                users,
                OllamaClient(settings.OLLAMA_TEMPERATURE, settings.OLLAMA_SEED),
                max_chars=settings.MEDICAL_ANALYSIS_MAX_CHARS,
                max_bytes=settings.UPLOAD_MAX_BYTES,
                history_limit=settings.MEDICAL_ANALYSIS_HISTORY_LIMIT,
            ),
            medications=MedicationService(
                medications,
                medical,
                users,
                OllamaClient(settings.OLLAMA_TEMPERATURE, settings.OLLAMA_SEED),
                max_input_chars=settings.MEDICATION_INPUT_MAX_CHARS,
                history_limit=settings.MEDICATION_CHECK_HISTORY_LIMIT,
            ),
            memories=memory_service,
        )
