"""Milvus向量集合的创建、写入和检索适配器。"""

from __future__ import annotations

from typing import Sequence

from app.core.exceptions import ExternalServiceError
from app.repositories.document_search import SearchableChunk
from app.schemas.retrieval import VectorHit


class MilvusVectorStore:
    def __init__(
        self,
        uri: str,
        token: str,
        collection_name: str,
        dimension: int,
    ) -> None:
        self.uri = uri
        self.token = token
        self.collection_name = collection_name
        self.dimension = dimension
        self._cached_client = None

    def _client(self):
        if self._cached_client is not None:
            return self._cached_client
        try:
            from pymilvus import MilvusClient

            kwargs = {"uri": self.uri}
            if self.token:
                kwargs["token"] = self.token
            self._cached_client = MilvusClient(**kwargs)
            return self._cached_client
        except Exception as exc:
            raise ExternalServiceError(f"无法连接Milvus（{self.uri}）：{exc}") from exc

    def ensure_collection(self) -> None:
        try:
            from pymilvus import DataType, MilvusClient

            client = self._client()
            if client.has_collection(collection_name=self.collection_name):
                return
            schema = MilvusClient.create_schema(auto_id=False, enable_dynamic_field=False)
            schema.add_field("chunk_id", DataType.VARCHAR, is_primary=True, max_length=36)
            schema.add_field("embedding", DataType.FLOAT_VECTOR, dim=self.dimension)
            schema.add_field("document_id", DataType.VARCHAR, max_length=36)
            schema.add_field("scope", DataType.VARCHAR, max_length=20)
            schema.add_field("owner_user_id", DataType.VARCHAR, max_length=36)
            schema.add_field("trust_level", DataType.VARCHAR, max_length=32)
            schema.add_field("title", DataType.VARCHAR, max_length=512)
            schema.add_field("content", DataType.VARCHAR, max_length=8192)
            schema.add_field("page_start", DataType.INT64)
            schema.add_field("source_name", DataType.VARCHAR, max_length=512)
            schema.add_field("source_url", DataType.VARCHAR, max_length=2048)
            index_params = client.prepare_index_params()
            index_params.add_index(
                field_name="embedding",
                index_type="AUTOINDEX",
                metric_type="COSINE",
            )
            client.create_collection(
                collection_name=self.collection_name,
                schema=schema,
                index_params=index_params,
            )
        except ExternalServiceError:
            raise
        except Exception as exc:
            raise ExternalServiceError(f"创建Milvus集合失败：{exc}") from exc

    def upsert(self, chunks: Sequence[SearchableChunk], vectors: Sequence[Sequence[float]]) -> None:
        if len(chunks) != len(vectors):
            raise ValueError("文本块数量与向量数量不一致")
        self.ensure_collection()
        records = []
        for chunk, vector in zip(chunks, vectors):
            if len(vector) != self.dimension:
                raise ValueError("写入Milvus的向量维度不正确")
            records.append(
                {
                    "chunk_id": str(chunk.chunk_id),
                    "embedding": list(vector),
                    "document_id": str(chunk.document_id),
                    "scope": chunk.scope,
                    "owner_user_id": str(chunk.owner_user_id) if chunk.owner_user_id else "",
                    "trust_level": chunk.trust_level,
                    "title": chunk.title[:512],
                    "content": chunk.content[:8192],
                    "page_start": chunk.page_start if chunk.page_start is not None else -1,
                    "source_name": (chunk.source_name or "")[:512],
                    "source_url": (chunk.source_url or "")[:2048],
                }
            )
        try:
            self._client().upsert(collection_name=self.collection_name, data=records)
        except Exception as exc:
            raise ExternalServiceError(f"Milvus向量写入失败：{exc}") from exc

    def search(self, vector: Sequence[float], user_id: str, limit: int) -> list[VectorHit]:
        if len(vector) != self.dimension:
            raise ValueError("查询向量维度不正确")
        self.ensure_collection()
        # 先在Milvus做标量过滤缩小候选集，结果还会回到PostgreSQL做最终权限校验。
        escaped_user_id = user_id.replace('"', "")
        filter_expression = (
            f'scope == "authoritative" or owner_user_id == "{escaped_user_id}"'
            if escaped_user_id
            else 'scope == "authoritative"'
        )
        try:
            results = self._client().search(
                collection_name=self.collection_name,
                data=[list(vector)],
                filter=filter_expression,
                limit=limit,
                output_fields=["chunk_id"],
                search_params={"metric_type": "COSINE", "params": {}},
            )
        except Exception as exc:
            raise ExternalServiceError(f"Milvus向量检索失败：{exc}") from exc
        hits = results[0] if results else []
        return [
            VectorHit(
                chunk_id=str(hit.get("entity", {}).get("chunk_id") or hit.get("id")),
                score=float(hit.get("distance", 0.0)),
            )
            for hit in hits
        ]

    def health(self) -> dict:
        try:
            client = self._client()
            collections = client.list_collections()
            return {
                "status": "ok",
                "uri": self.uri,
                "collection": self.collection_name,
                "collection_exists": self.collection_name in collections,
            }
        except Exception as exc:
            return {
                "status": "unavailable",
                "uri": self.uri,
                "collection": self.collection_name,
                "error": f"{type(exc).__name__}: {exc}",
            }

    def drop_collection(self) -> None:
        client = self._client()
        if client.has_collection(collection_name=self.collection_name):
            client.drop_collection(collection_name=self.collection_name)
