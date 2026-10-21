"""使用Ollama本地Embedding模型生成稠密向量。"""

from __future__ import annotations

from typing import Protocol, Sequence

import ollama

from app.core.exceptions import ExternalServiceError


class EmbeddingClient(Protocol):
    def embed_query(self, text: str) -> list[float]: ...
    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]: ...


class OllamaEmbeddingClient:
    def __init__(self, model: str, expected_dimension: int) -> None:
        self.model = model
        self.expected_dimension = expected_dimension

    def embed_query(self, text: str) -> list[float]:
        return self._embed(text)

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._embed(text) for text in texts]

    def _embed(self, text: str) -> list[float]:
        try:
            response = ollama.embeddings(model=self.model, prompt=text)
            vector = [float(value) for value in response["embedding"]]
        except Exception as exc:
            raise ExternalServiceError(f"Ollama向量生成失败（模型 {self.model}）：{exc}") from exc
        if len(vector) != self.expected_dimension:
            raise ExternalServiceError(
                f"Embedding维度不匹配：期望{self.expected_dimension}，实际{len(vector)}"
            )
        return vector
