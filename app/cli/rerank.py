"""Rerank模型下载与本地推理检查。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Sequence

from app.schemas.retrieval import RetrievalCandidate
from app.services.reranker import CrossEncoderReranker
from config import settings


def download(args: argparse.Namespace) -> int:
    target = Path(args.local_dir)
    target.parent.mkdir(parents=True, exist_ok=True)
    if args.source == "modelscope":
        from modelscope import snapshot_download

        snapshot_download(
            args.repo,
            local_dir=str(target),
            ignore_patterns=["onnx/*", "pytorch_model.bin"],
        )
    else:
        from huggingface_hub import snapshot_download

        snapshot_download(repo_id=args.repo, local_dir=str(target))
    print(f"Rerank模型已下载到：{target.resolve()}")
    return 0


def check(_: argparse.Namespace) -> int:
    reranker = CrossEncoderReranker(
        settings.RERANK_MODEL,
        device=settings.RERANK_DEVICE,
        batch_size=settings.RERANK_BATCH_SIZE,
        max_length=settings.RERANK_MAX_LENGTH,
    )
    candidates = [
        RetrievalCandidate("1", "糖尿病患者需要监测血糖。", "smoke", 0.0),
        RetrievalCandidate("2", "高血压患者应定期监测血压。", "smoke", 0.0),
    ]
    result = reranker.rerank("高血压需要监测什么", candidates, 2)
    print(
        json.dumps(
            {
                "model": settings.RERANK_MODEL,
                "device": settings.RERANK_DEVICE,
                "ranking": [
                    {"candidate_id": item.candidate_id, "score": item.score}
                    for item in result
                ],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0 if result and result[0].candidate_id == "2" else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="下载和检查Cross-Encoder Rerank模型")
    subparsers = parser.add_subparsers(dest="command", required=True)
    download_parser = subparsers.add_parser("download", help="从Hugging Face下载模型")
    download_parser.add_argument("--repo", default="BAAI/bge-reranker-base")
    download_parser.add_argument("--local-dir", default="model/bge-reranker-base")
    download_parser.add_argument(
        "--source",
        choices=("modelscope", "huggingface"),
        default="modelscope",
        help="模型下载源，国内环境默认使用ModelScope",
    )
    download_parser.set_defaults(handler=download)
    check_parser = subparsers.add_parser("check", help="运行一次真实重排检查")
    check_parser.set_defaults(handler=check)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.handler(args))


if __name__ == "__main__":
    raise SystemExit(main())
