"""Controlled retrieval benchmark. Uses only a new collection and the public local fixture."""
from __future__ import annotations

from contextlib import contextmanager
import json
import math
import statistics
import time
import uuid
from pathlib import Path

from app.infrastructure.embedding_client import OllamaEmbeddingClient
from app.infrastructure.milvus_store import MilvusVectorStore
from app.infrastructure.neo4j import create_neo4j_graph
from app.repositories.document_search import SearchableChunk
from app.repositories.knowledge_graph import Neo4jKnowledgeGraphRepository
from app.services.bm25_retriever import BM25Retriever
from app.services.vector_retriever import MilvusRetriever
from app.services.retrieval_service import RetrievalService
from app.services.reranker import CrossEncoderReranker
from config import settings
from .fixture import records, DISEASES

FIELDS = {"symptom": "症状", "check": "检查项目", "cure_department": "所属科目", "desc": "简介"}
PROMPTS = {
    "symptom": ["有哪些症状？", "有什么表现？", "患者常有哪些不舒服？"],
    "check": ["需要哪些检查？", "通常做什么检查项目？", "会安排哪些检验？"],
    "cure_department": ["应该挂哪个科？", "去医院看什么科室？", "适合到哪个门诊就诊？"],
    "desc": ["是什么？", "请给个简介。", "这个病怎么理解？"],
}


class Corpus:
    """In-memory allowlist for the isolated benchmark. Never exposes user documents."""
    def __init__(self):
        self.docs = {}
        for disease, record in records().items():
            for key, title in FIELDS.items():
                value = record[key]
                if key == "cure_department":
                    value = value[-1:]
                if isinstance(value, list):
                    value = "、".join(value)
                if not value:
                    raise ValueError((disease, key))
                uid = uuid.uuid5(uuid.NAMESPACE_URL, f"medpilot/medical.json/{disease}/{key}")
                self.docs[str(uid)] = SearchableChunk(
                    uid, uid, f"{disease}的{title}：{value[:320]}", disease + title, None, key,
                    "authoritative", None, "evaluation_only", "data/medical.json", None, "fixture-v1")

    def accessible_chunks(self, user_id):
        return list(self.docs.values())

    def accessible_chunks_by_ids(self, user_id, ids):
        return {key: self.docs[key] for key in ids if key in self.docs}


def queries():
    for i, disease in enumerate(DISEASES):
        for j, (key, forms) in enumerate(PROMPTS.items()):
            yield disease + forms[(i + j) % len(forms)], disease, key


def graph_intent(query):
    # Disease span is provided for all runs. No gold relation is supplied to retrieval.
    if "症状" in query or "表现" in query:
        return "查询疾病的症状"
    if "检查" in query:
        return "查询疾病所需检查项目"
    if "科" in query:
        return "查询疾病所属科目"
    return "查询疾病简介"


def relevant(item, disease, key):
    if item.source_type == "neo4j":
        action = {"desc": "疾病简介", "symptom": "疾病的症状", "check": "疾病所需检查",
                  "cure_department": "疾病所属科目"}[key]
        return item.content.startswith(f"用户对{disease}可能有查询{action}需求，知识库内容如下：")
    return item.metadata["title"] == disease + FIELDS[key] and item.metadata["section"] == key


def metrics(rows):
    ranks = [row["rank"] for row in rows]
    latencies = sorted(row["ms"] for row in rows)
    return {"n": len(rows), "recall@5": round(sum(bool(r) for r in ranks)/len(rows), 4),
            "mrr@5": round(statistics.mean(1/r if r else 0 for r in ranks), 4),
            "p95_ms": latencies[math.ceil(len(rows)*.95)-1]}


@contextmanager
def isolated_retrievers():
    corpus = Corpus()
    chunks = corpus.accessible_chunks("anonymous")
    embed = OllamaEmbeddingClient(settings.EMBEDDING_MODEL, settings.EMBEDDING_DIMENSION)
    store = MilvusVectorStore(settings.MILVUS_URI, settings.MILVUS_TOKEN,
                              "mp_eval_" + uuid.uuid4().hex, settings.EMBEDDING_DIMENSION)
    print("Embedding", len(chunks), "chunks", flush=True)
    vectors = embed.embed_documents([c.content for c in chunks])
    health = store.health()
    if health["status"] != "ok":
        raise RuntimeError(health["error"])
    if health["collection_exists"]:
        raise RuntimeError("Refusing to reuse an existing collection")
    store.ensure_collection()
    try:
        store.upsert(chunks, vectors)
        store._client().flush(collection_name=store.collection_name)
        bm = BM25Retriever(corpus)
        dense = MilvusRetriever(corpus, embed, store)
        yield bm, dense, chunks
    finally:
        store.drop_collection()


def run():
    repo = Neo4jKnowledgeGraphRepository(create_neo4j_graph())
    with isolated_retrievers() as (bm, dense, chunks):
        rerank = CrossEncoderReranker(settings.RERANK_MODEL, device=settings.RERANK_DEVICE, batch_size=4)
        opts = dict(bm25_retriever=bm, vector_retriever=dense, vector_required=True, top_k=5)
        variants = {
            "Neo4j": RetrievalService(repo, top_k=5),
            "BM25+Milvus": RetrievalService(repo, **opts),
            "RRF": RetrievalService(repo, **opts),
            "RRF+Rerank": RetrievalService(repo, **opts, reranker=rerank, rerank_required=True, rerank_top_k=5),
        }
        runs = {name: [] for name in variants}
        examples = list(queries())
        for i, (query, disease, key) in enumerate([examples[0]] + examples):
            names = list(variants)
            for name in names[i % 4:] + names[:i % 4]:
                graph = name != "BM25+Milvus"
                start = time.perf_counter()
                result = variants[name].retrieve(graph_intent(query) if graph else "",
                                                 {"疾病": disease} if graph else {}, query=query)
                ms = round((time.perf_counter() - start)*1000, 2)
                if name != "Neo4j" and any(result.channel_status.get(k) != "ok" for k in ("bm25","milvus")):
                    raise RuntimeError((query, result.channel_status))
                if graph and result.channel_status["neo4j"] != "ok":
                    raise RuntimeError((query, result.channel_status))
                if i:
                    rank = next((j for j, item in enumerate(result.evidence[:5], 1)
                                 if relevant(item, disease, key)), None)
                    runs[name].append(dict(query=query, gold=[disease, key], rank=rank, ms=ms,
                                           channels=result.channel_status,
                                           top5=[e.source_id for e in result.evidence[:5]]))
            if i % 10 == 0:
                print("queries", i, flush=True)
        summary = {name: metrics(rows) for name, rows in runs.items()}
        print(summary, flush=True)
        out = Path(__file__).parent / "ablation_results.json"
        out.write_text(json.dumps(dict(summary=summary, embedding=settings.EMBEDDING_MODEL,
                                        reranker=settings.RERANK_MODEL, device=settings.RERANK_DEVICE,
                                        documents=len(chunks), runs=runs), ensure_ascii=False, indent=2), encoding="utf8")


if __name__ == "__main__":
    run()

