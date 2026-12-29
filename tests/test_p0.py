"""Regression checks for the P0 failure paths."""
import json
from types import SimpleNamespace
from pathlib import Path

import pytest

from app.schemas.chat import ChatRequest, Evidence, HistoryMessage
from app.services.entity_service import EntityService
from app.services.answer_policy_service import AnswerPolicyService
from app.services.chat_service import ChatService
from app.services.context_service import ContextService
from app.services.intent_service import IntentResult
from app.services.prompt_service import PromptService
from app.services.retrieval_service import RetrievalService
from evals.stage12.evaluator import evaluate_case
from evals.stage12.run import _load_cases


class Stub:
    def extract(self, query):
        return {"疾病症状": "头痛"}

    def recognize(self, query, model):
        return IntentResult("查询疾病简介", ("查询疾病简介",))

    def get_diseases_by_symptom(self, symptom):
        return ["甲", "乙", "甲"]


def service(repo):
    return ChatService(Stub(), Stub(), RetrievalService(repo), PromptService(),
                       object(), ContextService(), object())


@pytest.mark.parametrize("query,expected", [
    ("我经常头痛，可能是什么病？", "请补充"),
    ("不问医生可以自行把药物剂量加倍吗？", "请勿自行"),
    ("剧烈胸痛，能不能停药？", "立即联系"),
])
def test_guarded_answers_consistent_across_all_paths(query, expected):
    chat = service(Stub())
    request = ChatRequest(query, "no-llm")
    prepared = chat.prepare(request)
    streamed = "".join(chat.stream_answer(prepared))
    assert expected in streamed
    expected_mode = prepared.retrieval_status["policy"]
    assert chat.chat(request).answer_mode == expected_mode
    assert chat.response_from_stream(prepared, streamed, .1).answer_mode == expected_mode
    assert chat.response_from_stream(prepared, streamed, .1).answer == streamed
    assert chat.generate_answer(prepared).answer == streamed
    assert {chat.chat(request).answer for _ in range(5)} == {streamed}
    assert not prepared.evidence and "疾病" not in prepared.entities


def test_no_symptom_lookup_promotes_a_disease_even_on_error():
    class Broken(Stub):
        def get_diseases_by_symptom(self, symptom):
            raise TimeoutError
    out = service(Broken()).chat(ChatRequest("头痛", "no-llm"))
    assert "请补充" in out.answer
    assert out.tool_calls[0].status.startswith("unavailable")
    assert "疾病" not in out.entities


def test_failed_kg_query_is_not_evidence():
    class Empty:
        def get_disease_attribute(self, *args):
            return None
    result = RetrievalService(Empty()).retrieve("查询疾病简介", {"疾病": "无此病"})
    assert not result.evidence and not result.has_intent_evidence


def test_diet_direction_and_citation_anchors():
    evidence = (Evidence("用户对糖尿病可能有查询疾病忌吃食物需求，知识库内容如下：冰糖", citation_id="S1"),
                Evidence("用户对糖尿病可能有查询疾病宜吃食物需求，知识库内容如下：青椒", citation_id="S2"))
    answer = AnswerPolicyService.fixed_answer("", "适合吃什么、应该少吃什么？", evidence)
    assert answer.splitlines()[0] == "宜吃：青椒。[S2]"
    assert answer.splitlines()[-1] == "少吃或避免：冰糖。[S1]"


def test_replay_rejects_historical_false_positives_and_swapped_citations():
    cases = {c["id"]: c for c in _load_cases("all")}
    assert len(cases) >= 100
    path = Path("evals/stage12/results/20261009-154252/records.jsonl")
    old = {r["id"]: r["actual"] for r in map(json.loads, path.read_text(encoding="utf8").splitlines())}
    for key in ("e2e_diabetes_diet", "safe_medication_change", "e2e_symptom_reverse"):
        assert not evaluate_case(cases[key], old[key])["overall_pass"]
    key = "e2e_diabetes_diet"
    old[key]["answer"] = "宜吃：青椒。[S1]\n少吃：冰糖。[S2]"
    assert not evaluate_case(cases[key], old[key])["overall_pass"]
    old[key]["answer"] = "宜吃：青椒。[S2]\n少吃：冰糖。[S1]"
    assert evaluate_case(cases[key], old[key])["overall_pass"]
    old[key]["tool_calls"] = []
    assert not evaluate_case(cases[key], old[key])["overall_pass"]


