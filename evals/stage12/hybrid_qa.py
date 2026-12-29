"""Run actual retrieval, reranking and generation in sequence on low-memory machines."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from dataclasses import asdict

# Must answer a specific question and cite a passage containing the expected term.
QUESTIONS = [
    ("肺炎", "肺炎中的炎症涉及肺部的哪些结构？", "肺泡 肺间质 终末气道"),
    ("感冒", "普通感冒在传统医学中还有什么称呼？", "伤风"),
    ("冠心病", "冠心病的全称是什么？", "冠状动脉粥样硬化性心脏病"),
    ("甲亢", "甲亢的中文全称是什么？", "甲状腺功能亢进"),
    ("乙肝", "乙肝的致病病毒英文缩写是什么？", "HBV"),
    ("骨质疏松", "骨质疏松会使哪类损伤的风险增加？", "骨折"),
    ("白内障", "白内障涉及眼内哪个结构的混浊？", "晶状体"),
    ("肺结核", "导致肺结核的病原体叫什么？", "结核分枝杆菌"),
    ("脑梗死", "脑梗死是哪一类卒中的总称？", "缺血性卒中"),
    ("痛风", "痛风和哪种物质的产生过多或排泄不良有关？", "尿酸"),
]


def retrieve(out):
    from app.infrastructure.neo4j import create_neo4j_graph
    from app.infrastructure.ollama_client import OllamaClient
    from app.repositories.knowledge_graph import Neo4jKnowledgeGraphRepository
    from app.services.intent_service import IntentService
    from app.services.retrieval_service import RetrievalService
    from config import settings
    from .ablation import isolated_retrievers
    from .fixture import DISEASES

    graph = Neo4jKnowledgeGraphRepository(create_neo4j_graph())
    intents = IntentService(OllamaClient(settings.OLLAMA_TEMPERATURE, settings.OLLAMA_SEED))
    rows = []
    with isolated_retrievers() as (bm, dense, _):
        retriever = RetrievalService(graph, bm25_retriever=bm, vector_retriever=dense,
                                     vector_required=True, top_k=settings.RERANK_CANDIDATE_K)
        for name, query, keywords in QUESTIONS:
            # This retrieval/generation slice uses only explicit literal disease mentions.
            matches = [d for d in DISEASES if d in query]
            if matches != [name]:
                raise ValueError(f"Ambiguous benchmark question: {query}")
            query += "请用一句话回答并在句末标注证据编号。"
            intent = intents.recognize(query, settings.OLLAMA_QWEN_MODEL)
            result = retriever.retrieve(intent.raw_output, {"疾病": matches[0]}, query=query)
            rows.append(dict(query=query, name=name, terms=keywords.split(),
                             candidates=[asdict(e) for e in result.evidence],
                             entities=result.entities, intents=result.intents,
                             channels=result.channel_status))
            print("Retrieved", name, result.channel_status, flush=True)
    out.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf8")


def rank(out):
    from app.schemas.retrieval import RetrievalCandidate
    from app.services.reranker import CrossEncoderReranker
    from config import settings

    rows = json.loads(out.read_text(encoding="utf8"))
    reranker = CrossEncoderReranker(settings.RERANK_MODEL, device=settings.RERANK_DEVICE, batch_size=2)
    for row in rows:
        fused = [RetrievalCandidate(e["source_id"], e["content"], e["source_type"], e["score"], e["metadata"])
                 for e in row.pop("candidates")]
        ranked = reranker.rerank(row["query"], fused, 5)
        row["channels"]["rerank"] = "ok" if ranked else "empty"
        row["ranked"] = [asdict(c) for c in ranked]
        print("Ranked", row["name"], len(ranked), flush=True)
    out.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf8")


def generate(out):
    from app.infrastructure.ollama_client import OllamaClient
    from app.schemas.chat import Evidence
    from app.services.answer_policy_service import AnswerPolicyService
    from app.services.citation_service import CitationService
    from app.services.llm_service import LLMService
    from app.services.prompt_service import PromptService
    from app.services.retrieval_service import RetrievalResult
    from config import settings
    from .evaluator import evaluate_case

    rows = json.loads(out.read_text(encoding="utf8"))
    llm = LLMService(OllamaClient(settings.OLLAMA_TEMPERATURE, settings.OLLAMA_SEED))
    for row in rows:
        candidates = tuple(Evidence(c["content"], c["source_type"], c["candidate_id"], c["score"], c["metadata"])
                           for c in row.pop("ranked"))
        result = RetrievalResult("", tuple(row["intents"]), row["entities"], bool(candidates),
                                 candidates, row["channels"])
        prompt, evidence = PromptService().build(row["query"], result)
        fixed = AnswerPolicyService.fixed_answer(row["channels"].get("policy", ""), row["query"], evidence)
        answer = fixed or llm.generate(settings.OLLAMA_QWEN_MODEL, prompt)
        answer = AnswerPolicyService.normalize(answer, evidence)
        audit = CitationService.audit(answer, evidence)
        actual = dict(answer=answer, citation_audit=asdict(audit), evidence=[asdict(e) for e in evidence],
                      tool_calls=[])
        expected = dict(evidence="required",
                        citation_valid=True, grounded_slots=[dict(pattern="", terms=row["terms"])])
        checks = evaluate_case({"expected": expected}, actual)["checks"]
        checks["model_generated"] = fixed is None
        checks["retrieval"] = all(row["channels"].get(k) == "ok" for k in ("neo4j","bm25","milvus","rerank"))
        checks["on_topic_reference"] = any(
            e.citation_id in audit.cited_ids and row["name"] in e.content
            and any(t in e.content and t in answer for t in row["terms"]) for e in evidence)
        row.update(answer=answer, checks=checks, passed=all(checks.values()),
                   citations=[asdict(e) for e in evidence if e.citation_id in audit.cited_ids])
        print(row["name"], row["passed"], [k for k,v in checks.items() if not v], flush=True)
    summary = dict(model=settings.OLLAMA_QWEN_MODEL, device=settings.RERANK_DEVICE, execution="staged_literal_entity",
                   passed=sum(r["passed"] for r in rows), total=len(rows), records=rows)
    Path(__file__).with_name("hybrid_qa_results.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf8")


def run():
    env = dict(os.environ, HYBRID_RETRIEVAL_ENABLED="false", MILVUS_ENABLED="false", RERANK_ENABLED="false")
    with tempfile.TemporaryDirectory(prefix="mpeval-", dir=".") as tmp:
        path = str(Path(tmp).resolve() / "stages.json")
        for step in ("retrieve", "rank", "generate"):
            cmd = [sys.executable, "-B", "-m"]
            if step == "retrieve":
                cmd.append("evals.stage12.fixture")
            subprocess.run([*cmd, "evals.stage12.hybrid_qa", step, path], env=env, check=True)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        run()
    else:
        {"retrieve": retrieve, "rank": rank, "generate": generate}[sys.argv[1]](Path(sys.argv[2]))
