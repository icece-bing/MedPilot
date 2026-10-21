"""BM25、Milvus和Neo4j共用的检索候选契约。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class RetrievalCandidate:
    candidate_id: str
    content: str
    source_type: str
    score: float
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class VectorHit:
    chunk_id: str
    score: float
