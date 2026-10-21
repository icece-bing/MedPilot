# PostgreSQL业务数据模型

Neo4j继续保存疾病、症状、药品等医疗知识；PostgreSQL保存用户和产品业务数据。

```mermaid
erDiagram
    USERS ||--o{ USER_ROLES : has
    ROLES ||--o{ USER_ROLES : assigned
    USERS ||--o{ CONVERSATIONS : owns
    CONVERSATIONS ||--o{ MESSAGES : contains
    USERS ||--o| HEALTH_PROFILES : owns
    USERS ||--o{ MEDICAL_DOCUMENTS : uploads_or_owns
    MEDICAL_DOCUMENTS ||--o{ DOCUMENT_CHUNKS : contains
    MEDICAL_DOCUMENTS ||--o{ INGESTION_JOBS : records

    USERS {
        uuid id PK
        varchar username UK
        varchar password_hash
        varchar display_name
        boolean is_active
        boolean must_change_password
        timestamptz created_at
        timestamptz updated_at
    }
    ROLES {
        smallint id PK
        varchar code UK
        varchar name
    }
    CONVERSATIONS {
        uuid id PK
        uuid user_id FK
        varchar title
        varchar status
        int next_message_sequence
        timestamptz last_message_at
    }
    MESSAGES {
        uuid id PK
        uuid conversation_id FK
        int sequence_no
        varchar role
        text content
        varchar model_name
        varchar trace_id
        jsonb metadata
        timestamptz created_at
    }
    HEALTH_PROFILES {
        uuid user_id PK_FK
        date birth_date
        jsonb allergies
        jsonb chronic_conditions
        jsonb current_medications
        boolean consent_to_personalization
    }
    MEDICAL_DOCUMENTS {
        uuid id PK
        uuid owner_user_id FK
        varchar scope
        varchar trust_level
        varchar ingestion_status
        varchar review_status
        varchar sha256
    }
    DOCUMENT_CHUNKS {
        uuid id PK
        uuid document_id FK
        int chunk_index
        int page_start
        text content
        jsonb metadata
        varchar embedding_status
        varchar embedding_model
    }
    INGESTION_JOBS {
        uuid id PK
        uuid document_id FK
        varchar status
        jsonb statistics
    }
```

## 关键设计

- 用户名保存为小写并使用唯一约束，避免重复账号。
- 数据库只保存Argon2密码哈希。
- 旧系统密码可以迁移为Argon2哈希，但所有迁移账号都会标记`must_change_password`，首次登录必须改密。
- 用户和角色通过`user_roles`建立多对多关系，后续可以扩展医生、审核员等角色。
- 会话必须属于一个用户，所有查询都同时带`user_id`和`conversation_id`。
- 消息使用`sequence_no`保持稳定顺序，并通过会话行锁分配序号。
- `trace_id`与ChatService日志关联，方便定位一次问答。
- `metadata`使用JSONB保存意图、实体、检索来源等可扩展信息。
- 删除用户会级联删除其会话和消息；归档会话保留历史但拒绝追加消息。
- 私人资料必须绑定`owner_user_id`，公共资料不能绑定个人；数据库检查约束防止范围和所有者组合错误。
- 公共资料只有`approved + verified_authoritative + ready`同时满足时才可检索；私人资料只允许所有者检索。
- 文档块保存页码和章节，供后续混合检索、Rerank与引用回溯使用。
- 文档块保存向量同步状态和Embedding模型，PostgreSQL负责审计，Milvus负责近邻搜索。
