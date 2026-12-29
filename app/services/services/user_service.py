"""用户注册、密码校验和角色分配。"""

from __future__ import annotations

import re
import uuid

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from sqlalchemy.exc import IntegrityError

from app.core.exceptions import AuthenticationError, ConflictError, NotFoundError
from app.models import User
from app.repositories.users import UserRepository


USERNAME_PATTERN = re.compile(r"^[\w.-]{3,64}$", flags=re.UNICODE)


class PasswordService:
    """使用Argon2id保存密码，不在数据库中存储明文。"""

    def __init__(self, hasher: PasswordHasher | None = None) -> None:
        self.hasher = hasher or PasswordHasher()

    def hash(self, password: str) -> str:
        if len(password) < 8:
            raise ValueError("密码至少需要8个字符")
        return self.hasher.hash(password)

    def hash_existing(self, password: str) -> str:
        """仅供旧系统迁移；弱密码会配合must_change_password标记。"""

        if not password:
            raise ValueError("旧密码不能为空")
        return self.hasher.hash(password)

    def verify(self, password_hash: str, password: str) -> bool:
        try:
            return self.hasher.verify(password_hash, password)
        except (VerifyMismatchError, InvalidHashError):
            return False


class UserService:
    def __init__(self, repository: UserRepository, passwords: PasswordService | None = None) -> None:
        self.repository = repository
        self.passwords = passwords or PasswordService()

    @staticmethod
    def normalize_username(username: str) -> str:
        normalized = username.strip().lower()
        if not USERNAME_PATTERN.fullmatch(normalized):
            raise ValueError("用户名需要3到64个字符，只能包含文字、数字、下划线、点或短横线")
        return normalized

    def register(
        self,
        username: str,
        password: str,
        display_name: str | None = None,
        role_code: str = "user",
    ) -> User:
        normalized = self.normalize_username(username)
        if self.repository.get_by_username(normalized):
            raise ConflictError("用户名已存在")
        role = self.repository.get_role(role_code)
        if role is None:
            raise NotFoundError(f"角色不存在：{role_code}")
        try:
            user = self.repository.create(
                normalized,
                self.passwords.hash(password),
                display_name.strip() if display_name and display_name.strip() else None,
            )
            self.repository.assign_role(user, role)
            return user
        except IntegrityError as exc:
            raise ConflictError("用户名已存在") from exc

    def authenticate(self, username: str, password: str) -> User:
        normalized = self.normalize_username(username)
        user = self.repository.get_by_username(normalized)
        if user is None or not user.is_active or not self.passwords.verify(user.password_hash, password):
            raise AuthenticationError("用户名或密码错误")
        return user

    def change_password(
        self,
        user_id: uuid.UUID,
        current_password: str,
        new_password: str,
    ) -> User:
        user = self.repository.get_by_id(user_id)
        if user is None or not user.is_active:
            raise AuthenticationError("用户不存在或已停用")
        if not self.passwords.verify(user.password_hash, current_password):
            raise AuthenticationError("当前密码错误")
        user.password_hash = self.passwords.hash(new_password)
        user.must_change_password = False
        return user

    def import_legacy_user(self, username: str, password: str, role_code: str) -> User:
        """迁移旧明文凭证，并要求所有迁移账号首次登录后更换密码。"""

        normalized = self.normalize_username(username)
        if self.repository.get_by_username(normalized):
            raise ConflictError("用户名已存在")
        role = self.repository.get_role(role_code)
        if role is None:
            raise NotFoundError(f"角色不存在：{role_code}")
        user = self.repository.create(
            normalized,
            self.passwords.hash_existing(password),
            must_change_password=True,
        )
        self.repository.assign_role(user, role)
        return user
