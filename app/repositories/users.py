"""用户和角色Repository。"""

from __future__ import annotations

import uuid
from typing import Optional, Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Role, User


class UserRepository(Protocol):
    def get_by_id(self, user_id: uuid.UUID) -> Optional[User]: ...

    def get_by_username(self, username: str) -> Optional[User]: ...

    def create(
        self,
        username: str,
        password_hash: str,
        display_name: str | None = None,
        must_change_password: bool = False,
    ) -> User: ...

    def get_role(self, code: str) -> Optional[Role]: ...

    def assign_role(self, user: User, role: Role) -> None: ...


class SqlAlchemyUserRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get_by_id(self, user_id: uuid.UUID) -> Optional[User]:
        return self.session.get(User, user_id)

    def get_by_username(self, username: str) -> Optional[User]:
        return self.session.scalar(select(User).where(User.username == username))

    def create(
        self,
        username: str,
        password_hash: str,
        display_name: str | None = None,
        must_change_password: bool = False,
    ) -> User:
        user = User(
            username=username,
            password_hash=password_hash,
            display_name=display_name,
            must_change_password=must_change_password,
        )
        self.session.add(user)
        self.session.flush()
        return user

    def get_role(self, code: str) -> Optional[Role]:
        return self.session.scalar(select(Role).where(Role.code == code))

    def assign_role(self, user: User, role: Role) -> None:
        if role not in user.roles:
            user.roles.append(role)
            self.session.flush()
