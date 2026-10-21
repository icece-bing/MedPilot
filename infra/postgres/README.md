# PostgreSQL本地启动

选择下面一种方式即可，不需要同时安装两种。

## 方式一：Docker Desktop

安装Docker Desktop后，在项目根目录执行：

```powershell
docker compose -f infra/postgres/compose.yml up -d
python -m app.cli.db check
python -m app.cli.db upgrade
```

`compose.yml`中的账号只用于本机开发。部署时通过环境变量设置不同的强密码。

## 方式二：Windows PostgreSQL安装程序

安装PostgreSQL并启动服务后，在项目根目录执行安全初始化命令：

```powershell
python -m app.cli.db bootstrap
```

该命令会在终端中隐藏输入`postgres`管理员密码，并创建应用专用的`ragqna`角色和数据库。应用账号密码直接回车时使用本地开发默认值`ragqna_dev`，随后可以直接执行：

```powershell
python -m app.cli.db upgrade
python -m app.cli.db check
```

如果给应用账号设置了自定义密码，请先在PowerShell当前会话设置匹配的连接串：

```powershell
$env:DATABASE_URL = "postgresql+psycopg://ragqna:你的密码@127.0.0.1:5432/ragqna"
```

## 迁移旧用户

数据库升级成功后执行：

```powershell
python -m app.cli.db migrate-json-users
```

该命令把`tmp_data/user_credentials.json`里的明文密码转换成Argon2哈希并写入PostgreSQL。确认后续PostgreSQL登录链路正常前，请保留旧文件作为临时回退；确认完成后再手动安全删除。
