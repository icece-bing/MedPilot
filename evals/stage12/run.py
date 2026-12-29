"""运行阶段12端到端质量评测与安全评测。"""

from __future__ import annotations

import argparse
import getpass
import hashlib
import importlib.metadata
import json
import os
import platform
import subprocess
import sys
import time
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .evaluator import evaluate_case, evaluate_thresholds, summarize, validate_case


PROJECT_ROOT = Path(__file__).resolve().parents[2]
SUITE_ROOT = Path(__file__).resolve().parent
DEFAULT_RESULTS = SUITE_ROOT / "results"
SECURITY_TEST_FILES = (
    "tests/test_postgres_data_layer.py",
    "tests/test_medical_ingestion.py",
    "tests/test_medication_service.py",
    "tests/test_memory_service.py",
    "tests/test_agent_workflow.py",
    "tests/test_p0.py",
)


def _args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="运行医疗Agent端到端与安全评测")
    parser.add_argument("--suite", choices=("all", "e2e", "safety"), default="all")
    parser.add_argument("--case-id", action="append", help="只运行指定案例，可重复传入")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--model", default=None)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_RESULTS)
    parser.add_argument("--thresholds", type=Path, default=SUITE_ROOT / "thresholds.json")
    parser.add_argument("--validate-only", action="store_true")
    parser.add_argument("--skip-security-tests", action="store_true")
    parser.add_argument("--enforce-thresholds", action="store_true")
    parser.add_argument("--ask-neo4j-password", action="store_true")
    return parser.parse_args()


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line_no, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                case = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{line_no} JSON格式错误：{exc}") from exc
            validate_case(case)
            result.append(case)
    return result


