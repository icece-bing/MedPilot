"""使用Reciprocal Rank Fusion融合不同量纲的检索排名。"""

from __future__ import annotations

from app.schemas.retrieval import RetrievalCandidate


def reciprocal_rank_fusion(
    ranked_lists: list[list[RetrievalCandidate]],
    *,
    top_k: int,
    rrf_k: int = 60,
) -> list[RetrievalCandidate]:
    scores: dict[str, float] = {}
    representatives: dict[str, RetrievalCandidate] = {}
    channels: dict[str, list[str]] = {}
    raw_scores: dict[str, dict[str, float]] = {}
    ranks: dict[str, dict[str, int]] = {}

    for candidates in ranked_lists:
        for rank, candidate in enumerate(candidates, start=1):
            key = candidate.candidate_id
            scores[key] = scores.get(key, 0.0) + 1.0 / (rrf_k + rank)
            representatives.setdefault(key, candidate)
            channels.setdefault(key, []).append(candidate.source_type)
            raw_scores.setdefault(key, {})[candidate.source_type] = candidate.score
            ranks.setdefault(key, {})[candidate.source_type] = rank

    ordered = sorted(scores, key=lambda key: (-scores[key], key))[:top_k]
    result: list[RetrievalCandidate] = []
    for key in ordered:
        original = representatives[key]
        unique_channels = list(dict.fromkeys(channels[key]))
        result.append(
            RetrievalCandidate(
                candidate_id=key,
                content=original.content,
                source_type="hybrid" if len(unique_channels) > 1 else unique_channels[0],
                score=round(scores[key], 8),
                metadata={
                    **original.metadata,
                    "retrieval_channels": unique_channels,
                    "raw_scores": raw_scores[key],
                    "channel_ranks": ranks[key],
                    "fusion": "rrf",
                },
            )
        )
    return result
