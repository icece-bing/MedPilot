# 阶段7：Rerank与可追溯引用

## 目标

阶段6的RRF只使用每个召回通道中的名次，无法直接判断一段文本是否真正回答了用户问题。阶段7在RRF之后加入Cross-Encoder，并把最终证据转换成可以追踪、展示和校验的引用。

```text
Neo4j / BM25 / Milvus
          ↓
      RRF候选池 Top-20
          ↓
Cross-Encoder(query, candidate)
          ↓
      相关性重排 Top-6
          ↓
分配[S1]...[S6] + 来源元数据
          ↓
Prompt要求句末引用 → 回答引用审计 → 前端来源卡片
```

## Rerank做了什么

第一阶段召回追求“尽量不要漏掉相关证据”，因此会混入部分只包含相同关键词、但不能回答问题的文本。Cross-Encoder把用户问题和每条候选文本一起输入模型，让模型直接判断二者的相关程度。

- RRF保留20条候选，兼顾召回率。
- `BAAI/bge-reranker-base`对问题与候选文本成对打分。
- 按Rerank分数重新排序，只让前6条进入Prompt。
- 元数据保留RRF分数、重排前名次、Rerank分数和模型名，方便调试和测评。
- 模型异常且`RERANK_REQUIRED=false`时自动退化为RRF结果，并把状态记录为`unavailable:*`。

默认使用CPU，因为本机RTX 3050 Ti只有4GB显存，Ollama和NER也会占用显存。显存充足时可以把`RERANK_DEVICE`改为`cuda`。

## 可追溯引用

每条最终证据拥有稳定编号和结构化来源：

- `[S1]`等本轮引用编号；
- 文档标题、页码、来源机构、原始URL和版本；
- BM25/Milvus/Neo4j检索通道；
- 原始chunk ID、融合分数和Rerank分数；
- 私人资料或权威资料的可信等级。

Prompt要求每条医学事实在句末写出对应编号，例如：

```text
高血压患者应定期监测血压。[S1]
```

回答生成后，`CitationService`检查回答引用了哪些编号、编号是否存在于本轮证据，以及有证据并作出医学回答时是否完全没有引用。审计结果进入HTTP响应、Streamlit和PostgreSQL会话元数据；校验失败时所有用户都能看到提示。前端“回答依据与来源”按卡片显示对应文本、证据记录ID和原始来源链接。

## 模型准备

```powershell
python -m app.cli.rerank download --source modelscope
python -m app.cli.rerank check
```

也可以显式使用Hugging Face：

```powershell
$env:HF_ENDPOINT = "https://hf-mirror.com"
python -m app.cli.rerank download --source huggingface
```

验证完成后，启动应用前设置：

```powershell
$env:MILVUS_ENABLED = "true"
$env:RERANK_ENABLED = "true"
$env:RERANK_DEVICE = "cpu"
```

## 配置

```text
RERANK_ENABLED=false
RERANK_REQUIRED=false
RERANK_MODEL=model/bge-reranker-base
RERANK_DEVICE=cpu
RERANK_CANDIDATE_K=20
RERANK_TOP_K=6
RERANK_BATCH_SIZE=4
RERANK_MAX_LENGTH=512
```

`RERANK_REQUIRED=false`适合本地演示，模型故障时仍能返回RRF结果；生产环境希望问题显式暴露时可以改成`true`。

## 面试表达

> 混合召回阶段优化Recall，但RRF只融合名次，不能充分建模query与文档的交互。我在RRF后加入Cross-Encoder，对Top-20候选做二阶段精排，再选择Top-6进入Prompt。每条证据会分配稳定引用编号，并保留文档、页码、来源URL、检索通道和Rerank分数。生成后再校验回答是否引用了不存在的证据或遗漏引用，实现从答案到原始文本块的追溯。Rerank不可用时系统可以降级到RRF，并通过通道状态暴露故障。
