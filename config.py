"""项目集中配置。

所有外部依赖参数（Neo4j 连接、ollama 模型名、本地模型/数据路径）都通过环境变量
覆盖，未设置时使用与原代码完全一致的默认值，保证零回归。

使用方式::

    from config import settings
    print(settings.NEO4J_URL)

环境变量列表见下方常量定义；亦可参考 README 的「环境变量」章节。
"""

from __future__ import annotations

import os
from dataclasses import dataclass


def _env(name: str, default: str) -> str:
    """读取环境变量，未设置时返回 default。"""
    value = os.getenv(name)
    return value if value is not None and value != "" else default


def _env_int(name: str, default: int, minimum: int = 1) -> int:
    value = _env(name, str(default))
    try:
        parsed = int(value)
    except ValueError as exc:
        raise ValueError(f"环境变量{name}必须是整数") from exc
    if parsed < minimum:
        raise ValueError(f"环境变量{name}不能小于{minimum}")
    return parsed


def _env_bool(name: str, default: bool) -> bool:
    value = _env(name, "true" if default else "false").strip().lower()
    if value not in {"1", "0", "true", "false", "yes", "no", "on", "off"}:
        raise ValueError(f"环境变量{name}必须是布尔值")
    return value in {"1", "true", "yes", "on"}


def _env_float(name: str, default: float, minimum: float = 0.0) -> float:
    value = _env(name, str(default))
    try:
        parsed = float(value)
    except ValueError as exc:
        raise ValueError(f"环境变量{name}必须是数字") from exc
    if parsed < minimum:
        raise ValueError(f"环境变量{name}不能小于{minimum}")
    return parsed


@dataclass(frozen=True)
class Settings:
    """运行时配置容器（不可变）。"""

    # --- Neo4j ---
    NEO4J_URL: str
    NEO4J_USER: str
    NEO4J_PASSWORD: str
    NEO4J_DBNAME: str

    # --- PostgreSQL 业务数据库 ---
    DATABASE_URL: str
    DATABASE_ECHO: bool

    # --- Ollama LLM ---
    OLLAMA_QWEN_MODEL: str
    OLLAMA_LLAMA_MODEL: str
    OLLAMA_TEMPERATURE: float
    OLLAMA_SEED: int

    # --- 短期会话上下文 ---
    HISTORY_MAX_MESSAGES: int
    HISTORY_MAX_CHARS: int

    # --- 医疗资料入库 ---
    UPLOAD_DIR: str
    UPLOAD_MAX_BYTES: int
    DOCUMENT_CHUNK_SIZE: int
    DOCUMENT_CHUNK_OVERLAP: int
    MEDICAL_ANALYSIS_MAX_CHARS: int
    MEDICAL_ANALYSIS_HISTORY_LIMIT: int
    MEDICATION_INPUT_MAX_CHARS: int
    MEDICATION_CHECK_HISTORY_LIMIT: int

    # --- 长期记忆 ---
    MEMORY_ENABLED: bool
    MEMORY_VECTOR_ENABLED: bool
    MEMORY_VECTOR_REQUIRED: bool
    MEMORY_SEMANTIC_COLLECTION: str
    MEMORY_EPISODIC_COLLECTION: str
    MEMORY_TOP_K: int
    MEMORY_MAX_RECORDS: int

    # --- 混合检索与向量库 ---
    HYBRID_RETRIEVAL_ENABLED: bool
    BM25_TOP_K: int
    VECTOR_TOP_K: int
    RETRIEVAL_TOP_K: int
    RRF_K: int
    RERANK_ENABLED: bool
    RERANK_REQUIRED: bool
    RERANK_MODEL: str
    RERANK_DEVICE: str
    RERANK_CANDIDATE_K: int
    RERANK_TOP_K: int
    RERANK_BATCH_SIZE: int
    RERANK_MAX_LENGTH: int
    AGENT_PROFILE_TOOL_ENABLED: bool
    AGENT_EMERGENCY_TOOL_ENABLED: bool
    MILVUS_URI: str
    MILVUS_TOKEN: str
    MILVUS_COLLECTION: str
    MILVUS_ENABLED: bool
    MILVUS_REQUIRED: bool
    EMBEDDING_MODEL: str
    EMBEDDING_DIMENSION: int

    # --- 本地模型与数据路径 ---
    NER_MODEL_NAME: str         # HuggingFace BERT 路径（chinese-roberta-wwm-ext）
    NER_CHECKPOINT: str         # 训练好的 NER 权重文件名（不含 .pt 后缀）
    DATA_DIR: str
    TMP_DIR: str
    MODEL_DIR: str

    # --- 日志 ---
    LOG_LEVEL: str


