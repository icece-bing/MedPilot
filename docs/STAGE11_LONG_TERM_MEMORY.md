# 阶段11：语义记忆与情景记忆

## 两类记忆解决什么问题

短期多轮上下文只读取当前会话最近若干条消息。关闭对话窗口或经过很长时间后，Agent无法继续利用这些信息。阶段11增加两种受用户控制的长期记忆：

| 类型 | 保存内容 | 例子 |
|---|---|---|
| 语义记忆 | 脱离某次对话后仍成立的用户事实或偏好 | 用户偏好分点回答、用户明确陈述的过敏史 |
| 情景记忆 | 某次真实交互发生过什么 | 上次咨询高血压症状，并查看了哪些知识来源 |

## 写入策略

长期记忆不从模型回答中自动落库。

### 语义记忆

有两种写入方式：

1. 用户手动填写并勾选确认，直接成为`confirmed`记忆；
2. LLM只从用户消息中提取候选，候选先保存为`pending`，用户逐条确认后才可召回。

候选提取要求保留原消息ID。服务端会验证证据ID确实属于该用户消息，避免模型伪造来源。

### 情景记忆

用户主动选择一个至少包含一轮问答的会话，LLM生成客观摘要和主题。Prompt禁止把助手建议变成用户事实，也禁止新增诊断。因为保存动作由用户主动触发，生成结果直接标记为已确认。

## 存储架构

```text
PostgreSQL memory_records（真实来源）
  ├── user_id、类型、正文、确认状态、启停状态
  ├── 来源conversation_id与message_id
  └── 向量同步状态和错误

Milvus user_semantic_memories_v1（语义记忆向量副本）
Milvus user_episodic_memories_v1（情景记忆向量副本）
```

PostgreSQL负责权限、状态、来源和删除。Milvus仅用于召回加速，任何向量结果都必须回到PostgreSQL按`user_id + active + confirmed`复核。因此即使Milvus中存在过期向量，也不会越权进入Prompt。

## 混合召回与降级

开启`MEMORY_VECTOR_ENABLED=true`时：

1. 使用Ollama的`bge-m3`生成查询向量；
2. 分别检索语义记忆和情景记忆集合；
3. 使用`user_id`在Milvus中进行标量过滤；
4. 回到PostgreSQL做最终权限复核；
5. 与PostgreSQL词法结果合并并选取Top-K。

Milvus关闭或暂时不可用时，系统使用PostgreSQL中的已确认记忆进行词法召回，问答仍可运行。开启Milvus后可以在“召回测试”页面点击“重建我的记忆向量索引”，为已有记录补建向量。

## LangGraph接入

已登录用户的Agent流程现在是：

```text
understand_query
→ recognize_intent
→ route_tools
→ search_medical_knowledge
→ recall_user_memory
→ read_health_profile（按需）
→ screen_emergency_risk（按需）
→ build_prompt
→ generate_answer
→ audit_citations
```

长期记忆放入独立的`<用户长期记忆>`上下文，只用于理解用户背景和回答偏好。它不会获得`[S1]`等医学证据编号，不能替代Neo4j、BM25、Milvus医学文档检索。

## 删除语义

- 删除单条记忆：同时删除PostgreSQL记录和对应Milvus向量；
- 停用召回：保留审计记录但移除向量，不再参与问答；
- 删除原对话：删除该对话派生的候选语义记忆、情景记忆及向量；
- 删除用户：PostgreSQL通过外键级联清理用户记忆。

## 启用两个Milvus集合

先启动阶段6的Milvus和Ollama embedding模型，然后设置：

```powershell
$env:MEMORY_VECTOR_ENABLED = "true"
$env:MEMORY_SEMANTIC_COLLECTION = "user_semantic_memories_v1"
$env:MEMORY_EPISODIC_COLLECTION = "user_episodic_memories_v1"
$env:EMBEDDING_MODEL = "bge-m3"
$env:EMBEDDING_DIMENSION = "1024"
```

集合会在首次写入或检索时自动创建。当前环境未开启Milvus时，页面上的`vector_status`显示`disabled`属于预期状态。

## 核心代码

- `app/services/memory_service.py`：确认流程、摘要、召回、索引和删除。
- `app/repositories/memories.py`：PostgreSQL用户隔离查询。
- `app/infrastructure/memory_vector_store.py`：两个Milvus集合的适配器。
- `app/services/agent_tools.py`：LangGraph长期记忆白名单工具。
- `app/models/business.py`：`MemoryRecord`数据模型。
- `webui.py`：添加、提取、确认、摘要、召回测试和删除界面。

## 测试与评测

自动化测试覆盖：

- 待确认语义记忆不能被召回；
- 确认后写入语义记忆集合；
- 情景记忆写入独立集合；
- 不同用户不能召回或删除彼此记忆；
- 删除对话同时清理派生记忆与向量；
- LangGraph在构造Prompt前调用记忆工具。

后续端到端评测可加入：Recall@K、跨用户泄漏率、无关记忆注入率、用户事实忠实率和删除完整率。

## 面试表述

> 我没有把聊天记录全部直接向量化，而是区分了语义记忆和情景记忆。稳定用户事实先作为候选，由用户确认后才能召回；情景记忆由用户主动选择对话生成客观摘要。PostgreSQL是真实来源，保存确认状态、来源消息和删除关系，Milvus用两个集合保存可重建的向量副本。每次召回先按用户过滤，再回PostgreSQL做权限和状态复核。LangGraph把记忆作为独立工具插入知识检索和Prompt构建之间，并明确记忆不能作为医学证据。删除对话时还会同步清理关联记忆和向量，形成完整生命周期。
