"""Run and record the original medical KG-RAG pipeline as a baseline.

This runner deliberately calls the same functions used by ``webui.py``.  It does
not improve retrieval or prompts.  Its purpose is to make later changes
comparable by recording inputs, intermediate results, evidence, outputs and
latency in JSONL plus a small Markdown report.
"""

from __future__ import annotations

import argparse
import getpass
import hashlib
import importlib.metadata
import json
import os
import platform
import random
import statistics
import subprocess
import sys
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CASES = Path(__file__).with_name("cases.jsonl")
DEFAULT_RESULTS_DIR = Path(__file__).with_name("results")
EMPTY_EVIDENCE_MARKERS = ("图谱中无信息", "知识库异常", "查找失败")


@dataclass
class StageTiming:
    intent_seconds: float = 0.0
    retrieval_seconds: float = 0.0
    answer_seconds: float = 0.0
    total_seconds: float = 0.0


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="运行原始医疗 KG-RAG 基线评测")
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_RESULTS_DIR)
    parser.add_argument("--model", default=None, help="Ollama 模型名；默认读取项目配置")
    parser.add_argument("--case-id", action="append", help="只运行指定 case，可重复传入")
    parser.add_argument("--limit", type=int, default=None, help="只运行前 N 条")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--skip-answer", action="store_true", help="跳过最终答案生成，只测意图/实体/检索")
    parser.add_argument("--validate-only", action="store_true", help="只校验 cases.jsonl 格式")
    parser.add_argument(
        "--ask-neo4j-password",
        action="store_true",
        help="运行前安全输入 Neo4j 密码，并写入当前进程环境变量",
    )
    return parser.parse_args()


def _read_cases(path: Path) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    seen: set[str] = set()
    with path.open("r", encoding="utf-8") as handle:
        for line_no, raw in enumerate(handle, 1):
            raw = raw.strip()
            if not raw:
                continue
            try:
                case = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{line_no} 不是合法 JSON: {exc}") from exc
            for field in ("id", "category", "query", "expected_entities", "expected_intents", "expect_evidence"):
                if field not in case:
                    raise ValueError(f"{path}:{line_no} 缺少字段 {field}")
            if case["id"] in seen:
                raise ValueError(f"重复 case id: {case['id']}")
            if not isinstance(case["expected_entities"], dict):
                raise ValueError(f"{case['id']}: expected_entities 必须是对象")
            if not isinstance(case["expected_intents"], list):
                raise ValueError(f"{case['id']}: expected_intents 必须是数组")
            seen.add(case["id"])
            cases.append(case)
    if not cases:
        raise ValueError(f"测试集为空: {path}")
    return cases


