"""最终答案生成服务。"""

from __future__ import annotations

from typing import Iterator

from app.infrastructure.ollama_client import OllamaClient


class LLMService:
    def __init__(self, client: OllamaClient) -> None:
        self.client = client

    def list_models(self) -> list[str]:
        return self.client.list_models()

    def generate(self, model: str, prompt: str) -> str:
        return self.client.chat(model, prompt)

    def stream(self, model: str, prompt: str) -> Iterator[str]:
        yield from self.client.stream_chat(model, prompt)

