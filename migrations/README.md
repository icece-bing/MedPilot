# Alembic数据库迁移

迁移读取环境变量`DATABASE_URL`，执行：

```powershell
python -m alembic upgrade head
python -m alembic current
python -m alembic history
```

模型变化后生成候选迁移：

```powershell
python -m alembic revision --autogenerate -m "describe change"
```

自动生成的迁移必须人工检查后再执行。

