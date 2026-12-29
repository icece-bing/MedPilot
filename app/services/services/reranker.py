"""使用Cross-Encoder对混合召回候选进行查询相关性重排。"""

from __future__ import annotations

import math
from typing import Protocol, Sequence

from app.core.exceptions import ExternalServiceError
from app.schemas.retrieval import RetrievalCandidate


class CandidateReranker(Protocol):
    model_name: str

    def rerank(
        self,
        query: str,
        candidates: Sequence[RetrievalCandidate],
        top_k: int,
    ) -> list[RetrievalCandidate]: ...


class CrossEncoderReranker:
    """直接用Transformers加载BGE Reranker，避免引入额外框架。"""

    def __init__(
        self,
        model_name: str,
        *,
        device: str = "cpu",
        batch_size: int = 4,
        max_length: int = 512,
    ) -> None:
        self.model_name = model_name
        self.device_name = device
        self.batch_size = max(1, batch_size)
        self.max_length = max(64, max_length)
        self._tokenizer = None
        self._model = None
        self._device = None

    def _load(self):
        if self._model is not None:
            return self._tokenizer, self._model, self._device
        try:
            import torch
            from transformers import AutoModelForSequenceClassification, AutoTokenizer
            from transformers.utils import is_accelerate_available

            requested = self.device_name.strip().lower()
            if requested == "auto":
                requested = "cuda" if torch.cuda.is_available() else "cpu"
            if requested.startswith("cuda") and not torch.cuda.is_available():
                raise ExternalServiceError("Rerank配置要求CUDA，但当前PyTorch无法使用CUDA")
            device = torch.device(requested)
            tokenizer = AutoTokenizer.from_pretrained(self.model_name)
            model = AutoModelForSequenceClassification.from_pretrained(
                self.model_name, low_cpu_mem_usage=is_accelerate_available(),
            )
            model.to(device)
            model.eval()
            self._tokenizer, self._model, self._device = tokenizer, model, device
            return tokenizer, model, device
        except ExternalServiceError:
            raise
        except Exception as exc:
            raise ExternalServiceError(f"无法加载Rerank模型（{self.model_name}）：{exc}") from exc

    @staticmethod
    def _normalize(logit: float) -> float:
        if logit >= 0:
            return 1.0 / (1.0 + math.exp(-logit))
        exp_value = math.exp(logit)
        return exp_value / (1.0 + exp_value)

    def rerank(
        self,
        query: str,
        candidates: Sequence[RetrievalCandidate],
        top_k: int,
    ) -> list[RetrievalCandidate]:
        if not candidates:
            return []
        try:
            import torch

            tokenizer, model, device = self._load()
            scores: list[float] = []
            for start in range(0, len(candidates), self.batch_size):
                batch = candidates[start : start + self.batch_size]
                inputs = tokenizer(
                    [query] * len(batch),
                    [item.content for item in batch],
                    padding=True,
                    truncation=True,
                    max_length=self.max_length,
                    return_tensors="pt",
                )
                inputs = {name: value.to(device) for name, value in inputs.items()}
                with torch.inference_mode():
                    logits = model(**inputs).logits
                if logits.ndim == 2 and logits.shape[-1] > 1:
                    batch_scores = torch.softmax(logits, dim=-1)[:, -1].detach().cpu().tolist()
                else:
                    raw_scores = logits.reshape(-1).detach().float().cpu().tolist()
                    batch_scores = [self._normalize(float(value)) for value in raw_scores]
                scores.extend(float(value) for value in batch_scores)
        except ExternalServiceError:
            raise
        except Exception as exc:
            raise ExternalServiceError(f"Rerank推理失败：{exc}") from exc

        rescored = []
        for original_rank, (candidate, score) in enumerate(zip(candidates, scores), start=1):
            rescored.append(
                RetrievalCandidate(
                    candidate_id=candidate.candidate_id,
                    content=candidate.content,
                    source_type=candidate.source_type,
                    score=round(score, 6),
                    metadata={
                        **candidate.metadata,
                        "pre_rerank_rank": original_rank,
                        "pre_rerank_score": candidate.score,
                        "rerank_score": round(score, 6),
                        "rerank_model": self.model_name,
                    },
                )
            )
        return sorted(rescored, key=lambda item: (-item.score, item.candidate_id))[:top_k]
