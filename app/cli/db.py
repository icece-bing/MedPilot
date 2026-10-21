"""PostgreSQL初始化、检查和旧用户迁移命令。"""

from __future__ import annotations

import argparse
import getpass
import json
from pathlib import Path
from typing import Sequence

from alembic import command
from alembic.config import Config
from sqlalchemy import select

from app.infrastructure.database import database_health, session_scope
from app.models import Role
from app.repositories.users import SqlAlchemyUserRepository
from app.services.user_service import UserService


def bootstrap_database(args: argparse.Namespace) -> int:
    """使用本机postgres管理员账号创建应用专用角色和数据库。"""

    import psycopg
    from psycopg import sql

    admin_password = getpass.getpass(f"PostgreSQL管理员 {args.admin_user} 的密码: ")
    if not admin_password:
        raise ValueError("管理员密码不能为空")

    app_password = getpass.getpass(
        f"应用账号 {args.app_user} 的密码（直接回车使用本地开发默认值）: "
    )
    if not app_password:
        app_password = "ragqna_dev"
    else:
        confirmation = getpass.getpass("再次输入应用账号密码: ")
        if confirmation != app_password:
            raise ValueError("两次输入的应用账号密码不一致")

    with psycopg.connect(
        host=args.host,
        port=args.port,
        dbname="postgres",
        user=args.admin_user,
        password=admin_password,
        autocommit=True,
    ) as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (args.app_user,))
            if cursor.fetchone() is None:
                cursor.execute(
                    sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                        sql.Identifier(args.app_user),
                        sql.Literal(app_password),
                    )
                )
                role_action = "已创建"
            else:
                cursor.execute(
                    sql.SQL("ALTER ROLE {} WITH LOGIN PASSWORD {}").format(
                        sql.Identifier(args.app_user),
                        sql.Literal(app_password),
                    )
                )
                role_action = "已更新"

            cursor.execute("SELECT 1 FROM pg_database WHERE datname = %s", (args.app_db,))
            if cursor.fetchone() is None:
                cursor.execute(
                    sql.SQL("CREATE DATABASE {} OWNER {}").format(
                        sql.Identifier(args.app_db),
                        sql.Identifier(args.app_user),
                    )
                )
                database_action = "已创建"
            else:
                database_action = "已存在"

    print(f"应用角色 {args.app_user} {role_action}；数据库 {args.app_db} {database_action}。")
    if app_password != "ragqna_dev":
        print("你使用了自定义应用密码，请在启动项目前设置匹配的 DATABASE_URL。")
    print("下一步：python -m app.cli.db upgrade")
    return 0


def ensure_roles(session) -> None:
    defaults = (
        (1, "admin", "管理员", "系统管理权限"),
        (2, "user", "普通用户", "医疗问答基础权限"),
    )
    existing = {role.code for role in session.scalars(select(Role)).all()}
    for role_id, code, name, description in defaults:
        if code not in existing:
            session.add(Role(id=role_id, code=code, name=name, description=description))
    session.flush()


def check_database(_: argparse.Namespace) -> int:
    result = database_health()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] == "ok" else 1


def upgrade_database(args: argparse.Namespace) -> int:
    config = Config("alembic.ini")
    command.upgrade(config, args.revision)
    print(f"数据库已升级到 {args.revision}")
    return 0


def seed_roles(_: argparse.Namespace) -> int:
    with session_scope() as session:
        ensure_roles(session)
    print("默认角色已就绪：admin、user")
    return 0


def migrate_json_users(args: argparse.Namespace) -> int:
    """把旧JSON明文用户转换为PostgreSQL中的Argon2密码哈希。"""

    source = Path(args.source)
    if not source.is_file():
        raise FileNotFoundError(f"找不到旧用户文件：{source}")
    raw = json.loads(source.read_text(encoding="utf-8"))
    created = 0
    skipped = 0
    with session_scope() as session:
        ensure_roles(session)
        repository = SqlAlchemyUserRepository(session)
        service = UserService(repository)
        for username, item in raw.items():
            normalized = service.normalize_username(username)
            if repository.get_by_username(normalized):
                skipped += 1
                continue
            service.import_legacy_user(
                username=normalized,
                password=str(item["password"]),
                role_code="admin" if bool(item.get("is_admin")) else "user",
            )
            created += 1
    print(f"迁移完成：新增 {created} 个用户，跳过 {skipped} 个已存在用户。")
    print("确认新登录链路可用后，请手动安全删除旧的明文凭证文件。")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="PostgreSQL业务数据库管理")
    subparsers = parser.add_subparsers(dest="command", required=True)

    bootstrap_parser = subparsers.add_parser(
        "bootstrap", help="安全创建应用角色和数据库（首次安装后执行）"
    )
    bootstrap_parser.add_argument("--host", default="127.0.0.1")
    bootstrap_parser.add_argument("--port", type=int, default=5432)
    bootstrap_parser.add_argument("--admin-user", default="postgres")
    bootstrap_parser.add_argument("--app-user", default="ragqna")
    bootstrap_parser.add_argument("--app-db", default="ragqna")
    bootstrap_parser.set_defaults(handler=bootstrap_database)

    check_parser = subparsers.add_parser("check", help="检查数据库连接")
    check_parser.set_defaults(handler=check_database)

    upgrade_parser = subparsers.add_parser("upgrade", help="执行Alembic迁移")
    upgrade_parser.add_argument("--revision", default="head")
    upgrade_parser.set_defaults(handler=upgrade_database)

    seed_parser = subparsers.add_parser("seed-roles", help="初始化admin和user角色")
    seed_parser.set_defaults(handler=seed_roles)

    migrate_parser = subparsers.add_parser("migrate-json-users", help="迁移旧JSON用户")
    migrate_parser.add_argument("--source", default="tmp_data/user_credentials.json")
    migrate_parser.set_defaults(handler=migrate_json_users)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.handler(args))


if __name__ == "__main__":
    raise SystemExit(main())