def _build_settings() -> Settings:
    return Settings(
        NEO4J_URL=_env("NEO4J_URL", "http://localhost:7474"),
        NEO4J_USER=_env("NEO4J_USER", "neo4j"),
        NEO4J_PASSWORD=_env("NEO4J_PASSWORD", ""),
        NEO4J_DBNAME=_env("NEO4J_DBNAME", "neo4j"),
        DATABASE_URL=_env(
            "DATABASE_URL",
            "postgresql+psycopg://ragqna:ragqna_dev@127.0.0.1:5432/ragqna",
        ),
        DATABASE_ECHO=_env("DATABASE_ECHO", "false").lower() in {"1", "true", "yes", "on"},
        OLLAMA_QWEN_MODEL=_env("OLLAMA_QWEN_MODEL", "qwen2.5:3b"),
        OLLAMA_LLAMA_MODEL=_env("OLLAMA_LLAMA_MODEL", "llama2-chinese:13b-chat-q8_0"),
        OLLAMA_TEMPERATURE=_env_float("OLLAMA_TEMPERATURE", 0.0),
        OLLAMA_SEED=_env_int("OLLAMA_SEED", 42, minimum=0),
        HISTORY_MAX_MESSAGES=_env_int("HISTORY_MAX_MESSAGES", 8),
        HISTORY_MAX_CHARS=_env_int("HISTORY_MAX_CHARS", 4000, minimum=100),
        UPLOAD_DIR=_env("UPLOAD_DIR", "private_data/uploads"),
        UPLOAD_MAX_BYTES=_env_int("UPLOAD_MAX_BYTES", 10 * 1024 * 1024, minimum=1024),
        DOCUMENT_CHUNK_SIZE=_env_int("DOCUMENT_CHUNK_SIZE", 1000, minimum=200),
        DOCUMENT_CHUNK_OVERLAP=_env_int("DOCUMENT_CHUNK_OVERLAP", 150, minimum=0),
        MEDICAL_ANALYSIS_MAX_CHARS=_env_int("MEDICAL_ANALYSIS_MAX_CHARS", 12000, minimum=1000),
        MEDICAL_ANALYSIS_HISTORY_LIMIT=_env_int("MEDICAL_ANALYSIS_HISTORY_LIMIT", 50),
        MEDICATION_INPUT_MAX_CHARS=_env_int("MEDICATION_INPUT_MAX_CHARS", 4000, minimum=100),
        MEDICATION_CHECK_HISTORY_LIMIT=_env_int("MEDICATION_CHECK_HISTORY_LIMIT", 50),
        MEMORY_ENABLED=_env_bool("MEMORY_ENABLED", True),
        MEMORY_VECTOR_ENABLED=_env_bool("MEMORY_VECTOR_ENABLED", False),
        MEMORY_VECTOR_REQUIRED=_env_bool("MEMORY_VECTOR_REQUIRED", False),
        MEMORY_SEMANTIC_COLLECTION=_env(
            "MEMORY_SEMANTIC_COLLECTION", "user_semantic_memories_v1"
        ),
        MEMORY_EPISODIC_COLLECTION=_env(
            "MEMORY_EPISODIC_COLLECTION", "user_episodic_memories_v1"
        ),
        MEMORY_TOP_K=_env_int("MEMORY_TOP_K", 4),
        MEMORY_MAX_RECORDS=_env_int("MEMORY_MAX_RECORDS", 500),
        HYBRID_RETRIEVAL_ENABLED=_env_bool("HYBRID_RETRIEVAL_ENABLED", True),
        BM25_TOP_K=_env_int("BM25_TOP_K", 8),
        VECTOR_TOP_K=_env_int("VECTOR_TOP_K", 8),
        RETRIEVAL_TOP_K=_env_int("RETRIEVAL_TOP_K", 8),
        RRF_K=_env_int("RRF_K", 60),
        RERANK_ENABLED=_env_bool("RERANK_ENABLED", False),
        RERANK_REQUIRED=_env_bool("RERANK_REQUIRED", False),
        RERANK_MODEL=_env("RERANK_MODEL", "model/bge-reranker-base"),
        RERANK_DEVICE=_env("RERANK_DEVICE", "cpu"),
        RERANK_CANDIDATE_K=_env_int("RERANK_CANDIDATE_K", 20),
        RERANK_TOP_K=_env_int("RERANK_TOP_K", 6),
        RERANK_BATCH_SIZE=_env_int("RERANK_BATCH_SIZE", 4),
        RERANK_MAX_LENGTH=_env_int("RERANK_MAX_LENGTH", 512, minimum=64),
        AGENT_PROFILE_TOOL_ENABLED=_env_bool("AGENT_PROFILE_TOOL_ENABLED", True),
        AGENT_EMERGENCY_TOOL_ENABLED=_env_bool("AGENT_EMERGENCY_TOOL_ENABLED", True),
        MILVUS_URI=_env("MILVUS_URI", "http://127.0.0.1:19530"),
        MILVUS_TOKEN=_env("MILVUS_TOKEN", ""),
        MILVUS_COLLECTION=_env("MILVUS_COLLECTION", "medical_chunks_v1"),
        MILVUS_ENABLED=_env_bool("MILVUS_ENABLED", False),
        MILVUS_REQUIRED=_env_bool("MILVUS_REQUIRED", False),
        EMBEDDING_MODEL=_env("EMBEDDING_MODEL", "bge-m3"),
        EMBEDDING_DIMENSION=_env_int("EMBEDDING_DIMENSION", 1024),
        NER_MODEL_NAME=_env("NER_MODEL_NAME", "model/chinese-roberta-wwm-ext"),
        NER_CHECKPOINT=_env("NER_CHECKPOINT", "best_roberta_rnn_model_ent_aug"),
        DATA_DIR=_env("DATA_DIR", "data"),
        TMP_DIR=_env("TMP_DIR", "tmp_data"),
        MODEL_DIR=_env("MODEL_DIR", "model"),
        LOG_LEVEL=_env("LOG_LEVEL", "INFO"),
    )


# 全局单例：模块导入时即冻结一份当前环境变量快照
settings: Settings = _build_settings()
