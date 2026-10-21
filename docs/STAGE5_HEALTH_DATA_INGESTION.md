# 阶段5：个人健康档案与双通道资料入库

## 解决的问题

允许任何用户把任意文件直接加入公共RAG，会让错误、过期甚至恶意内容污染所有人的医学回答。阶段5把“用户自己的资料”和“系统认可的公共医学知识”分成两条通道，并在数据库层保存范围、可信等级和审核状态。

```text
普通用户上传 ─→ 私人通道 ─→ user_provided ─→ 仅本人可见/可检索

管理员上传 ─→ 公共通道 ─→ pending ─→ 管理员预览审核
                                        ├─ approved → verified_authoritative → 全体可检索
                                        └─ rejected → 不可检索
```

## 完整入库链路

```text
PDF / TXT / Markdown
        ↓ 文件类型、大小、内容签名校验
SHA-256去重 + UUID安全文件名 + 私有目录落盘
        ↓
PDF逐页解析 / UTF-8文本解析 / Markdown标题解析
        ↓
按页面、章节和标点切块（默认1000字符，150字符重叠）
        ↓
PostgreSQL保存文档、文本块、来源位置和入库任务
        ↓
按owner_user_id、scope、review_status决定是否允许检索
```

原始文件存储在`.gitignore`排除的`private_data/uploads/`下，数据库只保存相对路径。调用方提供的文件名只作为展示元数据，真正的存储文件名使用服务端UUID，防止`../`路径穿越和重名覆盖。

## 数据模型

### `health_profiles`

一名用户一份档案，以`user_id`作为主键。保存出生日期、性别、血型、身高、体重、过敏史、慢性病、当前用药、备注和个性化授权。健康信息列表使用PostgreSQL JSONB，方便后续扩展结构。

### `medical_documents`

保存一份资料的生命周期和权限元数据：

- `scope`：`private`或`authoritative`；
- `owner_user_id`：私人资料必须绑定用户，公共资料必须为空；
- `trust_level`：`user_provided`、`unverified`或`verified_authoritative`；
- `ingestion_status`：解析是否成功；
- `review_status`：公共资料是否审核通过；
- `reviewed_by_user_id`、`reviewed_at`：记录审核人和审核时间；
- `sha256`与`dedup_key`：按通道去重；
- 来源机构、来源链接、资料日期和版本。

### `document_chunks`

保存后续BM25、向量检索和Rerank真正消费的最小文本单元。每块保留文档ID、顺序、页码、章节、正文和解析器元数据，回答时可以回溯来源。

### `ingestion_jobs`

记录每次解析任务的状态、解析器、页数、块数、字符数和错误信息。损坏PDF或扫描件无法抽取文字时不会静默消失，而会保留失败记录便于排查。

## 页面操作

登录后左侧工作区增加：

1. **个人健康档案**：用户维护自己的健康信息和个性化授权。
2. **医学资料管理**：上传、查看和预览资料。
3. 管理员在资料管理页可以选择公共权威通道，并对解析成功的待审资料执行通过或驳回。

公共权威资料至少要填写来源机构或作者；来源链接、日期和版本会一并保留，方便后续展示引用与检查内容是否过期。

普通用户看不到其他用户的私人资料；管理员提交的公共资料也只有审核通过后才会出现在普通用户列表和`list_retrievable`结果中。权限判断在Service和Repository中再次执行，不依赖前端隐藏按钮。

## 配置

```text
UPLOAD_DIR=private_data/uploads
UPLOAD_MAX_BYTES=10485760
DOCUMENT_CHUNK_SIZE=1000
DOCUMENT_CHUNK_OVERLAP=150
```

修改数据库后执行：

```powershell
python -m app.cli.db upgrade
```

## 测试证据

- 18项自动化测试通过。
- 覆盖健康档案保存、私人资料跨用户隔离、公共资料管理员权限、审核前后可检索状态、SHA-256重复拦截、损坏PDF失败留痕和文本块顺序。
- PostgreSQL已升级到`20260920_0003`。
- 使用真实PostgreSQL完成“临时用户 → 健康档案 → TXT解析 → 分块 → 可检索权限查询”，随后事务回滚，没有留下测试业务数据。

## 面试表达

> 我没有把用户上传文件直接并入公共医学RAG，而是设计了双通道入库。私人资料绑定`owner_user_id`并标记为`user_provided`，只能由本人检索；公共资料只能由管理员上传，经过预览和审核后才从`unverified`变为`verified_authoritative`。入库过程包含文件校验、SHA-256去重、安全落盘、PDF/TXT/Markdown解析、带重叠的结构化切块，以及入库任务审计。这样既支持个人病历上下文，又避免普通用户污染公共知识库。文本块已保留页码、章节、版本和来源，为下一阶段BM25、向量检索、Rerank和答案引用提供统一数据底座。

## 当前边界

- 文本块已经在阶段6接入BM25，并提供Milvus向量同步与混合检索；详见`STAGE6_HYBRID_RETRIEVAL.md`。
- 扫描版PDF尚未加入OCR，无法提取文字时会明确标记失败。
- 当前“权威”表示经过系统管理员审核；生产医疗系统还需要医学专家审核流程、来源白名单、版本过期策略和合规审计。
- 健康档案已保存并具有授权开关，尚未注入问答Prompt；应在后续个性化检索阶段只读取明确授权的字段。
