# 阶段12评测入口

## 校验数据集

```powershell
python -m evals.stage12.run --validate-only
```

## 运行完整评测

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
