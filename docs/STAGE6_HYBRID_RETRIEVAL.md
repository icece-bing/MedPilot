# 阶段6：BM25 + Milvus + Neo4j混合检索

## 目标

阶段5已经把医学资料转换为带来源信息的`document_chunks`。阶段6让这些文本块与原有Neo4j知识图谱共同参与问答。

```text
                    ┌─ Neo4j：疾病、症状、药品关系
用户独立问题 ──────┼─ BM25：精确术语和关键词
                    └─ Milvus：语义相似表达
                              ↓
                    PostgreSQL权限复核
                              ↓
                         RRF排名融合
                              ↓
                    Top-K证据 + 来源 + 页码
                              ↓
                       Prompt → Ollama
```

## 为什么使用三种检索

- **Neo4j**适合“某疾病有哪些症状”“药品由哪些厂家生产”等结构化关系。
- **BM25**适合药名、缩写、检查指标和医学专有名词的精确匹配。
- **Milvus**适合用户用词与指南不同但含义相近的情况。

三种分数不能直接相加：Neo4j没有相似度分数，BM25分数没有固定上限，Milvus余弦分数通常在有限区间。因此系统使用RRF：

```text
RRF(d) = Σ 1 / (k + rank_i(d))
```

默认`k=60`。同一个文本块被BM25和Milvus同时命中时只保留一份，并记录两个通道的原始排名和分数。

## 权限安全

PostgreSQL是权限事实来源，Milvus只是向量索引：

1. 写入Milvus的只包括解析成功的私人资料和审核通过的公共资料。
2. Milvus检索先使用`scope/owner_user_id`过滤。
3. Milvus返回后，再用chunk ID回查PostgreSQL并重新检查所有者、审核状态和可信等级。
4. 普通用户不能检索其他用户的私人资料；管理员同样不能读取其他用户的私人资料。
5. HTTP API尚未实现Bearer认证，因此不信任请求体中的`user_id`，API当前只检索公共资料；Streamlit登录链路可以使用当前用户私人资料。

## 向量同步

`document_chunks`增加以下字段：

- `embedding_status`：`pending/indexed/failed`；
- `embedding_model`；
- `embedded_at`；
- `embedding_error`。

文档入库和公共资料审核不会阻塞等待Embedding。同步命令负责读取符合权限条件的待处理文本块，使用Ollama的`bge-m3`生成1024维向量，再批量upsert到Milvus。失败会写回错误信息，可以重试。

```powershell
python -m app.cli.search check
python -m app.cli.search bootstrap
python -m app.cli.search sync --all
```

需要彻底重建索引时：

```powershell
python -m app.cli.search rebuild --yes
python -m app.cli.search bootstrap
python -m app.cli.search sync --all
```

## 配置

```text
HYBRID_RETRIEVAL_ENABLED=true
BM25_TOP_K=8
VECTOR_TOP_K=8
RETRIEVAL_TOP_K=8
RRF_K=60
MILVUS_URI=http://127.0.0.1:19530
MILVUS_COLLECTION=medical_chunks_v1
MILVUS_ENABLED=false
MILVUS_REQUIRED=false
EMBEDDING_MODEL=bge-m3
EMBEDDING_DIMENSION=1024
```

`MILVUS_ENABLED=false`时系统运行Neo4j+BM25，检索状态显示Milvus已禁用。Milvus启动并完成同步后设置为`true`。`MILVUS_REQUIRED=false`允许向量服务临时故障时降级；生产环境希望故障显式失败时可以改为`true`。

## 当前本机状态

- `bge-m3`已通过Ollama下载，实际输出维度验证为1024。
- `pymilvus 2.4.15`已安装，并保持与Streamlit兼容的`protobuf 4.25.9`。
- PostgreSQL已迁移到`20260920_0004`。
- BM25和权限复核已经在真实PostgreSQL上验证。
- Docker Desktop与Milvus Standalone已启动并通过真实连接验证，`medical_chunks_v1`集合已经创建。

## 测试与面试表达

自动化测试覆盖：

- BM25对医学精确术语的排序；
- BM25和Milvus同一文本块去重；
- RRF融合通道和原始排名保留；
- Milvus命中结果再次经过PostgreSQL权限过滤；
- 向量库禁用或故障时的可观测状态；
- 原有Neo4j、对话和资料入库能力回归。

面试时可以这样介绍：

> 我把原来的Neo4j单路查询扩展成三路混合检索。BM25负责医学术语精确匹配，Milvus负责语义召回，Neo4j保留结构化实体关系。不同通道分数不可直接比较，因此使用RRF按排名融合，并按chunk ID去重。权限方面不信任Milvus元数据，向量命中后仍回到PostgreSQL复核owner、scope、review_status和trust_level。Milvus故障时可降级到BM25+Neo4j，并在每轮回答中记录通道状态、来源、页码和融合信息。

## 阶段7衔接

Cross-Encoder Rerank与可追溯引用已经在阶段7实现，详见`docs/STAGE7_RERANK_CITATIONS.md`。后续用固定问题集比较：

- Neo4j only；
- BM25 only；
- Milvus only；
- BM25 + Milvus；
- BM25 + Milvus + Neo4j；
- 混合检索 + Rerank。

至少记录Recall@K、MRR、证据命中率、回答忠实度和P95延迟。
