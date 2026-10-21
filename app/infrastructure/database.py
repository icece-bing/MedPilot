"""PostgreSQL引擎、Session和健康检查。"""

from __future__ import annotations

from contextlib import contextmanager
from functools import lru_cache
import socket
from typing import Iterator

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from config import settings


@lru_cache(maxsize=4)
def get_engine(database_url: str | None = None) -> Engine:
    url = database_url or settings.DATABASE_URL
    connect_args = {"connect_timeout": 3} if url.startswith("postgresql") else {}
    return create_engine(
        url,
        echo=settings.DATABASE_ECHO,
        pool_pre_ping=True,
        connect_args=connect_args,
    )


@lru_cache(maxsize=4)
def get_session_factory(database_url: str | None = None) -> sessionmaker[Session]:
    return sessionmaker(
        bind=get_engine(database_url),
        class_=Session,
        autoflush=False,
        expire_on_commit=False,
    )


@contextmanager
def session_scope(database_url: str | None = None) -> Iterator[Session]:
    """提供带提交、回滚和关闭语义的事务边界。"""

    session = get_session_factory(database_url)()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def database_health(database_url: str | None = None) -> dict:
    """返回可公开展示的连接状态，不泄露密码。"""

    url = database_url or settings.DATABASE_URL
    parsed_url = make_url(url)
    safe_url = parsed_url.render_as_string(hide_password=True)
    try:
        if parsed_url.get_backend_name() == "postgresql":
            host = parsed_url.host or "127.0.0.1"
            port = parsed_url.port or 5432
            with socket.create_connection((host, port), timeout=1):
                pass
        with get_engine(url).connect() as connection:
            connection.execute(text("SELECT 1"))
        return {"status": "ok", "url": safe_url}
    except Exception as exc:
        return {
            "status": "unavailable",
            "url": safe_url,
            "error": f"{type(exc).__name__}: {exc}",
        }
