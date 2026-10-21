"""用户记忆专用Milvus集合；语义记忆与情景记忆分别实例化。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from app.core.exceptions import ExternalServiceError


@dataclass(frozen=True)
class MemoryVectorHit:
    memory_id: str
    score: float


class MilvusMemoryStore:
    def __init__(self, uri: str, token: str, collection_name: str, dimension: int) -> None:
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
            raise ExternalServiceError(f"无法连接记忆Milvus集合：{exc}") from exc

    def ensure_collection(self) -> None:
        try:
            from pymilvus import DataType, MilvusClient

            client = self._client()
            if client.has_collection(collection_name=self.collection_name):
                return
            schema = MilvusClient.create_schema(auto_id=False, enable_dynamic_field=False)
            schema.add_field("memory_id", DataType.VARCHAR, is_primary=True, max_length=36)
            schema.add_field("embedding", DataType.FLOAT_VECTOR, dim=self.dimension)
            schema.add_field("user_id", DataType.VARCHAR, max_length=36)
            schema.add_field("content", DataType.VARCHAR, max_length=8192)
            index_params = client.prepare_index_params()
            index_params.add_index(
                field_name="embedding", index_type="AUTOINDEX", metric_type="COSINE"
            )
            client.create_collection(
                collection_name=self.collection_name,
                schema=schema,
                index_params=index_params,
            )
        except ExternalServiceError:
            raise
        except Exception as exc:
            raise ExternalServiceError(f"创建记忆Milvus集合失败：{exc}") from exc

    def upsert(self, memory_id: str, user_id: str, content: str, vector: Sequence[float]) -> None:
        if len(vector) != self.dimension:
            raise ValueError("记忆向量维度不正确")
        self.ensure_collection()
        try:
            self._client().upsert(
                collection_name=self.collection_name,
                data=[
                    {
                        "memory_id": memory_id,
                        "embedding": list(vector),
                        "user_id": user_id,
                        "content": content[:8192],
                    }
                ],
            )
        except Exception as exc:
            raise ExternalServiceError(f"记忆向量写入失败：{exc}") from exc

    def search(self, vector: Sequence[float], user_id: str, limit: int) -> list[MemoryVectorHit]:
        if len(vector) != self.dimension:
            raise ValueError("记忆查询向量维度不正确")
        self.ensure_collection()
        safe_user_id = user_id.replace('"', "")
        try:
            results = self._client().search(
                collection_name=self.collection_name,
                data=[list(vector)],
                filter=f'user_id == "{safe_user_id}"',
                limit=limit,
                output_fields=["memory_id"],
                search_params={"metric_type": "COSINE", "params": {}},
            )
        except Exception as exc:
            raise ExternalServiceError(f"记忆向量检索失败：{exc}") from exc
        hits = results[0] if results else []
        return [
            MemoryVectorHit(
                memory_id=str(hit.get("entity", {}).get("memory_id") or hit.get("id")),
                score=float(hit.get("distance", 0.0)),
            )
            for hit in hits
        ]

    def delete(self, memory_id: str) -> None:
        try:
            client = self._client()
            if client.has_collection(collection_name=self.collection_name):
                client.delete(collection_name=self.collection_name, ids=[memory_id])
        except Exception as exc:
            raise ExternalServiceError(f"删除记忆向量失败：{exc}") from exc
