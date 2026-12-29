from __future__ import annotations

import uuid

from app.repositories.document_search import SearchableChunk
from app.schemas.retrieval import RetrievalCandidate, VectorHit
from app.services.bm25_retriever import BM25Retriever
from app.services.rrf import reciprocal_rank_fusion
from app.services.vector_retriever import MilvusRetriever
from app.services.vector_index_service import VectorIndexService
from app.services.retrieval_service import RetrievalService


def chunk(content: str, title: str = "医学指南", owner=None) -> SearchableChunk:
    return SearchableChunk(
        chunk_id=uuid.uuid4(),
        document_id=uuid.uuid4(),
        content=content,
        title=title,
        page_start=1,
        section_title=None,
        scope="private" if owner else "authoritative",
        owner_user_id=owner,
        trust_level="user_provided" if owner else "verified_authoritative",
        source_name="测试来源",
        source_url=None,
        version="1.0",
    )


def test_bm25_prefers_exact_medical_terms():
    hypertension = chunk("高血压患者应定期监测收缩压和舒张压。", "高血压管理")
    diabetes = chunk("糖尿病患者应监测空腹血糖。", "糖尿病管理")

    class Repository:
        def accessible_chunks(self, user_id):
            return [diabetes, hypertension]

    results = BM25Retriever(Repository(), top_k=2).retrieve("高血压的收缩压怎么监测", "user")

    assert results[0].metadata["chunk_id"] == str(hypertension.chunk_id)
    assert results[0].source_type == "bm25"
    assert results[0].score > results[1].score


def test_rrf_merges_same_chunk_from_bm25_and_milvus():
    bm25 = RetrievalCandidate("chunk:1", "高血压内容", "bm25", 3.2, {"title": "指南"})
    vector = RetrievalCandidate("chunk:1", "高血压内容", "milvus", 0.91, {"title": "指南"})
    graph = RetrievalCandidate("neo4j:1", "高血压属于慢性病", "neo4j", 1.0)

    fused = reciprocal_rank_fusion([[bm25], [vector], [graph]], top_k=3, rrf_k=60)

    assert fused[0].candidate_id == "chunk:1"
    assert fused[0].source_type == "hybrid"
    assert fused[0].metadata["retrieval_channels"] == ["bm25", "milvus"]
    assert len(fused) == 2


def test_milvus_result_is_rechecked_by_postgres_permissions():
    allowed = chunk("允许访问的医学资料")
    forbidden_id = str(uuid.uuid4())

    class Repository:
        def accessible_chunks_by_ids(self, user_id, chunk_ids):
            assert forbidden_id in chunk_ids
            return {str(allowed.chunk_id): allowed}

    class Embedder:
        def embed_query(self, text):
            return [1.0, 0.0]

    class Store:
        def search(self, vector, user_id, limit):
            return [VectorHit(forbidden_id, 0.99), VectorHit(str(allowed.chunk_id), 0.8)]

    results = MilvusRetriever(Repository(), Embedder(), Store(), top_k=2).retrieve(
        "相似医学问题", "current-user"
    )

    assert [item.metadata["chunk_id"] for item in results] == [str(allowed.chunk_id)]


def test_vector_index_service_marks_successful_chunks():
    item = chunk("需要生成向量的医学资料")

    class Repository:
        indexed = []
        failed = []

        def pending_vector_chunks(self, limit):
            return [item]

        def mark_indexed(self, ids, model):
            self.indexed = list(ids)
            self.model = model

        def mark_failed(self, ids, error):
            self.failed = list(ids)

    class Embedder:
        def embed_documents(self, texts):
            return [[0.1, 0.2]]

    class Store:
        def upsert(self, chunks, vectors):
            assert chunks == [item]
            assert vectors == [[0.1, 0.2]]

    repository = Repository()
    result = VectorIndexService(repository, Embedder(), Store(), "fake-embed").sync_pending()

    assert result.indexed == 1
    assert repository.indexed == [item.chunk_id]
    assert repository.model == "fake-embed"
    assert not repository.failed


def test_hybrid_retrieval_degrades_when_vector_store_is_unavailable():
    lexical = RetrievalCandidate("chunk:1", "高血压应监测血压。", "bm25", 2.0)

    class KnowledgeGraph:
        def get_diseases_by_symptom(self, symptom): return []
        def get_disease_attribute(self, disease, attribute): return None
        def get_related_entities(self, disease, relation, target): return []
        def get_drug_producers(self, drug): return []

    class BM25:
        def retrieve(self, query, user_id, top_k=None): return [lexical]

    class BrokenVector:
        def retrieve(self, query, user_id, top_k=None): raise RuntimeError("offline")

    result = RetrievalService(
        KnowledgeGraph(),
        bm25_retriever=BM25(),
        vector_retriever=BrokenVector(),
        vector_required=False,
    ).retrieve("[]", {}, query="高血压", user_id="user")

    assert result.evidence[0].content == lexical.content
    assert result.channel_status["bm25"] == "ok"
    assert result.channel_status["milvus"] == "unavailable:RuntimeError"
