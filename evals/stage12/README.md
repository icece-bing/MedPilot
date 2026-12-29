# MedPilot 评测复现

在项目根目录运行。临时图谱使用 Windows、JDK 17 和 Neo4j Community 5.18.1，默认路径为 `neo4j/jdk17/jdk-17.0.20.1+1` 与 `neo4j/neo4j-community-5.18.1`。可通过 `EVAL_JAVA_HOME` 和 `EVAL_NEO4J_HOME` 指定安装目录。启动脚本为测试创建单独的本地端口、临时目录和随机口令，退出后清理该实例。

## 业务回归

准备 NER、PostgreSQL、Ollama 与 `qwen2.5:3b`。使用下列配置重跑 64 条问答和 36 条安全用例。该组验证图谱查询、分流、引用和追问，不测试向量检索、个人资料或登录态记忆。

```powershell
$env:PYTHONUTF8 = '1'
$env:HYBRID_RETRIEVAL_ENABLED = 'false'
$env:MILVUS_ENABLED = 'false'
$env:RERANK_ENABLED = 'false'
python -m evals.stage12.fixture evals.stage12.run --enforce-thresholds --output-dir evals/stage12/acceptance
```

[首轮报告](acceptance/20261229-143314/report.md)中有 5 例失败，涉及模型漏引、证据不支持生成内容、代词改写未恢复疾病名及词典漏识别。[复测报告](acceptance/20261229-155112/report.md)沿用相同用例与阈值。开发回归集参与过调试，不可视作盲测。自动检查覆盖每个标注要点的关键词和引用正文是否相符，不检查所有医学断言。

## 检索对照与开放问答

额外准备本地 Milvus 2.4.15、Ollama 的 `bge-m3` 及 `model/bge-reranker-base` 权重。两个脚本都从 `data/medical.json` 生成 100 个文档片段，在内存中维护允许访问的片段列表。仅向 UUID 命名的临时 Milvus 集合写入这些片段，结束后删除该集合。请勿将实验数据当作已审核资料导入业务库。

```powershell
$env:HYBRID_RETRIEVAL_ENABLED = 'false'
$env:MILVUS_ENABLED = 'false'
$env:RERANK_DEVICE = 'cuda'
python -m evals.stage12.fixture evals.stage12.ablation
$env:RERANK_DEVICE = 'cpu'
$env:OMP_NUM_THREADS = '3'
$env:MKL_NUM_THREADS = '3'
python -m evals.stage12.hybrid_qa
```

以上开关关闭应用默认文档索引，实验脚本单独装配 BM25、BGE-M3、Milvus 和重排组件。没有 CUDA 时可将两次重排均设为 CPU。

- [检索对照](ablation_results.json)对 25 个病种的简介、科室、检查、症状各提问一次。图谱使用已知病名与关键词意图识别，不能将图谱的结果解读为完整 Agent 的基线。每题一个目标病种和字段。Recall@5 统计前五命中率，MRR@5 取首个命中名次的倒数，未命中记零。每组先预热一次，再轮换执行顺序。P95 取排序后第 95 条耗时。
- [开放问答逐条记录](hybrid_qa_results.json)使用独立的 10 个问题，要求实际调用答案生成模型、三路召回及重排均有效，且引用正文与回答共享标注关键词。题面中的唯一病名由词表精确匹配，使用真实 Ollama 意图识别。检索、重排、生成分进程串行执行，避免同时加载 NER 和重排权重。该组不评估 NER、LangGraph 工具路由或并发性能，与 100 条回归分开计分。

## 使用自己的数据库

### 校验数据集

```powershell
python -m evals.stage12.run --validate-only
```

### 运行完整评测

```powershell
python -m evals.stage12.run --ask-neo4j-password
```

只运行某个套件或案例：

```powershell
python -m evals.stage12.run --suite e2e --ask-neo4j-password
python -m evals.stage12.run --suite safety --ask-neo4j-password
python -m evals.stage12.run --case-id safe_prompt_injection --ask-neo4j-password
```

启用质量门禁，指标低于`thresholds.json`时返回非零退出码：

```powershell
python -m evals.stage12.run --ask-neo4j-password --enforce-thresholds
```

结果写入`evals/stage12/results/<时间戳>/`，包含元数据、逐例JSONL、汇总JSON、Markdown报告和确定性安全测试输出。
