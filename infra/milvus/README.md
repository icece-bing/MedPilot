# Windows本地Milvus 2.4.15

当前目录的`docker-compose.yml`来自Milvus官方`v2.4.15`发布包，与项目固定的`pymilvus==2.4.15`一致。

## 前置条件

Windows本地运行Milvus Standalone需要：

1. WSL 2；
2. Docker Desktop使用WSL 2引擎；
3. Docker Desktop已经启动。

## 启动

```powershell
cd infra/milvus
docker compose up -d
docker compose ps
```

Milvus监听`127.0.0.1:19530`。然后回到项目根目录：

```powershell
python -m app.cli.search check
python -m app.cli.search bootstrap
python -m app.cli.search sync --all
```

确认检查成功后，在启动Streamlit的同一个终端设置：

```powershell
$env:MILVUS_ENABLED="true"
```

## 停止

```powershell
cd infra/milvus
docker compose stop
```

`docker compose down`会删除容器但保留映射到`infra/milvus/volumes/`的数据。不要执行`down -v`，除非明确要清空向量数据。
