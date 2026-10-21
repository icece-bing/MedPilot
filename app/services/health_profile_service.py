"""个人健康档案业务规则。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import uuid

from app.core.exceptions import AuthenticationError
from app.models import HealthProfile
from app.repositories.medical import MedicalRepository
from app.repositories.users import UserRepository


@dataclass(frozen=True)
class HealthProfileInput:
    birth_date: date | None = None
    sex: str | None = None
    blood_type: str | None = None
    height_cm: float | None = None
    weight_kg: float | None = None
    allergies: tuple[str, ...] = ()
    chronic_conditions: tuple[str, ...] = ()
    current_medications: tuple[str, ...] = ()
    notes: str | None = None
    consent_to_personalization: bool = False


class HealthProfileService:
    def __init__(self, repository: MedicalRepository, users: UserRepository) -> None:
        self.repository = repository
        self.users = users

    def get(self, user_id: uuid.UUID) -> HealthProfile | None:
        self._active_user(user_id)
        return self.repository.get_profile(user_id)

    def upsert(self, user_id: uuid.UUID, data: HealthProfileInput) -> HealthProfile:
        self._active_user(user_id)
        self._validate(data)
        profile = self.repository.get_profile(user_id) or HealthProfile(user_id=user_id)
        profile.birth_date = data.birth_date
        profile.sex = data.sex or None
        profile.blood_type = data.blood_type.strip().upper() if data.blood_type else None
        profile.height_cm = data.height_cm
        profile.weight_kg = data.weight_kg
        profile.allergies = self._clean_list(data.allergies)
        profile.chronic_conditions = self._clean_list(data.chronic_conditions)
        profile.current_medications = self._clean_list(data.current_medications)
        profile.notes = data.notes.strip() if data.notes and data.notes.strip() else None
        profile.consent_to_personalization = bool(data.consent_to_personalization)
        return self.repository.save_profile(profile)

    def _active_user(self, user_id: uuid.UUID):
        user = self.users.get_by_id(user_id)
        if user is None or not user.is_active:
            raise AuthenticationError("用户不存在或已停用")
        return user

    @staticmethod
    def _clean_list(values: tuple[str, ...]) -> list[str]:
        result: list[str] = []
        seen: set[str] = set()
        for value in values:
            cleaned = str(value).strip()
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                result.append(cleaned[:100])
        if len(result) > 100:
            raise ValueError("单类健康信息最多保存100项")
        return result

    @staticmethod
    def _validate(data: HealthProfileInput) -> None:
        if data.birth_date and data.birth_date > date.today():
            raise ValueError("出生日期不能晚于今天")
        if data.sex not in {None, "", "female", "male", "other", "unknown"}:
            raise ValueError("性别选项无效")
        if data.height_cm is not None and not 30 <= data.height_cm <= 250:
            raise ValueError("身高需在30到250厘米之间")
        if data.weight_kg is not None and not 1 <= data.weight_kg <= 500:
            raise ValueError("体重需在1到500千克之间")
        if data.notes and len(data.notes) > 2000:
            raise ValueError("备注不能超过2000个字符")