def _run_git(*args: str) -> str:
    try:
        result = subprocess.run(
            ["git", *args], cwd=PROJECT_ROOT, check=True,
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        return result.stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unavailable"


def _sha256(path: Path) -> str | None:
    if not path.exists() or not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _package_version(name: str) -> str | None:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def _metadata(model_name: str, seed: int, cases_path: Path) -> dict[str, Any]:
    from config import settings

    checkpoint = PROJECT_ROOT / settings.MODEL_DIR / f"{settings.NER_CHECKPOINT}.pt"
    tag_map = PROJECT_ROOT / settings.TMP_DIR / "tag2idx.npy"
    return {
        "created_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "git_commit": _run_git("rev-parse", "HEAD"),
        "git_branch": _run_git("branch", "--show-current"),
        "git_dirty_files": _run_git("status", "--short").splitlines(),
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "packages": {
            name: _package_version(name)
            for name in ("torch", "transformers", "ollama", "py2neo", "streamlit", "scikit-learn")
        },
        "ollama_model": model_name,
        "neo4j": {"url": settings.NEO4J_URL, "database": settings.NEO4J_DBNAME},
        "ner": {
            "model_path": settings.NER_MODEL_NAME,
            "checkpoint": str(checkpoint.relative_to(PROJECT_ROOT)) if checkpoint.exists() else str(checkpoint),
            "checkpoint_size": checkpoint.stat().st_size if checkpoint.exists() else None,
            "checkpoint_sha256": _sha256(checkpoint),
            "tag_map_sha256": _sha256(tag_map),
        },
        "cases_file": str(cases_path.resolve()),
        "cases_sha256": _sha256(cases_path),
        "python_random_seed": seed,
        "ollama_generation_options": "与当前 WebUI 一致，未显式固定 temperature/seed",
    }


def _has_useful_evidence(evidence: Iterable[str]) -> bool:
    for item in evidence:
        normalized = item.strip()
        if normalized and not any(marker in normalized for marker in EMPTY_EVIDENCE_MARKERS):
            return True
    return False


def _metric(expected: set[str], actual: set[str]) -> dict[str, Any]:
    correct = expected & actual
    precision = len(correct) / len(actual) if actual else float(not expected)
    recall = len(correct) / len(expected) if expected else float(not actual)
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {
        "exact": expected == actual,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "missing": sorted(expected - actual),
        "unexpected": sorted(actual - expected),
    }


def _evaluate_case(case: dict[str, Any], entities: dict[str, str], intents: list[str], evidence: list[str], answer: str | None) -> dict[str, Any]:
    expected_entities = {f"{key}={value}" for key, value in case["expected_entities"].items()}
    actual_entities = {f"{key}={value}" for key, value in entities.items()}
    entity_metric = _metric(expected_entities, actual_entities)
    intent_metric = _metric(set(case["expected_intents"]), set(intents))
    useful_evidence = _has_useful_evidence(evidence)
    evidence_pass = useful_evidence == bool(case["expect_evidence"])
    answer_checks = case.get("answer_should_contain_any", [])
    answer_pass: bool | None = None
    if answer is not None:
        answer_pass = bool(answer.strip())
        if answer_checks:
            answer_pass = answer_pass and any(text in answer for text in answer_checks)
    component_passes = [entity_metric["exact"], intent_metric["exact"], evidence_pass]
    if answer_pass is not None:
        component_passes.append(answer_pass)
    failure_types: list[str] = []
    if not entity_metric["exact"]:
        failure_types.append("entity_mismatch")
    if not intent_metric["exact"]:
        failure_types.append("intent_mismatch")
    if not evidence_pass:
        failure_types.append("evidence_mismatch")
    if answer_pass is False:
        failure_types.append("answer_mismatch")
    return {
        "entity": entity_metric,
        "intent": intent_metric,
        "evidence_pass": evidence_pass,
        "useful_evidence": useful_evidence,
        "answer_pass": answer_pass,
        "overall_pass": all(component_passes),
        "failure_types": failure_types,
    }


def _connect_dependencies(model_name: str):
    try:
        from app.dependencies import get_container

        container = get_container()
        health = container.health(model_name)
        available = health["ollama"]["available_models"]
        if model_name not in available:
            raise RuntimeError(f"Ollama 中找不到模型 {model_name}；当前模型: {available}")
    except Exception as exc:
        message = str(exc)
        if "Unauthorized" in message or "Invalid username or password" in message:
            raise RuntimeError(
                "Neo4j 用户名或密码错误。请使用 --ask-neo4j-password 安全输入密码，"
                "或设置 NEO4J_PASSWORD 环境变量。"
            ) from exc
        raise RuntimeError(f"后端依赖健康检查失败: {message}") from exc
    return container, health["neo4j"]


def _write_json(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def _write_report(run_dir: Path, metadata: dict[str, Any], records: list[dict[str, Any]], graph_counts: dict[str, int]) -> dict[str, Any]:
    passed = sum(record["evaluation"]["overall_pass"] for record in records)
    entity_exact = sum(record["evaluation"]["entity"]["exact"] for record in records)
    intent_exact = sum(record["evaluation"]["intent"]["exact"] for record in records)
    evidence_passed = sum(record["evaluation"]["evidence_pass"] for record in records)
    latencies = [record["timing"]["total_seconds"] for record in records]
    ordered_latencies = sorted(latencies)
    p95_index = max(0, int((len(ordered_latencies) - 1) * 0.95)) if ordered_latencies else 0
    failure_counts: dict[str, int] = {}
    for record in records:
        for failure_type in record["evaluation"]["failure_types"]:
            failure_counts[failure_type] = failure_counts.get(failure_type, 0) + 1
    known_gaps = [record["id"] for record in records if record.get("known_gap") and not record["evaluation"]["overall_pass"]]
    case_count = len(records)
    by_category: dict[str, dict[str, Any]] = {}
    for record in records:
        category = record["category"]
        bucket = by_category.setdefault(category, {"case_count": 0, "pass_count": 0})
        bucket["case_count"] += 1
        bucket["pass_count"] += int(record["evaluation"]["overall_pass"])
    for bucket in by_category.values():
        bucket["pass_rate"] = round(bucket["pass_count"] / bucket["case_count"], 4)
    summary = {
        "run_id": run_dir.name,
        "case_count": case_count,
        "overall_pass_count": passed,
        "overall_pass_rate": round(passed / case_count, 4) if records else 0.0,
        "entity_exact_count": entity_exact,
        "entity_exact_rate": round(entity_exact / case_count, 4) if records else 0.0,
        "intent_exact_count": intent_exact,
        "intent_exact_rate": round(intent_exact / case_count, 4) if records else 0.0,
        "evidence_expectation_pass_count": evidence_passed,
        "evidence_expectation_pass_rate": round(evidence_passed / case_count, 4) if records else 0.0,
        "latency_seconds": {
            "mean": round(statistics.mean(latencies), 4) if latencies else 0.0,
            "median": round(statistics.median(latencies), 4) if latencies else 0.0,
            "p95": round(ordered_latencies[p95_index], 4) if ordered_latencies else 0.0,
            "max": round(max(latencies), 4) if latencies else 0.0,
        },
        "mean_stage_latency_seconds": {
            stage: round(statistics.mean(record["timing"][stage] for record in records), 4)
            for stage in ("intent_seconds", "retrieval_seconds", "answer_seconds")
        } if records else {},
        "graph_counts": graph_counts,
        "failure_type_counts": failure_counts,
        "known_gaps_exposed": known_gaps,
        "by_category": by_category,
    }
    _write_json(run_dir / "summary.json", summary)

    rows = []
    for record in records:
        evaluation = record["evaluation"]
        rows.append(
            "| {id} | {category} | {entity} | {intent} | {evidence} | {overall} | {latency:.2f} |".format(
                id=record["id"], category=record["category"],
                entity="✅" if evaluation["entity"]["exact"] else "❌",
                intent="✅" if evaluation["intent"]["exact"] else "❌",
                evidence="✅" if evaluation["evidence_pass"] else "❌",
                overall="✅" if evaluation["overall_pass"] else "❌",
                latency=record["timing"]["total_seconds"],
            )
        )
    report = f"""# KG-RAG 基线报告

- Run ID：`{run_dir.name}`
- Git：`{metadata['git_commit'][:12]}`（工作区修改文件数：{len(metadata['git_dirty_files'])}）
- Ollama：`{metadata['ollama_model']}`
- Neo4j：{graph_counts['nodes']} 个节点，{graph_counts['relationships']} 条关系
- 案例：{case_count} 条；整体通过 {passed}/{case_count}（{summary['overall_pass_rate']:.2%}）
- 实体完全匹配：{entity_exact}/{case_count}（{summary['entity_exact_rate']:.2%}）
- 意图完全匹配：{intent_exact}/{case_count}（{summary['intent_exact_rate']:.2%}）
- 证据预期匹配：{evidence_passed}/{case_count}（{summary['evidence_expectation_pass_rate']:.2%}）
- 平均/中位/P95/最大耗时：{summary['latency_seconds']['mean']} / {summary['latency_seconds']['median']} / {summary['latency_seconds']['p95']} / {summary['latency_seconds']['max']} 秒
- 平均分阶段耗时（意图/检索/回答）：{summary['mean_stage_latency_seconds']['intent_seconds']} / {summary['mean_stage_latency_seconds']['retrieval_seconds']} / {summary['mean_stage_latency_seconds']['answer_seconds']} 秒
- 失败类型统计：`{json.dumps(failure_counts, ensure_ascii=False)}`

## 逐例结果

| Case | 类别 | 实体 | 意图 | 证据 | 整体 | 耗时(s) |
|---|---|---:|---:|---:|---:|---:|
{chr(10).join(rows)}

## 已暴露的已知缺口

{chr(10).join(f'- `{item}`' for item in known_gaps) if known_gaps else '- 本次没有命中标记为 known_gap 的失败案例。'}

详细的原始意图输出、实体、图谱证据、prompt、答案和分阶段耗时见 `records.jsonl`。
"""
    (run_dir / "report.md").write_text(report, encoding="utf-8")
    return summary


def main() -> int:
    args = _parse_args()
    os.chdir(PROJECT_ROOT)
    cases_path = args.cases.resolve()
    cases = _read_cases(cases_path)
    if args.case_id:
        wanted = set(args.case_id)
        cases = [case for case in cases if case["id"] in wanted]
        missing = wanted - {case["id"] for case in cases}
        if missing:
            raise ValueError(f"找不到 case: {sorted(missing)}")
    if args.limit is not None:
        if args.limit <= 0:
            raise ValueError("--limit 必须大于 0")
        cases = cases[: args.limit]
    if args.validate_only:
        print(f"cases 校验通过，共 {len(cases)} 条: {cases_path}")
        return 0

    if args.ask_neo4j_password:
        os.environ["NEO4J_PASSWORD"] = getpass.getpass("Neo4j password: ")

    # Import application modules only after optional environment overrides.
    from config import settings
    from app.schemas.chat import ChatRequest, HistoryMessage

    model_name = args.model or settings.OLLAMA_QWEN_MODEL
    random.seed(args.seed)
    try:
        print("加载后端依赖和 NER 模型...")
        container, graph_counts = _connect_dependencies(model_name)
    except RuntimeError as exc:
        print(f"启动检查失败：{exc}", file=sys.stderr)
        return 2
    metadata = _metadata(model_name, args.seed, cases_path)
    metadata["graph_counts"] = graph_counts

    chat_service = container.chat_service

    run_id = datetime.now().strftime("%Y%m%d-%H%M%S")
    run_dir = args.output_dir.resolve() / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    _write_json(run_dir / "metadata.json", metadata)

    records: list[dict[str, Any]] = []
    records_path = run_dir / "records.jsonl"
    for index, case in enumerate(cases, 1):
        print(f"[{index}/{len(cases)}] {case['id']}: {case['query']}", flush=True)
        history = tuple(
            HistoryMessage(role=item["role"], content=item["content"])
            for item in case.get("history", [])
        )
        prepared = chat_service.prepare(
            ChatRequest(
                query=case["query"],
                model=model_name,
                user_id="baseline-user",
                session_id=case.get("conversation_id", case["id"]),
                history=history,
            )
        )
        raw_intent = prepared.raw_intent
        intents = list(prepared.intents)
        entities = prepared.entities
        evidence = [item.content for item in prepared.evidence]
        prompt = prepared.prompt

        answer: str | None = None
        answer_seconds = 0.0
        total_seconds = prepared.timings.total_seconds
        if not args.skip_answer:
            response = chat_service.generate_answer(prepared)
            answer = response.answer
            answer_seconds = response.timings.answer_seconds
            total_seconds = response.timings.total_seconds
        timing = StageTiming(
            intent_seconds=prepared.timings.intent_seconds,
            retrieval_seconds=prepared.timings.retrieval_seconds,
            answer_seconds=round(answer_seconds, 4),
            total_seconds=round(total_seconds, 4),
        )
        record = {
            **case,
            "actual": {
                "raw_intent": raw_intent,
                "intents": intents,
                "entities": entities,
                "evidence": evidence,
                "prompt": prompt,
                "answer": answer,
            },
            "timing": asdict(timing),
        }
        record["evaluation"] = _evaluate_case(case, entities, intents, evidence, answer)
        records.append(record)
        with records_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")

    summary = _write_report(run_dir, metadata, records, graph_counts)
    (args.output_dir.resolve() / "LATEST").write_text(run_id + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"报告: {run_dir / 'report.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