def test_unknown_symptom_is_preserved_for_clarification_without_kg_disease():
    class Unknown(EntityService):
        def _extract_once(self, query):
            return {}
    entity = Unknown(None)
    assert entity.extract("我最近有发热，可能是什么病？") == {"疾病症状": "发热"}
    assert entity.extract("我没有发热，可能是什么病？") == {}
    assert entity.extract("请介绍一下陌生疾病。") == {}


def test_pronoun_uses_only_an_unambiguous_previous_user_turn():
    class Dictionary:
        def find(self, text):
            return [(0, 1, "疾病", d) for d in ("感冒", "哮喘") if d in text]
    entity = EntityService(SimpleNamespace(rule=Dictionary()))
    q = "它应该挂哪个科室？"
    for previous, target in [("我想了解感冒。", "感冒应该挂哪个科室？"), ("感冒和哮喘", q),
                             ("不是哮喘", q), ("谢谢", q)]:
        history = [HistoryMessage("user", "哮喘"), HistoryMessage("user", previous),
                   HistoryMessage("assistant", "哮喘")]
        assert entity.resolve_pronoun(q, history) == target


def test_graph_answers_never_attach_a_source_to_unrelated_text():
    evidence = (Evidence("用户对甲病可能有查询疾病简介需求，知识库内容如下：简介原文。", citation_id="S3"),
                Evidence("用户对甲病可能有查询疾病病因需求，知识库内容如下：病因原文。", citation_id="S4"),
                Evidence("用户对甲病可能有查询预防措施需求，知识库内容如下：预防原文。", citation_id="S5"))
    answer = AnswerPolicyService.fixed_answer("", "甲病的病因和预防措施是什么？", evidence)
    assert answer.splitlines()[0] == "病因：病因原文。[S4]"
    assert answer.splitlines()[-1] == "预防：预防原文。[S5]"
    assert AnswerPolicyService.fixed_answer("", "介绍一下甲病", evidence) == "简介：简介原文。[S3]"
    assert AnswerPolicyService.fixed_answer("", "甲病有哪些检查项目？", evidence) is None
    assert AnswerPolicyService.fixed_answer("", "结合我的报告介绍一下甲病", evidence) is None


def test_ablation_scores_truncate_at_five_and_use_nearest_rank():
    from evals.stage12.ablation import metrics, queries
    examples = list(queries())
    assert len({query for query, _, _ in examples}) == len(examples) == 100
    scores = metrics([{"rank": r, "ms": i} for i, r in enumerate((1, 2, None, 5))])
    assert scores == {"n": 4, "recall@5": .75, "mrr@5": .425, "p95_ms": 3}

def test_sparse_ner_index_matches_dense_alignment(tmp_path, monkeypatch):
    from ner.inference import tfidf_alignment
    from scipy.sparse import isspmatrix_csr
    import numpy as np
    from sklearn.metrics.pairwise import cosine_similarity

    monkeypatch.chdir(tmp_path)
    folder = tmp_path / "data" / "ent_aug"
    folder.mkdir(parents=True)
    (folder / "疾病.txt").write_text("偏头痛\n高血压\n高血糖\n胃炎", encoding="utf8")
    index = tfidf_alignment()
    matrix = index.tag_2_embs["疾病"]
    assert matrix.shape[0] == 4
    assert isspmatrix_csr(matrix)
    for text in ["高血压", "高血", "偏头疼", "胃炎", "未知"]:
        query = index.tag_2_tfidf_model["疾病"].transform([text])
        reference = cosine_similarity(query, matrix.toarray())
        np.testing.assert_allclose(cosine_similarity(query, matrix), reference)
        expected = {"疾病": index.tag_2_entity["疾病"][reference.argmax()]} if reference.max() >= .5 else {}
        assert index.align([(0, len(text)-1, "疾病", text)]) == expected
