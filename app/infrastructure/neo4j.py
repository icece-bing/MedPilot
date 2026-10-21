"""Neo4j 连接创建。"""

from __future__ import annotations

import py2neo

from app.core.exceptions import ExternalServiceError
from config import Settings, settings


def create_neo4j_graph(runtime_settings: Settings = settings) -> py2neo.Graph:
    """建立并验证 Neo4j 连接。"""

    if not runtime_settings.NEO4J_PASSWORD:
        raise ExternalServiceError(
            "NEO4J_PASSWORD未设置。请在启动应用前通过环境变量或安全输入提供密码。"
        )
    try:
        graph = py2neo.Graph(
            runtime_settings.NEO4J_URL,
            user=runtime_settings.NEO4J_USER,
            password=runtime_settings.NEO4J_PASSWORD,
            name=runtime_settings.NEO4J_DBNAME,
        )
        graph.run("RETURN 1 AS ok").data()
        return graph
    except Exception as exc:
        raise ExternalServiceError(f"Neo4j 连接失败：{exc}") from exc
