"""把PostgreSQL中可检索的文本块同步到Milvus。"""

from __future__ import annotations

from dataclasses import dataclass

from app.infrastructure.embedding_client import EmbeddingClient
from app.infrastructure.milvus_store import MilvusVectorStore
from app.repositories.document_search import PostgresDocumentSearchRepository


@dataclass(frozen=True)
class VectorSyncResult:
    selected: int
    indexed: int
    failed: int
    error: str | None = None


class VectorIndexService:
    def __init__(
        self,
        repository: PostgresDocumentSearchRepository,
        embedder: EmbeddingClient,
        store: MilvusVectorStore,
        embedding_model: str,
    ) -> None:
        self.repository = repository
        self.embedder = embedder
        self.store = store
        self.embedding_model = embedding_model

    def sync_pending(self, limit: int = 100) -> VectorSyncResult:
        chunks = self.repository.pending_vector_chunks(limit)
        if not chunks:
            return VectorSyncResult(selected=0, indexed=0, failed=0)
        chunk_ids = [item.chunk_id for item in chunks]
        try:
            vectors = self.embedder.embed_documents([item.content for item in chunks])
            self.store.upsert(chunks, vectors)
            self.repository.mark_indexed(chunk_ids, self.embedding_model)
            return VectorSyncResult(selected=len(chunks), indexed=len(chunks), failed=0)
        except Exception as exc:
            message = str(exc)[:1000] or type(exc).__name__
            self.repository.mark_failed(chunk_ids, message)
            return VectorSyncResult(
                selected=len(chunks),
                indexed=0,
                failed=len(chunks),
                error=message,
            )

    def rebuild(self) -> int:
        self.store.drop_collection()
        return self.repository.reset_vector_state()
