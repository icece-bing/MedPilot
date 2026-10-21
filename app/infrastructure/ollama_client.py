"""Ollama 客户端适配器。"""

from __future__ import annotations

import json
from typing import Any, Iterator, List

import ollama

from app.core.exceptions import ExternalServiceError


class OllamaClient:
    """集中封装 Ollama 调用，业务层不再直接依赖第三方 SDK。"""

    def __init__(
        self,
        temperature: float = 0.0,
        seed: int = 42,
        timeout_seconds: float = 120.0,
    ) -> None:
        self.options = {"temperature": float(temperature), "seed": int(seed)}
        self.client = ollama.Client(timeout=float(timeout_seconds))

    def list_models(self) -> List[str]:
        try:
            generation_models: list[str] = []
            for item in self.client.list().get("models", []):
                name = item["name"]
                capabilities = self.client.show(name).get("capabilities", [])
                if not capabilities or "completion" in capabilities:
                    generation_models.append(name)
            return generation_models
        except Exception as exc:
            raise ExternalServiceError(f"无法连接本地 Ollama：{exc}") from exc

    def generate(self, model: str, prompt: str) -> str:
        try:
            return self.client.generate(model=model, prompt=prompt, options=self.options)["response"]
        except Exception as exc:
            raise ExternalServiceError(f"Ollama 文本生成失败：{exc}") from exc

    def chat(self, model: str, prompt: str) -> str:
        try:
            response = self.client.chat(
                model=model,
                messages=[{"role": "user", "content": prompt}],
                options=self.options,
                stream=False,
            )
            return response["message"]["content"]
        except Exception as exc:
            raise ExternalServiceError(f"Ollama 回答生成失败：{exc}") from exc

    def chat_json(self, model: str, prompt: str) -> dict[str, Any]:
        """要求 Ollama 使用 JSON 模式，并校验顶层对象。"""

        try:
            response = self.client.chat(
                model=model,
                messages=[{"role": "user", "content": prompt}],
                format="json",
                options=self.options,
                stream=False,
            )
            parsed = json.loads(response["message"]["content"])
            if not isinstance(parsed, dict):
                raise ValueError("模型输出的顶层不是JSON对象")
            return parsed
        except Exception as exc:
            raise ExternalServiceError(f"Ollama 结构化生成失败：{exc}") from exc

    def stream_chat(self, model: str, prompt: str) -> Iterator[str]:
        try:
            stream = self.client.chat(
                model=model,
                messages=[{"role": "user", "content": prompt}],
                options=self.options,
                stream=True,
            )
            for chunk in stream:
                content = chunk.get("message", {}).get("content", "")
                if content:
                    yield content
        except Exception as exc:
            raise ExternalServiceError(f"Ollama 流式回答失败：{exc}") from exc
