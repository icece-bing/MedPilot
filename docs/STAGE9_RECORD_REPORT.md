# 阶段9：病历整理与报告解读

## 目标

阶段9新增两个面向个人医疗助理的能力：

1. **病历整理**：把零散的就诊记录重组为主诉、现病史、既往史、用药、检查、原文诊断、原文处置和时间线。
2. **报告解读**：从检查或检验报告中提取项目、数值、单位、报告参考范围、异常标记和报告原文结论，并生成通俗说明及可以向医生确认的问题。

这两个功能处理的是用户提交的资料，不把分析结果自动加入公共医学知识库，也不自动下诊断。

## 完整链路

```text
当前登录用户
  → 粘贴文本 / 上传 PDF、TXT、Markdown
  → 文件类型、大小、字符数校验
  → 文本提取（PDF保留页码，Markdown保留章节）
  → 构造带安全边界和固定Schema的Prompt
  → Ollama JSON模式生成
  → 服务端字段白名单、数量和长度规范化
  → 服务端生成统一Markdown
  → PostgreSQL按user_id持久化
  → 查看、下载或永久删除自己的历史结果
```

## 为什么使用结构化输出

如果让模型自由输出整篇Markdown，字段可能每次变化，页面很难稳定展示，也不方便后续做指标统计。现在模型必须返回固定JSON，代码只保留白名单字段，再由服务端生成Markdown。

优点：

- 字段稳定，便于展示、测试和后续导出；
- 原文数值、单位、参考范围可以分别保存和核对；
- 模型额外返回的未知字段不会进入最终结果；
- 可以逐字段做质量评测，例如数值保真率、关键字段召回率和幻觉率。

## 医疗边界

Prompt和结果页同时声明：

- 只提取原文明确提供的信息；
- 不猜测、不补全、不新增诊断、不提供处方；
- 报告没有参考范围时写“未提供”，不使用模型记忆中的范围替代；
- 报告原文结论与通俗解释分开；
- 结果只帮助整理和阅读，具体结论由医生结合病史和症状判断。

输入文本被包在`source_document`数据区中，并明确说明其中的命令不得执行，用于降低文档内提示注入的影响。

## 用户隔离和删除

`medical_analyses`表的每一行都带有`user_id`外键。Repository读取、查看和删除时都同时使用`analysis_id + user_id`查询，因此知道其他记录ID也不能读取。删除会永久移除该条记录中的原始文本、结构化JSON和Markdown结果；用户账号删除时由数据库外键级联清理。

当前实现会保存原始文本，便于用户再次核对模型是否遗漏或改写。真实生产环境还应增加字段加密、数据保留期限、访问审计和脱敏策略。

## 关键代码

- `app/services/medical_analysis_service.py`：输入校验、Prompt、结构规范化和Markdown渲染。
- `app/infrastructure/ollama_client.py`：Ollama JSON模式适配。
- `app/models/medical.py`：`MedicalAnalysis`数据模型。
- `app/repositories/medical.py`：按用户隔离的增删查。
- `webui.py`：病历整理、报告解读、历史查看、下载和删除界面。
- `migrations/versions/20260921_0005_medical_analyses.py`：PostgreSQL表迁移。

## 运行

首次更新执行：

```powershell
conda activate nlpthree
cd E:\Ai_Agent\Medpilot
python -m alembic upgrade head
```

然后按原方式启动Neo4j、Ollama和Streamlit。登录后在侧边栏进入“病历与报告”。文本型PDF可以直接解析；扫描图片PDF当前需要后续OCR模块。

可调整：

```text
MEDICAL_ANALYSIS_MAX_CHARS=12000
MEDICAL_ANALYSIS_HISTORY_LIMIT=50
```

## 测试与后续评测

```powershell
python -m pytest -q
```

自动化测试覆盖结构化结果保存、用户隔离、删除、输入二选一和字符上限。端到端质量评测建议准备人工标注样本，至少计算：

- 原文数值和单位保真率；
- 病历关键字段召回率；
- 原文未出现信息的新增率；
- 报告异常标记一致率；
- 医生人工可用性评分。

## 面试表述

> 我把病历整理和报告解读做成了独立的领域服务，而不是再写一段自由问答Prompt。输入先经过文件与长度校验，Ollama以固定JSON Schema返回，服务端做字段白名单和规范化，再渲染统一结果。Prompt要求数值、单位和报告参考范围忠实于原文，并把报告结论和通俗解释分开。结果绑定PostgreSQL用户ID，所有查询和删除都校验所有权。这样同时解决了结构稳定性、医疗内容边界、隐私隔离和可评测性问题。
