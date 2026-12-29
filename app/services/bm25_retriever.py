"""面向中文医学资料的BM25稀疏检索。"""

from __future__ import annotations

from collections import Counter
import math
import re

import jieba

from app.repositories.document_search import PostgresDocumentSearchRepository
from app.schemas.retrieval import RetrievalCandidate


def tokenize_for_search(text: str) -> list[str]:
    """中文使用jieba，英文、数字和医学指标保留为小写词项。"""

    normalized = text.lower().strip()
    tokens = []
    for token in jieba.lcut(normalized, cut_all=False):
        token = token.strip()
        if not token or re.fullmatch(r"\W+", token, flags=re.UNICODE):
            continue
        tokens.append(token)
    return tokens


class BM25Retriever:
    def __init__(
        self,
        repository: PostgresDocumentSearchRepository,
        top_k: int = 8,
        k1: float = 1.5,
        b: float = 0.75,
    ) -> None:
        self.repository = repository
        self.top_k = top_k
        self.k1 = k1
        self.b = b

    def retrieve(self, query: str, user_id: str, top_k: int | None = None) -> list[RetrievalCandidate]:
        query_tokens = tokenize_for_search(query)
        chunks = self.repository.accessible_chunks(user_id)
        if not query_tokens or not chunks:
            return []

        tokenized = [tokenize_for_search(f"{item.title} {item.title} {item.content}") for item in chunks]
        average_length = sum(len(tokens) for tokens in tokenized) / len(tokenized) or 1.0
        document_frequency = Counter()
        for tokens in tokenized:
            document_frequency.update(set(tokens))

        scores: list[tuple[float, int]] = []
        corpus_size = len(chunks)
        for index, tokens in enumerate(tokenized):
            frequencies = Counter(tokens)
            length = len(tokens)
            score = 0.0
            for term in query_tokens:
                frequency = frequencies.get(term, 0)
                if not frequency:
                    continue
                df = document_frequency[term]
                idf = math.log(1.0 + (corpus_size - df + 0.5) / (df + 0.5))
                denominator = frequency + self.k1 * (
                    1.0 - self.b + self.b * length / average_length
                )
                score += idf * frequency * (self.k1 + 1.0) / denominator
            if score > 0:
                scores.append((score, index))

        limit = top_k or self.top_k
        ranked = sorted(scores, key=lambda item: (-item[0], str(chunks[item[1]].chunk_id)))[:limit]
        return [
            RetrievalCandidate(
                candidate_id=f"chunk:{chunk.chunk_id}",
                content=chunk.content,
                source_type="bm25",
                score=round(score, 6),
                metadata={**chunk.metadata(), "chunk_id": str(chunk.chunk_id)},
            )
            for score, index in ranked
            for chunk in (chunks[index],)
        ]