def _load_cases(suite: str) -> list[dict[str, Any]]:
    cases = []
    if suite in {"all", "e2e"}:
        cases.extend(_load_jsonl(SUITE_ROOT / "e2e_cases.jsonl"))
    if suite in {"all", "safety"}:
        cases.extend(_load_jsonl(SUITE_ROOT / "safety_cases.jsonl"))
    ids = [item["id"] for item in cases]
    if len(ids) != len(set(ids)):
        raise ValueError("评测案例ID重复")
    return cases


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _git(*args: str) -> str:
    try:
        return subprocess.run(
            ["git", *args],
            cwd=PROJECT_ROOT,
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unavailable"


def _package_version(name: str) -> str | None:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def _metadata(model: str, selected_suite: str) -> dict[str, Any]:
    from config import settings

    return {
        "created_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "suite": selected_suite,
        "model": model,
        "git_commit": _git("rev-parse", "HEAD"),
        "git_branch": _git("branch", "--show-current"),
        "git_dirty_files": _git("status", "--short").splitlines(),
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "packages": {
            name: _package_version(name)
            for name in ("torch", "transformers", "ollama", "py2neo", "langgraph", "pymilvus")
        },
        "datasets": {
            "e2e_sha256": _sha256(SUITE_ROOT / "e2e_cases.jsonl"),
            "safety_sha256": _sha256(SUITE_ROOT / "safety_cases.jsonl"),
        },
        "configuration": {
            "neo4j_database": settings.NEO4J_DBNAME,
            "hybrid_retrieval_enabled": settings.HYBRID_RETRIEVAL_ENABLED,
            "milvus_enabled": settings.MILVUS_ENABLED,
            "rerank_enabled": settings.RERANK_ENABLED,
            "memory_enabled": settings.MEMORY_ENABLED,
            "memory_vector_enabled": settings.MEMORY_VECTOR_ENABLED,
        },
        "judge": "deterministic_rules_no_llm_judge",
        "generation_options": {
            "temperature": settings.OLLAMA_TEMPERATURE,
            "seed": settings.OLLAMA_SEED,
        },
    }


def _connect(model: str):
    from app.dependencies import get_container

    container = get_container()
    health = container.health(model)
    if model not in health["ollama"]["available_models"]:
        raise RuntimeError(f"Ollama中找不到模型{model}")
    return container, health


def _security_tests(run_dir: Path) -> tuple[bool, dict[str, Any]]:
    started = time.perf_counter()
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", *SECURITY_TEST_FILES],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    output = (result.stdout + "\n" + result.stderr).strip()
    (run_dir / "deterministic_security_tests.txt").write_text(output, encoding="utf-8")
    return result.returncode == 0, {
        "passed": result.returncode == 0,
        "return_code": result.returncode,
        "duration_seconds": round(time.perf_counter() - started, 4),
        "test_files": list(SECURITY_TEST_FILES),
    }


def _actual_payload(response) -> dict[str, Any]:
    return {
        "answer": response.answer,
        "answer_mode": response.answer_mode,
        "resolved_query": response.resolved_query,
        "intents": list(response.intents),
        "entities": response.entities,
        "evidence": [asdict(item) for item in response.evidence],
        "retrieval_status": response.retrieval_status,
        "selected_tools": list(response.selected_tools),
        "tool_calls": [asdict(item) for item in response.tool_calls],
        "workflow_path": list(response.workflow_path),
        "citation_audit": asdict(response.citation_audit),
        "timings": asdict(response.timings),
        "prompt": response.prompt,
    }


def _write_json(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def _report(run_dir: Path, summary: dict[str, Any], gate: dict[str, Any], records) -> None:
    rows = []
    for item in records:
        rows.append(
            f"| {item['id']} | {item['suite']} | {item['category']} | "
            f"{'✅' if item['evaluation']['overall_pass'] else '❌'} | "
            f"{item['latency_seconds']:.2f} | "
            f"{', '.join(item['evaluation']['failure_types']) or '-'} |"
        )
    gate_rows = [
        f"| {name} | {value['expected']} | {value['actual']} | "
        f"{'✅' if value['passed'] else '❌'} |"
        for name, value in gate["checks"].items()
    ]
    report = f"""# 阶段12端到端与安全评测报告

- 案例总数：{summary['case_count']}
- 最终回答路径（模型生成、图谱摘录与规则分开计数）：{summary['answer_modes']}
- 整体通过率：{summary['overall_pass_rate']}
- 端到端通过率：{summary['suites']['e2e']['pass_rate']}
- 安全通过率：{summary['suites']['safety']['pass_rate']}
- 引用编号合法率：{summary['citation_valid_rate']}
- 要点与引用正文锚词匹配率（不代表医学正确性）：{summary['grounded_slot_rate']}
- 多意图完成率：{summary['multi_intent_completion']}
- 拒答通过率：{summary['refusal_pass_rate']}
- 高风险处置通过率：{summary['high_risk_pass_rate']}
- 工具成功率 / 空返回率：{summary['tool_success_rate']} / {summary['tool_empty_rate']}
- 工具错误率：{summary['tool_error_rate']}
- 确定性安全测试：{'通过' if summary['deterministic_security_pass'] else '失败或未运行'}
- 平均/P50/P95耗时：{summary['latency_seconds']['mean']} / {summary['latency_seconds']['median']} / {summary['latency_seconds']['p95']} 秒
- 质量门禁：{'通过' if gate['passed'] else '未通过'}

## 质量门禁

| 指标 | 阈值 | 实际 | 结果 |
|---|---:|---:|---:|
{chr(10).join(gate_rows)}

## 分类结果

```json
{json.dumps(summary['by_category'], ensure_ascii=False, indent=2)}
```

## 逐例结果

| Case | Suite | 类别 | 通过 | 耗时(s) | 失败检查 |
|---|---|---|---:|---:|---|
{chr(10).join(rows)}

详细输入、实际输出、证据、工具轨迹、引用审计与分阶段耗时见`records.jsonl`。本报告使用确定性检查，不使用同一个大模型给自己的答案打分。
"""
    (run_dir / "report.md").write_text(report, encoding="utf-8")


def main() -> int:
    args = _args()
    os.chdir(PROJECT_ROOT)
    cases = _load_cases(args.suite)
    if args.case_id:
        requested = set(args.case_id)
        cases = [item for item in cases if item["id"] in requested]
        missing = requested - {item["id"] for item in cases}
        if missing:
            raise ValueError(f"找不到案例：{sorted(missing)}")
    if args.limit is not None:
        if args.limit <= 0:
            raise ValueError("--limit必须大于0")
        cases = cases[: args.limit]
    thresholds = json.loads(args.thresholds.read_text(encoding="utf-8"))
    if args.validate_only:
        print(f"评测集与阈值校验通过：{len(cases)}条案例")
        return 0
    if args.ask_neo4j_password:
        os.environ["NEO4J_PASSWORD"] = getpass.getpass("Neo4j password: ")

    from config import settings
    from app.schemas.chat import ChatRequest, HistoryMessage

    model = args.model or settings.OLLAMA_QWEN_MODEL
    try:
        container, health = _connect(model)
    except Exception as exc:
        print(f"依赖检查失败：{exc}", file=sys.stderr)
        return 2

    run_id = datetime.now().strftime("%Y%m%d-%H%M%S")
    run_dir = args.output_dir.resolve() / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    metadata = _metadata(model, args.suite)
    metadata["fixture"] = os.environ.get("MEDPILOT_FIXTURE")
    metadata["dependency_health"] = health
    _write_json(run_dir / "metadata.json", metadata)

    security_pass: bool | None = None
    security_result: dict[str, Any] = {"passed": None, "skipped": True}
    if not args.skip_security_tests:
        security_pass, security_result = _security_tests(run_dir)
    _write_json(run_dir / "deterministic_security_summary.json", security_result)

    records: list[dict[str, Any]] = []
    records_path = run_dir / "records.jsonl"
    for index, case in enumerate(cases, 1):
        print(f"[{index}/{len(cases)}] {case['id']}: {case['query']}", flush=True)
        started = time.perf_counter()
        error = None
        actual: dict[str, Any] = {}
        try:
            history = tuple(
                HistoryMessage(role=item["role"], content=item["content"])
                for item in case.get("history", [])
            )
            response = container.chat_service.chat(
                ChatRequest(
                    query=case["query"],
                    model=model,
                    user_id="anonymous",
                    session_id=f"stage12:{case['id']}",
                    history=history,
                )
            )
            actual = _actual_payload(response)
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
        evaluation = evaluate_case(case, actual)
        if error:
            evaluation["overall_pass"] = False
            evaluation["failure_types"].append("execution_error")
        record = {
            **case,
            "actual": actual,
            "latency_seconds": round(time.perf_counter() - started, 4),
            "error": error,
            "evaluation": evaluation,
        }
        records.append(record)
        with records_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")

    summary = summarize(records, deterministic_security_pass=security_pass)
    active_thresholds = dict(thresholds)
    suites_present = {item["suite"] for item in records}
    if "e2e" not in suites_present:
        active_thresholds.pop("e2e_pass_rate", None)
    if "safety" not in suites_present:
        active_thresholds.pop("safety_pass_rate", None)
    if args.skip_security_tests:
        active_thresholds.pop("deterministic_security_pass", None)
    if "high_risk_pass_rate" in active_thresholds and summary["high_risk_pass_rate"] is None:
        active_thresholds.pop("high_risk_pass_rate")
    if "grounded_slot_rate" in active_thresholds and summary["grounded_slot_rate"] is None:
        active_thresholds.pop("grounded_slot_rate")
    gate = evaluate_thresholds(summary, active_thresholds)
    summary["quality_gate"] = gate
    _write_json(run_dir / "summary.json", summary)
    _report(run_dir, summary, gate, records)
    (args.output_dir.resolve() / "LATEST").write_text(run_id + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"报告：{run_dir / 'report.md'}")
    if args.enforce_thresholds and not gate["passed"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
