# 后端业务分层

## 请求链路

```text
Streamlit / FastAPI
        ↓ ChatRequest
ChatService
        ├── ContextService     截取并格式化短期会话历史
        ├── QueryRewriteService 将指代追问改写为独立问题
        ├── IntentService      Ollama 意图识别
        ├── EntityService      BERT + RNN 实体抽取
        ├── RetrievalService   Neo4j、BM25、Milvus召回并执行RRF融合
        ├── PromptService      统一证据并构建 Prompt
        └── LLMService         Ollama 回答或流式回答
        ↓ ChatResponse
Streamlit / FastAPI / baseline runner
```

## 目录职责

- `api/`：HTTP 参数校验、状态码和 SSE 流式协议。
- `schemas/`：跨层稳定数据契约，如 `ChatRequest`、`Evidence`、`ChatResponse`。
- `services/`：问答业务组件和 `ChatService` 编排。
- `repositories/`：业务层需要的数据访问接口及 Neo4j 实现。
- `infrastructure/`：Ollama、Neo4j、本地 NER 模型的具体连接和加载。
- `core/`：统一异常等横切能力。
- `dependencies.py`：集中组装依赖，复用模型和数据库连接。

`webui.py` 现在是表示层，负责 Streamlit 展示并通过`ConversationService`持久化当前用户的会话和消息。离线基线也通过同一个 `ChatService` 运行，避免页面、API和评测各自维护一套问答逻辑。

阶段5新增`HealthProfileService`和`IngestionService`。前者管理当前用户的个人健康档案；后者执行私人/公共双通道资料校验、解析、切块、审核和访问控制。阶段6新增BM25、Milvus、PostgreSQL权限复核和RRF融合，详见[`docs/STAGE6_HYBRID_RETRIEVAL.md`](../docs/STAGE6_HYBRID_RETRIEVAL.md)。

## Python 内部调用

```python
from app.dependencies import get_chat_service
from app.schemas.chat import ChatRequest

service = get_chat_service()
response = service.chat(
    ChatRequest(
        query="高血压有哪些症状？",
        model="qwen2.5:3b",
        user_id="user-1",
        session_id="session-1",
    )
)
print(response.answer)
print(response.entities)
print(response.intents)
print(response.evidence)
```

## 启动 HTTP API

先保证 Neo4j 和 Ollama 已启动，并在当前终端设置好 `NEO4J_PASSWORD`，然后执行：

```powershell
uvicorn app.api.main:app --host 127.0.0.1 --port 8000
```

接口：

- `GET /health`：Ollama、Neo4j、NER运行信息；
- `POST /api/v1/chat`：普通完整回答；
- `POST /api/v1/chat/stream`：SSE流式回答；
- `GET /docs`：FastAPI自动接口文档。

HTTP响应提供答案、实体、意图、证据、耗时和`trace_id`；原始意图文本与完整内部Prompt只保留在应用服务和离线评测中，不通过公共API返回。

普通问答示例：

```json
{
  "query": "高血压有哪些症状？",
  "model": "qwen2.5:3b",
  "user_id": "user-1",
  "session_id": "session-1",
  "history": []
}
```

`history`会先经过`ContextService`限制为最近若干条和固定字符预算。当前问题缺少实体时，`QueryRewriteService`结合历史把指代追问改写为独立问题，再进入意图识别、NER和检索。历史只用于理解指代，医疗事实仍必须来自本轮检索证据。

## PostgreSQL登录与会话

- `login.py`通过`UserService`校验Argon2密码哈希，不再读取JSON凭证。
- 注册页面只能创建普通用户，管理员角色来自数据库授权。
- 所有从旧JSON迁移的账号登录后，都必须先设置至少8个字符的新密码。
- 每条会话都绑定`user_id`，Repository查询同时校验`user_id`与`conversation_id`。
- 用户消息在问答开始前落库，助手回答连同模型、意图、实体、证据摘要、耗时和`trace_id`落库。
- 删除对话会在所有权校验后硬删除会话及全部消息，并同步清除Streamlit中的会话缓存。

## 当前Agent工作流

- 长期记忆：后续新增`MemoryService`，从Milvus按`user_id`检索语义记忆和情景记忆；当前阶段只实现单个会话内的短期上下文。
- `MedicalAgentWorkflow`使用LangGraph编排理解、意图、工具路由、工具执行、Prompt、生成和引用校验。
- 工具只允许医学知识检索、授权健康档案读取和急症风险筛查，执行轨迹通过统一聊天契约返回。
