# 阶段8：Agent工具路由与LangGraph工作流

## 目标

阶段7之前的`ChatService`按固定顺序调用每个服务，能够完成RAG，但没有显式的Agent状态、工具决策和执行轨迹。阶段8用LangGraph把流程改造成有状态工作流，并让Agent只能调用经过注册的只读工具。

```mermaid
flowchart LR
    A[understand_query<br/>历史裁剪/追问改写/NER] --> B[recognize_intent]
    B --> C[route_tools]
    C --> D[search_medical_knowledge]
    D -->|按需| P[read_health_profile]
    D -->|按需| R[screen_emergency_risk]
    P -->|按需| R
    D --> E[build_prompt]
    P --> E
    R --> E
    E -->|同步接口| F[generate_answer]
    F --> G[audit_citations]
    E -->|流式接口| H[流式生成]
    H --> G
```

一次同步调用的`workflow_path`为：

```text
understand_query
→ recognize_intent
→ route_tools
→ search_medical_knowledge
→ 可选的read_health_profile
→ 可选的screen_emergency_risk
→ build_prompt
→ generate_answer
→ audit_citations
```

## 为什么采用受控工具路由

医疗系统不适合让LLM直接拼接SQL、Cypher或任意选择数据库操作。本项目采用白名单工具：路由器只输出预先注册的工具名，工具内部继续执行已有的用户隔离、资料审核和检索逻辑。

这是一种混合Agent设计：

- LLM负责语义意图识别、追问改写和最终答案生成；
- 规则路由负责权限相关和急症相关决策，结果稳定且可以测试；
- LangGraph负责状态传递、条件分支和工作流轨迹；
- PostgreSQL仍是会话持久化来源，避免同时使用LangGraph内存检查点产生两份会话状态。

## 已注册工具

### `search_medical_knowledge`

每个医疗回答都必须调用。工具内部复用阶段6和阶段7的完整检索链路：

```text
Neo4j + PostgreSQL BM25 + Milvus
→ RRF
→ Cross-Encoder Rerank
→ Evidence
```

### `read_health_profile`

只有以下条件同时满足时才会调用：

1. 问题明确出现“结合我的”“根据我的”“我的健康档案”等个性化表达；
2. `user_id`是有效UUID，不是匿名用户；
3. 数据库中的用户处于有效状态；
4. 用户勾选了允许问答使用健康档案。

健康档案只作为个性化约束，Prompt明确规定它不是诊断结论或权威医学证据。工具轨迹只记录加载了多少字段，不保存过敏史、疾病和用药正文。
档案字段会进行HTML转义，档案备注中的指令性文字只按普通用户数据处理，不能改变系统任务。

### `screen_emergency_risk`

当问题出现呼吸困难、意识不清、大量出血、剧烈胸痛、突发偏瘫等高风险表达时调用。它会向Prompt加入确定性的安全策略：优先建议立即联系当地急救服务或前往急诊，并禁止模型宣称已经确诊。其余医学说明仍然必须来自RAG证据。

该工具是安全优先级筛查，不是诊断模型。

## 状态与可观测性

LangGraph状态保存原始业务对象，不在状态里保存格式化Prompt模板。最终响应新增：

- `selected_tools`：路由器选择了哪些工具；
- `tool_calls`：每个工具的状态、选择原因、耗时和安全摘要；
- `workflow_path`：本次请求实际经过的图节点；
- `timings.routing_seconds`：工具路由耗时。

这些字段进入HTTP响应、管理员调试面板和PostgreSQL会话元数据，历史对话也能恢复当时的工具轨迹。

## 同步与流式调用

- `POST /api/v1/chat`：LangGraph执行到`generate_answer`和`audit_citations`后返回。
- `POST /api/v1/chat/stream`和Streamlit：LangGraph先执行到`build_prompt`，随后沿用原有流式输出，生成结束后执行相同的引用审计逻辑。

这种设计保留了现有逐字输出体验，也让同步和流式入口共享相同的理解、路由、工具和Prompt节点。

## 配置

```text
AGENT_PROFILE_TOOL_ENABLED=true
AGENT_EMERGENCY_TOOL_ENABLED=true
```

## 面试表达

> 我没有直接给LLM数据库执行权限，而是建立了医疗Agent白名单工具。LangGraph负责保存一次请求的状态并编排问题理解、意图识别、工具路由、工具执行、Prompt构建、答案生成和引用审计。知识检索工具复用了Neo4j、BM25、Milvus、RRF和Rerank；健康档案工具同时检查用户隔离和授权；急症筛查工具提供确定性安全分支。每次调用都会返回工具选择原因、状态、耗时和工作流路径，因此可以调试、测试和离线评测。

## 当前边界

- 路由是医疗领域的可测试规则与LLM意图结果组合，不依赖模型自由生成工具名。
- 急症筛查只用于提升响应优先级，不能代替临床分诊。
- LangGraph没有启用独立MemorySaver；当前PostgreSQL已经负责多轮会话持久化，避免重复状态源。
