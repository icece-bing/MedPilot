"""Milvus语义检索以及PostgreSQL最终权限复核。"""

from __future__ import annotations

from app.infrastructure.embedding_client import EmbeddingClient
from app.infrastructure.milvus_store import MilvusVectorStore
from app.repositories.document_search import PostgresDocumentSearchRepository
from app.schemas.retrieval import RetrievalCandidate


class MilvusRetriever:
    def __init__(
        self,
        repository: PostgresDocumentSearchRepository,
        embedder: EmbeddingClient,
        store: MilvusVectorStore,
        top_k: int = 8,
    ) -> None:
        self.repository = repository
        self.embedder = embedder
        self.store = store
        self.top_k = top_k

    def retrieve(self, query: str, user_id: str, top_k: int | None = None) -> list[RetrievalCandidate]:
        limit = top_k or self.top_k
        vector = self.embedder.embed_query(query)
        # 多取一些，再由PostgreSQL权限复核和删除后数据校验进行过滤。
        hits = self.store.search(vector, user_id, max(limit * 3, limit))
        authorized = self.repository.accessible_chunks_by_ids(
            user_id,
            [item.chunk_id for item in hits],
        )
        result: list[RetrievalCandidate] = []
        for hit in hits:
            chunk = authorized.get(hit.chunk_id)
            if chunk is None:
                continue
            result.append(
                RetrievalCandidate(
                    candidate_id=f"chunk:{chunk.chunk_id}",
                    content=chunk.content,
                    source_type="milvus",
                    score=round(hit.score, 6),
                    metadata={**chunk.metadata(), "chunk_id": str(chunk.chunk_id)},
                )
            )
            if len(result) >= limit:
                break
        return result
