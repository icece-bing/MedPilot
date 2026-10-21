# 顺序 0：基座与测评基线

这个目录固定当前知识图谱问答链路的输入、过程和输出，供后续混合检索、记忆和 Agent 工作流与原系统做同题比较。

## 记录内容

每条案例记录：

1. 用户问题与期望实体、意图；
2. LLM 的原始意图识别文本；
3. BERT NER 最终实体；
4. Neo4j 返回并写入 prompt 的证据；
5. Ollama 最终回答；
6. 意图、实体、证据和回答检查结果；
7. 意图识别、检索和答案生成的分阶段耗时。

运行元数据还包含 Git commit、工作区修改清单、Python/依赖版本、模型权重哈希、测试集哈希和 Neo4j 节点/关系数量。密码不会写入报告。

测评入口与 Streamlit、FastAPI 共用 `app.services.chat_service.ChatService`，因此测到的是同一条后端业务链路。

## 案例设计

`cases.jsonl` 当前覆盖：

- 单疾病属性查询；
- 疾病到症状、药品、检查、治疗方法、饮食的关系查询；
- 一个问题包含多个意图；
- 根据症状反查疾病；
- 非医疗问题拒答；
- 知识库无实体时拒答；
- 两轮指代问题，用于稳定复现“页面显示历史，但模型没有使用历史”的缺口。

这些 expected 字段是**期望系统达到的行为**。基线失败不会被隐藏；失败案例正是后续改造要解决的问题。

## 运行

在项目根目录、`nlpthree` 环境中执行：

```powershell
python -m evals.baseline.run --validate-only
python -m evals.baseline.run --ask-neo4j-password
```

`--ask-neo4j-password` 使用 Python 的安全输入，不会把密码显示在终端，也不会写入命令历史或报告。如果已设置 `NEO4J_PASSWORD` 环境变量，可以直接运行：

```powershell
python -m evals.baseline.run
```

调试时先跑少量案例：

```powershell
python -m evals.baseline.run --ask-neo4j-password --limit 2
python -m evals.baseline.run --ask-neo4j-password --case-id single_intro_hypertension
python -m evals.baseline.run --ask-neo4j-password --skip-answer
```

结果写入 `evals/baseline/results/<时间戳>/`：

- `metadata.json`：版本、环境、模型和图谱规模；
- `records.jsonl`：逐例完整观测；
- `summary.json`：机器可读汇总；
- `report.md`：面试和人工阅读用报告；
- `results/LATEST`：最近一次运行目录名。

## 后续对比规则

新增模块后不要修改旧结果。使用相同的 `cases.jsonl` 重新运行，并至少比较：

- 实体完全匹配率；
- 意图完全匹配率；
- 有效证据取得率；
- 整体通过率；
- 平均和 P50/P95 延迟；
- 失败案例的错误类型。

扩充测试集时要生成新版本并记录哈希，避免用不同问题集直接比较两个百分比。
