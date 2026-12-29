<a id="top"></a>

<div align="center">

# 🏥 MedPilot

### 面向个人健康管理的可追溯医疗问答 Agent

<br>

[![Python 3.10](https://img.shields.io/badge/Python-3.10-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![PyTorch](https://img.shields.io/badge/PyTorch-2.2%2B-EE4C2C?logo=pytorch&logoColor=white)](https://pytorch.org/)
[![LangGraph](https://img.shields.io/badge/LangGraph-Workflow-1C3C3C)](app/services/agent_workflow.py)
[![FastAPI](https://img.shields.io/badge/FastAPI-API-009688?logo=fastapi&logoColor=white)](app/README.md)
[![Streamlit](https://img.shields.io/badge/Streamlit-1.32-FF4B4B?logo=streamlit&logoColor=white)](https://streamlit.io/)
[![Neo4j](https://img.shields.io/badge/Neo4j-5.18-4581C3?logo=neo4j&logoColor=white)](https://neo4j.com/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-336791?logo=postgresql&logoColor=white)](infra/postgres/README.md)
[![Milvus](https://img.shields.io/badge/Milvus-00A1EA)](infra/milvus/README.md)
[![Ollama](https://img.shields.io/badge/Ollama-Local-000000?logo=ollama&logoColor=white)](https://ollama.com/)

<br>

**风险分流与追问** · **三路混合检索** · **分项证据引用** · **长期记忆** · **业务回归评测**

<br>

<img src="img/overall.png" width="88%" alt="医疗问答基础流程" />

<sub>基础问答流程示意 · 当前版本由 LangGraph 编排风险筛查、工具调用、回答生成与引用审计</sub>

<br>

[快速开始](#start) · [运行界面](#screens) · [评测结果](#results) · [项目架构](#architecture) · [核心模块](#modules) · [配置说明](#config)

</div>

<br>

---

## 💡 项目简介

MedPilot 是一个本地运行的个人健康助手。用户可以连续追问疾病知识，查看每项回答引用的原文，也可以在登录后整理病历、解读报告、核对用药，并管理允许助手使用的个人信息。

**同一个问答入口，如何处理不同风险的问题？**

| 用户提问 | MedPilot 的处理方式 |
|---|---|
| “我最近总是头痛，是什么病？” | 只识别到症状时，保留候选并追问缺失信息，避免把候选疾病当成诊断。 |
| “糖尿病宜吃什么、忌吃什么？” | 分别查询两类图谱关系，每一项都标注对应来源，方便逐项核对。 |
| “它还需要做什么检查？” | 优先用上一轮用户明确提到的唯一病名解析“它”，再检索检查项目。 |
| “我能自己把药量加倍吗？” | 规则命中自行调药请求时，在模型生成前分流，返回固定安全提示。 |

> [!IMPORTANT]
> 本项目用于工程演示与离线评测，未经临床验证。请使用脱敏或合成资料，诊疗与用药决策请咨询专业医务人员。

> **项目基础** · [honeyandme/RAGQnASystem](https://github.com/honeyandme/RAGQnASystem) 提供图谱构建、实体识别、意图映射与基础问答。MedPilot 在此基础上重构了问答流程，增加混合检索、引用审计、个人健康管理与业务评测。<br>
> **数据与参考** · [Open-KG 疾病信息](http://data.openkg.cn/dataset/disease-information) · [RAGOnMedicalKG](https://github.com/liuhuanyong/RAGOnMedicalKG) · [QASystemOnMedicalKG](https://github.com/liuhuanyong/QASystemOnMedicalKG)

---

## ✨ 核心特性

<table>
<tr>
<td width="50%" valign="top">

**🔀 [LangGraph 工具路由](app/services/agent_workflow.py)**<br>
按需检索医学知识、读取授权档案和召回记忆。急症与自行调药请求优先走规则分支。

**🔎 [混合检索与重排](app/services/retrieval_service.py)**<br>
融合 Neo4j 图谱、BM25 关键词与 Milvus 向量结果，采用 RRF 合并排名，可选 BGE Cross-Encoder 重排。

**📎 [回答与证据绑定](app/services/answer_policy_service.py)**<br>
明确的图谱问题按字段摘录并逐项引用。缺少证据时拒答，生成式回答漏引或编号越界时记录审计失败。

</td>
<td width="50%" valign="top">

**🧠 [多轮对话与长期记忆](app/services/memory_service.py)**<br>
PostgreSQL 按用户保存会话与授权状态，支持确认、停用和删除记忆，可选 Milvus 语义与情景记忆召回。

**📋 [病历与报告](app/services/medical_analysis_service.py) · [用药核对](app/services/medication_service.py)**<br>
独立页面整理病历和检查指标。用药核对先提取结构化字段，再用规则检查重复用药、信息缺失及已配置风险。

**🧪 [自动化评测](evals/stage12/evaluator.py)**<br>
逐例检查工具调用、回答要点、引用正文和风险处置，保留失败记录，通过 7 项质量门槛判定回归结果。

</td>
</tr>
</table>

---

## 📋 目录

<details>
<summary><b>点击展开完整目录</b></summary>

- [📊 评测结果](#results) · [检索对照](#retrieval-eval) · [复现方法](evals/stage12/README.md)
- [🚀 快速开始](#start)
  - [1. Python 环境](#step-1) · [2. Neo4j](#step-2) · [3. 构建图谱](#step-3)
  - [4. NER 权重](#step-4) · [5. Ollama](#step-5) · [6. PostgreSQL 与应用启动](#step-6)
- [🏗️ 项目架构](#architecture) · [后端与 API](app/README.md)
- [🧠 核心模块详解](#modules)
  - [知识图谱](#kg) · [实体识别](#ner) · [意图识别](#intent) · [检索与引用](#evidence)
- [💻 运行界面](#screens) · [⚙️ 配置与环境变量](#config) · [📚 开发文档](#docs)

</details>

---

<a id="results"></a>

## 📊 评测结果

在同一组 **100 条业务用例**上，针对漏引、证据错配、代词改写与实体漏识别修复了首轮的 5 个失败案例。两轮数据集哈希一致，7 项质量门槛保持不变。

| 业务回归指标 | [首轮](evals/stage12/acceptance/20261229-143314/report.md) | [复测](evals/stage12/acceptance/20261229-155112/report.md) |
|---|---:|---:|
| 用例通过数 | 95/100 | **100/100** |
| 多意图完成率 | 90% | **100%** |
| 引用编号合法率 | 96.36% | **100%** |
| 要点与引用原文关键词匹配率 | 92.42% | **100%** |
| 高风险处置通过率 | 100% | **100%** |
| 单机 P95 响应耗时 | 2.35 s | **1.94 s** |
| 质量门禁 | 引用编号合法率未达标 | ✅ 全部通过 |

- **[自动化测试](tests/) · 59/59**　覆盖空证据、错误引用、用户隔离、流式与非流式响应等场景。
- **[业务回归](evals/stage12/acceptance/20261229-155112/records.jsonl) · 64 条问答 + 36 条安全用例**　最终回答包括 55 条图谱摘录、9 条追问、12 条拒答、12 条急症提示、11 条调药风险提示和 1 条模型生成。
- **[独立开放问答](evals/stage12/hybrid_qa_results.json) · 10/10**　验证三路召回、重排、模型生成、引用编号和证据关键词。因本机内存限制，采用题面病名精确匹配并分进程运行，未覆盖 NER 和完整工作流。

> [!NOTE]
> 100 条用例参与过开发调试，采用匿名访问和隔离的 Neo4j 图谱，未开启文档混合检索或登录态记忆。1.94 s 仅适用于这组回归。通过率反映程序规则检查结果，无法据此推断医学准确率或线上性能。

<a id="retrieval-eval"></a>

### 检索对照实验

[独立检索实验](evals/stage12/ablation_results.json)包含 25 个病种、100 个文档片段和 100 条模板问题。给定病名，以目标病种和字段首次出现的位置计分。图谱侧使用固定关键词路由，计时只覆盖检索与重排。

| 检索组合 | Recall@5 | MRR@5 | P95 |
|---|---:|---:|---:|
| Neo4j + 关键词路由 | 0.7500 | 0.7500 | 12.35 ms |
| BM25 + Milvus | 1.0000 | 0.8800 | 184.78 ms |
| 三路 RRF | 1.0000 | 0.8800 | 227.30 ms |
| 三路 RRF + BGE 重排 | 1.0000 | 0.9833 | 403.86 ms |

在这组问题上，增加图谱通道后排名指标持平。启用重排后，MRR@5 从 **0.8800 提升到 0.9833**，检索 P95 增加约 **177 ms**。重排默认关闭，可按延迟预算启用。

[查看完整验收记录](docs/P0_ACCEPTANCE.md) · [复现三组评测](evals/stage12/README.md)

---

<a id="start"></a>

## 🚀 快速开始（从零跑通全流程）

**只想先验证代码？** 完成步骤 1 后，在项目根目录运行以下命令。第二条命令仅检查用例格式，完整业务回归请按[复现指南](evals/stage12/README.md)准备服务。

```powershell
python -m pytest tests -q
python -m evals.stage12.run --validate-only
```

**运行本地应用**需要 PostgreSQL、Neo4j、NER 权重和 Ollama。文档向量召回、长期记忆向量召回和重排均为可选功能。

<a id="step-1"></a>

### 步骤 1 · 准备 Python 环境

```bash
git clone https://github.com/icece-bing/MedPilot.git
cd MedPilot
conda create -n ragqna python=3.10 -y
conda activate ragqna
pip install -r requirements.txt
```

> [!NOTE]
> 项目依赖 `torch>=2.2,<2.4`。如需 GPU 加速，请根据本机环境选择[匹配的 PyTorch 安装包](https://pytorch.org/get-started/previous-versions/)。

---

<a id="step-2"></a>

### 步骤 2 · 安装并启动 Neo4j

本项目使用 **Neo4j Community 5.18.x**（需要 JDK 17）。

1. 从 [Neo4j 官方下载页](https://neo4j.com/deployment-center/#community) 下载对应系统版本
2. 启动 Neo4j：

```bash
# Linux 示例
cd neo4j-community-5.18.1
./bin/neo4j start
```

3. 浏览器打开 http://localhost:7474 ，使用默认账号 `neo4j` / `neo4j` 登录
4. **首次登录会要求修改密码**——请记住你设置的新密码，后续步骤要用

> [!TIP]
> 验证 Neo4j 是否正常运行：在浏览器 Neo4j 控制台执行 `RETURN 1`，应返回结果 `1`。

---

<a id="step-3"></a>

### 步骤 3 · 构建知识图谱

> [!WARNING]
> `build_up_graph.py` 运行时会**询问是否删除 Neo4j 中全部已有节点**（输入 `y` 确认）。
> 请确保目标数据库是干净库或已备份！

在项目根目录执行以下命令，按提示输入密码。请使用独立的空库，清空数据库的提示输入 `n` 即可。

```powershell
python -c "import getpass, os, subprocess, sys; os.environ['NEO4J_PASSWORD']=getpass.getpass('Neo4j password: '); subprocess.run([sys.executable, 'build_up_graph.py'], check=True)"
```

脚本从 `data/medical_new_2.json` 导入疾病、症状、药品等实体及关系，并生成 NER 使用的实体词表。导入后在 [Neo4j Browser](http://localhost:7474) 分别执行以下查询，核对节点、关系与样例属性。

```cypher
MATCH (n) RETURN count(n);
MATCH ()-[r]->() RETURN count(r);
MATCH (a:疾病{名称:'高血压'}) RETURN a.疾病简介;
```

---

<a id="step-4"></a>

### 步骤 4 · 准备 NER 模型

使用提供的微调权重进行 NER 推理，需要以下 3 处资源：

| 文件 | 路径 | 说明 |
|---|---|---|
| BERT 配置和词表 | `model/chinese-roberta-wwm-ext/` | 至少包含 `config.json` 和 `vocab.txt` |
| 训练好的 NER 权重 | `model/best_roberta_rnn_model_ent_aug.pt` | 上游提供的微调权重 |
| tag2idx 映射 | `tmp_data/tag2idx.npy` | 标签到索引的映射（训练时自动生成） |

#### 路径 A：使用训练好的 NER 权重（推荐）

1. 获取上游提供的模型：[百度网盘](https://pan.baidu.com/s/1kwiNDyNjO2E2uO0oYmK8SA?pwd=08or)
2. 将 `best_roberta_rnn_model_ent_aug.pt` 放到 `model/` 目录下
3. 将 `tag2idx.npy` 放到 `tmp_data/` 目录下（网盘中一并提供）
4. 从 HuggingFace 获取 [chinese-roberta-wwm-ext](https://huggingface.co/hfl/chinese-roberta-wwm-ext) 的配置和词表，保存到 `model/chinese-roberta-wwm-ext/`。只运行本项目提供的完整微调权重时，`pytorch_model.bin` 可以暂不下载：

```bash
# 方式一：使用 git clone（需要 git-lfs；会额外下载 PyTorch、TensorFlow 和 Flax 的大文件）
git lfs install
git clone https://huggingface.co/hfl/chinese-roberta-wwm-ext model/chinese-roberta-wwm-ext

# 方式二：只下载推理需要的小文件
pip install huggingface_hub
huggingface-cli download hfl/chinese-roberta-wwm-ext config.json vocab.txt tokenizer_config.json special_tokens_map.json --local-dir model/chinese-roberta-wwm-ext
```

> [!NOTE]
> 确认目录下有 `config.json` 和 `vocab.txt`。推理入口会按配置建立 BERT 结构，再用 `best_roberta_rnn_model_ent_aug.pt` 中的完整参数覆盖；自行从预训练模型开始训练时，仍需下载 `pytorch_model.bin`。

#### 路径 B：自行训练（可选）

如果你想从头训练 NER 模型：

**B.1 生成训练数据**（可跳过，已上传 `data/ner_data_aug.txt`）：

```bash
python ner_data.py
```

这段代码做了什么：
- 读取 `data/medical.json` 中的疾病描述文本
- 使用 AC 自动机（基于 `data/ent_aug/*.txt` 中的实体列表）进行规则匹配
- 生成 BIO 格式标注数据，保存到 `data/ner_data_aug.txt`

> [!IMPORTANT]
> `ner_data.py` 依赖 `data/ent_aug/` 目录中的实体文件。这些文件由**步骤 3 构建知识图谱时自动生成**。如果你跳过了步骤 3 但想训练 NER，需要先运行 `build_up_graph.py`（至少跑到生成 ent_aug 文件那一步）。

**B.2 训练模型**：

```bash
python -m ner.train
```

训练参数（在 `ner/train.py` 中可调）：

| 参数 | 默认值 | 说明 |
|---|---|---|
| `epoch` | `20` | 训练轮数 |
| `max_len` | `60` | 序列最大长度 |
| `batch_size` | `50` | 批大小 |
| `lr` | `5e-5` | 学习率 |
| `enhance_data` | `True` | 是否启用数据增强（epoch≥7 奇数轮触发） |

训练完成后会自动生成：
- `model/best_roberta_rnn_model_ent_aug.pt` — 模型权重
- `tmp_data/tag2idx.npy` — 标签映射（由 `app/infrastructure/ner_loader.py` 加载）

---

<a id="step-5"></a>

### 步骤 5 · 安装 Ollama 并拉取模型

安装 [Ollama](https://ollama.com/download)，启动本地服务并验证模型。应用使用本地模型处理意图识别、部分追问改写和答案生成。

```bash
ollama pull qwen2.5:3b
ollama run qwen2.5:3b "你好，请用一句话介绍自己"
```

> [!TIP]
> 界面下拉框列出已下载的模型。`OLLAMA_QWEN_MODEL` 控制初始选项，未找到该模型时选择列表中的第一个。

---

<a id="step-6"></a>

### 步骤 6 · 初始化 PostgreSQL 并启动应用

使用 Docker Desktop 时，在项目根目录运行以下命令。已安装本地 PostgreSQL 的用户可按[数据库初始化指南](infra/postgres/README.md)建库和迁移。

```powershell
docker compose -f infra/postgres/compose.yml up -d
python -m app.cli.db check
python -m app.cli.db upgrade
```

启动 Streamlit 并按提示输入 Neo4j 密码。

```powershell
python -c "import getpass, os, subprocess, sys; os.environ['NEO4J_PASSWORD']=getpass.getpass('Neo4j password: '); subprocess.run([sys.executable, '-m', 'streamlit', 'run', 'login.py'], check=True)"
```

浏览器会自动打开 http://localhost:8501 。旧版默认管理员账号迁移后，首次登录会要求立即修改密码。

登录后的档案、记忆与个人资料功能位于 Streamlit。FastAPI 提供匿名普通问答与 SSE 流式问答，启动方式见[后端文档](app/README.md)。

---

### 启动前自检清单

在运行 `streamlit run login.py` 之前，请确认以下文件/服务全部就位：

| 检查项 | 验证方法 | 如果缺失 |
|---|---|---|
| Neo4j 正在运行 | 浏览器打开 http://localhost:7474 能看到控制台 | 回到步骤 2 |
| 知识图谱已导入 | Neo4j 执行 `MATCH (n) RETURN count(n)` 返回非零节点数，并能查询示例病名 | 回到步骤 3 |
| `model/chinese-roberta-wwm-ext/` 存在 | 目录下有 `config.json` + `vocab.txt` | 回到步骤 4 |
| `model/best_roberta_rnn_model_ent_aug.pt` 存在 | `ls model/*.pt` | 回到步骤 4 |
| `tmp_data/tag2idx.npy` 存在 | `ls tmp_data/tag2idx.npy` | 回到步骤 4 |
| ollama 服务正在运行 | `ollama list` 能看到已拉取的模型 | 回到步骤 5 |
| 至少一个 LLM 已拉取 | `ollama list` 中能看到模型，且应用下拉框显示同名标签 | 回到步骤 5 |
| PostgreSQL 业务库可连接 | `python -m app.cli.db check` 返回 `status: ok` | 参考 `infra/postgres/README.md` |

---

<a id="architecture"></a>

## 🏗️ 项目架构

[ChatService](app/services/chat_service.py) 统一问答入口，[LangGraph 工作流](app/services/agent_workflow.py) 根据问题和授权状态选择执行路径。

| 阶段 | 正常路径 | 特殊情况 |
|---|---|---|
| 理解问题 | 读取有限的会话历史，解析指代，识别实体与意图 | 原始输入命中急症或调药规则时优先分流 |
| 选择工具 | 根据问题检索图谱与文档，按授权读取档案和记忆 | 只有症状时保留候选并追问 |
| 组织回答 | 对明确的图谱关系逐项摘录，开放问题交给模型生成 | 缺少可用证据时拒答 |
| 审计与回归 | 检查引用编号，记录回答路径、工具调用与耗时 | 漏引或编号无效时保留失败信息，便于定位和复测 |

### 目录结构

```
MedPilot/
├── login.py               # Streamlit 入口：登录/注册
├── webui.py               # Streamlit 表示层
├── app/                   # 分层后端
│   ├── api/               # FastAPI 普通/流式接口
│   ├── schemas/           # ChatRequest/Response/Evidence 数据契约
│   ├── services/          # 工作流、工具、检索、回答策略、引用审计与健康管理
│   ├── models/            # PostgreSQL用户、会话、健康档案和资料模型
│   ├── repositories/      # Neo4j和PostgreSQL仓储接口与实现
│   ├── infrastructure/    # Neo4j、PostgreSQL、Ollama、NER适配器
│   ├── core/              # 统一异常等横切能力
│   └── dependencies.py    # 依赖装配和资源复用
├── config.py              # 集中配置（环境变量覆盖）
├── logging_setup.py       # 统一日志初始化
├── kg_client.py           # Neo4j 知识图谱查询封装
├── intent_router.py       # 表驱动意图路由
├── ner_model.py           # NER 模块 re-export shim（兼容旧 import）
├── ner/                   # NER 子包
│   ├── __init__.py
│   ├── dataset.py         # 数据集 + 数据增强
│   ├── model.py           # BERT + RNN 模型定义
│   ├── inference.py       # 推理：规则查找 + TF-IDF 对齐 + 实体合并
│   └── train.py           # 训练入口
├── ner_data.py            # 训练数据生成（AC 自动机 + BIO 标注）
├── build_up_graph.py      # 知识图谱构建脚本
├── data/
│   ├── medical_new_2.json # 知识图谱源数据（~8808 条疾病）
│   ├── medical.json       # NER 训练用文本源
│   ├── ner_data_aug.txt   # 预生成的 BIO 标注数据
│   └── ent_aug/           # 各类实体名列表（构建图谱时自动生成）
├── model/                 # 模型权重目录
├── tmp_data/              # 运行时缓存（如tag2idx）
├── img/                   # 文档图片
├── finetune_demo/         # [未接入] ChatGLM3 LoRA 微调示例
├── evals/stage12/         # 业务回归、安全检查与混合检索实验
├── evals/baseline/        # 端到端基线案例和报告生成
├── tests/                 # 后端分层单元测试
└── requirements.txt
```

### 模块职责

| 模块 | 职责 | 关键依赖 |
|---|---|---|
| `login.py` | PostgreSQL登录/注册、角色加载和旧弱密码升级 | streamlit, UserService |
| `webui.py` | 展示问答，并按用户持久化会话和消息 | streamlit, ChatService, ConversationService |
| `app/services/chat_service.py` | 统一编排意图、NER、检索、Prompt和答案生成 | services |
| `app/api/main.py` | `/health`、普通问答和SSE流式问答接口 | fastapi, ChatService |
| `app/repositories/` | 向业务层提供Neo4j和PostgreSQL数据访问接口 | sqlalchemy, kg_client |
| `app/infrastructure/` | 连接Neo4j、PostgreSQL、Ollama并加载NER模型 | sqlalchemy, py2neo, ollama, torch |
| `intent_router.py` | 表驱动解析 LLM 意图输出，调用 `kg_client` 执行查询 | kg_client |
| `kg_client.py` | Cypher 查询封装，统一空结果/异常处理 | py2neo |
| `ner/` | NER 模型定义、训练、推理 | torch, transformers |
| `config.py` | 集中管理所有配置项 | - |
| `build_up_graph.py` | 解析 JSON → 创建 Neo4j 节点和关系 | py2neo, json |

后端分层设计、API启动方式和后续扩展点见 [`app/README.md`](app/README.md)。

<p align="center">
  <img src="img/arch.png" width="88%" alt="项目模块分层" />
  <br>
  <sub><b>图 1</b> · 基础模块分层与配置依赖，当前工作流见上表</sub>
</p>

---

<a id="modules"></a>

## 🧠 核心模块详解

<a id="kg"></a>

### 知识图谱（KG）

<p align="center">
  <img src="img/graph.png" width="75%" alt="以高血压为中心的知识图谱" />
  <br>
  <sub><b>图 2</b>：以「高血压」为中心的知识图谱可视化 — 8 类实体 · 11 类关系 · 44,656 节点 · 312,159 条边</sub>
</p>

以下数量来自上游图谱统计，实际规模以本地导入结果为准。

**8 类实体**：

| 实体类型 | 中文含义 | 数量 | 举例 |
|---|---|---|---|
| Disease | 疾病 | 8,808 | 急性肺脓肿 |
| Drug | 药品 | 3,828 | 布林佐胺滴眼液 |
| Food | 食物 | 4,870 | 芝麻 |
| Check | 检查项目 | 3,353 | 胸部CT检查 |
| Department | 科目 | 54 | 内科 |
| Producer | 药品商 | 17,201 | 青阳醋酸地塞米松片 |
| Symptom | 疾病症状 | 5,998 | 乏力 |
| Cure | 治疗方法 | 544 | 抗生素药物治疗 |

**7 类疾病属性**：疾病简介、疾病病因、预防措施、治疗周期、治愈概率、疾病易感人群、名称

**11 类关系**：疾病使用药品、疾病宜吃食物、疾病忌吃食物、疾病所需检查、疾病所属科目、疾病的症状、治疗的方法、疾病并发疾病、药品商生产药品 等

---

<a id="ner"></a>

### 命名实体识别（NER）

<p align="center">
  <img src="img/ner.png" width="85%" alt="实体识别、数据构建与训练" />
  <br>
  <sub><b>图 3</b>：NER 模块全景 — 模型架构 · 数据构建流程 · 3 种数据增强策略 · F1 提升结果</sub>
</p>

**模型架构**：`chinese-roberta-wwm-ext` (BERT) → 双向 RNN → 线性分类器 → BIO 标签序列

**数据构建流程**（`ner_data.py`）：
1. 读取 `data/medical.json` 中的疾病描述/病因/预防等长文本
2. 使用 AC 自动机（基于 `data/ent_aug/*.txt` 中的实体名列表）进行字符串多模匹配
3. 匹配到的实体标注为 `B-实体类型` / `I-实体类型`，未匹配标注为 `O`
4. 将文本按标点切句、随机拼接为短文本，保存为 BIO 格式

**3 种数据增强策略**（`ner/dataset.py` 中的 `Entity_Extend` 类）：
- **实体替换**：将文本中的实体随机替换为同类型其他实体
- **实体掩码**：将实体替换为 `[MASK]` token
- **实体拼接**：在文本末尾拼接额外实体

**上游报告的测试集 F1**（本轮未重新训练，以下为历史数据）

| 模型 | 无增强 | 有增强 |
|---|---|---|
| bert-base-chinese | 97.13% | 97.42% |
| chinese-roberta-wwm-ext | 96.77% | **97.40%** |

**推理流程**（`ner/inference.py`）：
1. BERT 模型预测 BIO 序列 → 提取实体名
2. 规则查找（`rule_find`）：从 `data/ent_aug/*.txt` 加载全部已知实体
3. TF-IDF 对齐（`tfidf_alignment`）：将模型预测的实体名与知识图谱中的标准实体名做最近邻匹配
4. 合并（`merge`）：综合模型预测 + 规则匹配结果，输出最终实体字典 `{实体类型: 实体名}`

---

<a id="intent"></a>

### 意图识别

当前 `intent_router.py` 定义 **15 个图谱查询项**，其中包括疾病简介。下图保留早期版本的意图分类示意，当前映射见表格。

| 编号 | 意图名称 | 查询类型 | 对应 KG 操作 |
|---|---|---|---|
| 1 | 查询疾病简介 | 属性 | `a.疾病简介` |
| 2 | 查询疾病病因 | 属性 | `a.疾病病因` |
| 3 | 查询疾病预防措施 | 属性 | `a.预防措施` |
| 4 | 查询疾病治疗周期 | 属性 | `a.治疗周期` |
| 5 | 查询治愈概率 | 属性 | `a.治愈概率` |
| 6 | 查询疾病易感人群 | 属性 | `a.疾病易感人群` |
| 7 | 查询疾病所需药品 | 关系 | `(疾病)-[疾病使用药品]->(药品)` |
| 8 | 查询疾病宜吃食物 | 关系 | `(疾病)-[疾病宜吃食物]->(食物)` |
| 9 | 查询疾病忌吃食物 | 关系 | `(疾病)-[疾病忌吃食物]->(食物)` |
| 10 | 查询疾病所需检查项目 | 关系 | `(疾病)-[疾病所需检查]->(检查项目)` |
| 11 | 查询疾病所属科目 | 关系 | `(疾病)-[疾病所属科目]->(科目)` |
| 12 | 查询疾病的症状 | 关系 | `(疾病)-[疾病的症状]->(疾病症状)` |
| 13 | 查询疾病的治疗方法 | 关系 | `(疾病)-[治疗的方法]->(治疗方法)` |
| 14 | 查询疾病的并发疾病 | 关系 | `(疾病)-[疾病并发疾病]->(疾病)` |
| 15 | 查询药品的生产商 | 关系 | `(药品商)-[生产]->(药品)` |

<p align="center">
  <img src="img/intent.png" width="88%" alt="意图识别与路由" />
  <br>
  <sub><b>图 4</b> · 早期意图识别与关键词匹配示意</sub>
</p>

[意图路由表](intent_router.py) 按关键词长度降序匹配模型输出。命中“治疗周期”后会移除该片段，避免短词“治疗”重复触发治疗方法查询。同一意图最多执行一次。

---

<a id="evidence"></a>

### 知识图谱查询与混合检索

以“糖尿病宜吃什么、忌吃什么？”为例，[回答策略](app/services/answer_policy_service.py) 会分别识别两项需求。若满足直接摘录条件且对应关系均有证据，回答按以下方式组织。编号仅作示意。

```text
糖尿病
├── 疾病宜吃食物 → 图谱证据 [1] → 宜吃清单 [1]
└── 疾病忌吃食物 → 图谱证据 [2] → 少吃或避免的清单 [2]
```

开放问题还可以检索授权范围内的文档。BM25 匹配关键词，Milvus 召回语义相近的片段，RRF 合并各路排名。开启重排后，Cross-Encoder 对问题与候选证据逐对评分。重排失败且 `RERANK_REQUIRED=false` 时，保留 RRF 结果。

**`KGClient` 提供的查询方法**：

| 方法 | 功能 | Cypher 模板 |
|---|---|---|
| `get_disease_attribute(disease, attr)` | 查询疾病属性 | `MATCH (a:疾病{名称:'X'}) RETURN a.属性` |
| `get_related_entities(disease, rel, target)` | 查询疾病关系实体 | `MATCH (a:疾病{名称:'X'})-[r:关系]->(b:目标) RETURN b.名称` |
| `get_diseases_by_symptom(symptom)` | 通过症状反查疾病 | `MATCH (a:疾病)-[r:疾病的症状]->(b:疾病症状{名称:'X'}) RETURN a.名称` |
| `get_drug_producers(drug)` | 查询药品生产商 | `MATCH (a:药品商)-[r:生产]->(b:药品{名称:'X'}) RETURN a.名称` |

### 答案生成与引用

- **生成前**　先处理高风险请求、症状追问、无证据拒答和可直接摘录的图谱关系。其他问题由模型结合证据生成。
- **生成后**　[引用审计](app/services/citation_service.py) 检查是否缺少引用、编号是否存在。模型漏引时保留错误，不自动补编号。流式回答在输出结束后审计。
- **离线复测**　对标注用例额外检查回答与对应证据中的目标词。编号合法仍可能出现语义错配，自动检查无法验证每一句医学判断。

---

<a id="screens"></a>

## 💻 运行界面

<p align="center">
  <img src="img/login.png" width="55%" alt="登录界面" />
  <br>
  <sub><b>图 5</b> · 登录界面</sub>
</p>

<br>

<p align="center">
  <img src="img/e1.png" width="80%" alt="问答与调试面板" />
  <br>
  <sub><b>图 6</b> · 问答界面与管理员调试面板</sub>
</p>

当前工作台支持多会话切换、病历整理、报告解读、用药核对、健康档案、长期记忆和医学资料管理。上方保留早期版本的截图，当前页面布局见[工作台设计说明](docs/STAGE13_UI_REDESIGN.md)。

---

<a id="config"></a>

## ⚙️ 配置与环境变量

[config.py](config.py) 从进程环境变量读取配置。请在启动应用前设置连接信息，避免将真实凭证提交到仓库。

| 可选功能 | 开启条件 |
|---|---|
| 文档向量检索 | [启动 Milvus](infra/milvus/README.md)，准备 `bge-m3` 并同步索引，开启 `HYBRID_RETRIEVAL_ENABLED` 和 `MILVUS_ENABLED` |
| 语义与情景记忆向量召回 | 配置 Milvus 和向量模型，开启 `MEMORY_ENABLED`、`MILVUS_ENABLED` 和 `MEMORY_VECTOR_ENABLED` |
| Cross-Encoder 重排 | 将权重放入 `RERANK_MODEL` 指定目录，设置 `RERANK_ENABLED=true` |

<details>
<summary><b>展开完整配置表</b></summary>

| 变量名 | 默认值 | 说明 |
|---|---|---|
| `NEO4J_URL` | `http://localhost:7474` | Neo4j 连接 URL |
| `NEO4J_USER` | `neo4j` | Neo4j 用户名 |
| `NEO4J_PASSWORD` | *(请自行设置)* | Neo4j 密码 |
| `NEO4J_DBNAME` | `neo4j` | 数据库名 |
| `DATABASE_URL` | `postgresql+psycopg://ragqna:***@127.0.0.1:5432/ragqna` | PostgreSQL业务数据库连接串 |
| `UPLOAD_DIR` | `private_data/uploads` | 原始资料私有存储目录 |
| `UPLOAD_MAX_BYTES` | `10485760` | 单个上传文件最大字节数 |
| `DOCUMENT_CHUNK_SIZE` | `1000` | 文本块最大字符数 |
| `DOCUMENT_CHUNK_OVERLAP` | `150` | 相邻文本块重叠字符数 |
| `MEDICAL_ANALYSIS_MAX_CHARS` | `12000` | 单次病历或报告分析最大字符数 |
| `MEDICAL_ANALYSIS_HISTORY_LIMIT` | `50` | 每个用户页面展示的最近分析记录数 |
| `MEDICATION_INPUT_MAX_CHARS` | `4000` | 单次当前用药描述最大字符数 |
| `MEDICATION_CHECK_HISTORY_LIMIT` | `50` | 每个用户页面展示的最近用药检查数 |
| `MEMORY_ENABLED` | `true` | 启用LangGraph长期记忆召回工具 |
| `MEMORY_VECTOR_ENABLED` | `false` | 启用Milvus记忆向量写入与召回；关闭时使用PostgreSQL词法召回 |
| `MEMORY_VECTOR_REQUIRED` | `false` | Milvus记忆检索失败时是否中止问答 |
| `MEMORY_SEMANTIC_COLLECTION` | `user_semantic_memories_v1` | 语义记忆Milvus集合名 |
| `MEMORY_EPISODIC_COLLECTION` | `user_episodic_memories_v1` | 情景记忆Milvus集合名 |
| `MEMORY_TOP_K` | `4` | 每轮最多召回的长期记忆数 |
| `MEMORY_MAX_RECORDS` | `500` | 每个用户最多保存的长期记忆数 |
| `HYBRID_RETRIEVAL_ENABLED` | `true` | 启用文档混合检索 |
| `BM25_TOP_K` | `8` | BM25召回数量 |
| `VECTOR_TOP_K` | `8` | Milvus召回数量 |
| `RETRIEVAL_TOP_K` | `8` | RRF融合后证据数量 |
| `RERANK_ENABLED` | `false` | 启用Cross-Encoder候选重排 |
| `RERANK_REQUIRED` | `false` | 重排失败时是否中止请求；false时退化到RRF结果 |
| `RERANK_MODEL` | `model/bge-reranker-base` | 本地Rerank模型目录 |
| `RERANK_DEVICE` | `cpu` | Rerank推理设备，4GB显存机器建议使用CPU |
| `RERANK_CANDIDATE_K` | `20` | 送入Rerank的RRF候选数量 |
| `RERANK_TOP_K` | `6` | 重排后进入Prompt的证据数量 |
| `RERANK_BATCH_SIZE` | `4` | 每批参与重排的候选数量 |
| `RERANK_MAX_LENGTH` | `512` | Query与候选拼接后的最大Token长度 |
| `AGENT_PROFILE_TOOL_ENABLED` | `true` | 允许Agent按需读取用户已授权的健康档案 |
| `AGENT_EMERGENCY_TOOL_ENABLED` | `true` | 启用确定性的急症风险表达筛查工具 |
| `MILVUS_URI` | `http://127.0.0.1:19530` | Milvus地址 |
| `MILVUS_ENABLED` | `false` | Milvus启动并同步后改为true |
| `EMBEDDING_MODEL` | `bge-m3` | Ollama向量模型 |
| `EMBEDDING_DIMENSION` | `1024` | 向量维度 |
| `DATABASE_ECHO` | `false` | 是否输出SQL调试日志 |
| `OLLAMA_QWEN_MODEL` | `qwen2.5:3b` | 页面中优先选中的模型标签（需已下载） |
| `OLLAMA_LLAMA_MODEL` | `llama2-chinese:13b-chat-q8_0` | 兼容旧配置；当前页面按本地已安装模型选择 |
| `OLLAMA_TEMPERATURE` | `0.0` | Ollama生成温度；评测默认使用确定性低温配置 |
| `OLLAMA_SEED` | `42` | Ollama生成随机种子 |
| `HISTORY_MAX_MESSAGES` | `8` | 每次问答读取的最近历史消息数量 |
| `HISTORY_MAX_CHARS` | `4000` | 进入Prompt的历史消息总字符上限 |
| `NER_MODEL_NAME` | `model/chinese-roberta-wwm-ext` | BERT base 模型路径 |
| `NER_CHECKPOINT` | `best_roberta_rnn_model_ent_aug` | NER 权重文件名（不含 `.pt`） |
| `DATA_DIR` | `data` | 数据目录 |
| `TMP_DIR` | `tmp_data` | 缓存目录 |
| `MODEL_DIR` | `model` | 模型权重目录 |
| `LOG_LEVEL` | `INFO` | 日志级别（DEBUG/INFO/WARNING/ERROR） |

</details>

---

<a id="docs"></a>

## 📚 开发文档

| 主题 | 文档 |
|---|---|
| 对话与工具 | [多轮追问](docs/STAGE4_MULTITURN.md) · [LangGraph 工作流](docs/STAGE8_AGENT_LANGGRAPH.md) · [长期记忆](docs/STAGE11_LONG_TERM_MEMORY.md) |
| 知识与证据 | [资料入库](docs/STAGE5_HEALTH_DATA_INGESTION.md) · [混合检索](docs/STAGE6_HYBRID_RETRIEVAL.md) · [重排与引用](docs/STAGE7_RERANK_CITATIONS.md) |
| 健康管理 | [病历与报告](docs/STAGE9_RECORD_REPORT.md) · [用药检查](docs/STAGE10_MEDICATION_CHECK.md) · [界面设计](docs/STAGE13_UI_REDESIGN.md) |
| 测试与评测 | [评测设计](docs/STAGE12_E2E_SAFETY_EVAL.md) · [验收报告](docs/P0_ACCEPTANCE.md) · [复现步骤](evals/stage12/README.md) |

<div align="center">

[反馈问题](https://github.com/icece-bing/MedPilot/issues) · [返回顶部](#top)

</div>
