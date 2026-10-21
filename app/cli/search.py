"""Milvus集合和文档向量同步命令。"""

from __future__ import annotations

import argparse
import json
from typing import Sequence

import ollama

from app.infrastructure.embedding_client import OllamaEmbeddingClient
from app.infrastructure.milvus_store import MilvusVectorStore
from app.repositories.document_search import PostgresDocumentSearchRepository
from app.services.vector_index_service import VectorIndexService
from config import settings


def components():
    repository = PostgresDocumentSearchRepository(settings.DATABASE_URL)
    store = MilvusVectorStore(
        settings.MILVUS_URI,
        settings.MILVUS_TOKEN,
        settings.MILVUS_COLLECTION,
        settings.EMBEDDING_DIMENSION,
    )
    embedder = OllamaEmbeddingClient(settings.EMBEDDING_MODEL, settings.EMBEDDING_DIMENSION)
    return store, VectorIndexService(repository, embedder, store, settings.EMBEDDING_MODEL)


def check(_: argparse.Namespace) -> int:
    store, _ = components()
    models = [item["name"] for item in ollama.list().get("models", [])]
    result = {
        "milvus": store.health(),
        "embedding_model": settings.EMBEDDING_MODEL,
        "embedding_model_available": any(
            name == settings.EMBEDDING_MODEL or name.startswith(settings.EMBEDDING_MODEL + ":")
            for name in models
        ),
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["milvus"]["status"] == "ok" and result["embedding_model_available"] else 1


def bootstrap(_: argparse.Namespace) -> int:
    store, _ = components()
    store.ensure_collection()
    print(f"Milvus集合已就绪：{settings.MILVUS_COLLECTION}")
    return 0


def sync(args: argparse.Namespace) -> int:
    _, service = components()
    total_indexed = 0
    while True:
        result = service.sync_pending(args.limit)
        print(json.dumps(result.__dict__, ensure_ascii=False))
        total_indexed += result.indexed
        if result.failed or not args.all or result.selected == 0:
            break
    print(f"向量同步完成，本次写入 {total_indexed} 个文本块。")
    return 0 if not result.failed else 1


def rebuild(args: argparse.Namespace) -> int:
    if not args.yes:
        raise ValueError("重建会删除当前Milvus集合，请确认后添加 --yes")
    _, service = components()
    reset = service.rebuild()
    print(f"已删除向量集合，并把 {reset} 个文本块重置为pending。")
    print("下一步：python -m app.cli.search bootstrap && python -m app.cli.search sync --all")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="混合检索与Milvus向量索引管理")
    subparsers = parser.add_subparsers(dest="command", required=True)
    check_parser = subparsers.add_parser("check", help="检查Milvus和Embedding模型")
    check_parser.set_defaults(handler=check)
    bootstrap_parser = subparsers.add_parser("bootstrap", help="创建Milvus集合")
    bootstrap_parser.set_defaults(handler=bootstrap)
    sync_parser = subparsers.add_parser("sync", help="同步待处理文本块")
    sync_parser.add_argument("--limit", type=int, default=100)
    sync_parser.add_argument("--all", action="store_true", help="循环处理直到没有待同步文本块")
    sync_parser.set_defaults(handler=sync)
    rebuild_parser = subparsers.add_parser("rebuild", help="删除集合并重置全部向量状态")
    rebuild_parser.add_argument("--yes", action="store_true")
    rebuild_parser.set_defaults(handler=rebuild)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.handler(args))


if __name__ == "__main__":
    raise SystemExit(main())
