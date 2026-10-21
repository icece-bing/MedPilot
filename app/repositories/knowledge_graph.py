"""知识图谱仓储接口及 Neo4j 实现。"""

from __future__ import annotations

from typing import List, Optional, Protocol

from kg_client import KGClient


class KnowledgeGraphRepository(Protocol):
    """业务层依赖的知识图谱能力，与具体驱动解耦。"""

    def get_disease_attribute(self, disease: str, attribute: str) -> Optional[str]: ...

    def get_related_entities(self, disease: str, relation: str, target_label: str) -> List[str]: ...

    def get_diseases_by_symptom(self, symptom: str) -> List[str]: ...

    def get_drug_producers(self, drug: str) -> List[str]: ...


class Neo4jKnowledgeGraphRepository(KGClient):
    """沿用已验证的 :class:`KGClient` 查询实现。"""

    def graph_counts(self) -> dict[str, int]:
        return {
            "nodes": self.graph.run("MATCH (n) RETURN count(n) AS count").evaluate(),
            "relationships": self.graph.run("MATCH ()-[r]->() RETURN count(r) AS count").evaluate(),
        }

