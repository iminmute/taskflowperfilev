"""Общие типы схем: email, пароль, пагинация, базовые модели."""

from __future__ import annotations

import re
from typing import Annotated

from fastapi import Query
from pydantic import AfterValidator, BaseModel, ConfigDict, StringConstraints
from pydantic_core import PydanticCustomError

# Прагматичная проверка формата email: local@domain.tld.
# Библиотека email-validator не подходит: она отвергает служебные домены (*.local),
# которые используются в приёмочных тестах.
_EMAIL_RE = re.compile(
    r"^(?!\.)(?!.*\.\.)[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}(?<!\.)"
    r"@(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$"
)


def normalize_email(value: str) -> str:
    value = value.strip()
    if len(value) > 254 or not _EMAIL_RE.match(value):
        raise PydanticCustomError("invalid_format", "Некорректный формат email")
    return value.lower()


def validate_password_strength(value: str) -> str:
    if len(value) < 8:
        raise PydanticCustomError("too_short", "Пароль должен быть не короче 8 символов")
    if len(value) > 128:
        raise PydanticCustomError("too_long", "Пароль должен быть не длиннее 128 символов")
    if not any(c.isalpha() for c in value):
        raise PydanticCustomError("weak_password", "Пароль должен содержать хотя бы одну букву")
    if not any(c.isdigit() for c in value):
        raise PydanticCustomError("weak_password", "Пароль должен содержать хотя бы одну цифру")
    return value


Email = Annotated[str, AfterValidator(normalize_email)]
Password = Annotated[str, AfterValidator(validate_password_strength)]
FullName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class InputModel(BaseModel):
    """Базовая модель входных данных: неизвестные поля игнорируются
    (защита от mass assignment — role, id, owner_id и т. п. не попадут в модель)."""

    model_config = ConfigDict(extra="ignore", str_strip_whitespace=False)


class OutputModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Page[T](BaseModel):
    items: list[T]
    page: int
    page_size: int
    total: int


class Pagination:
    """Параметры пагинации: page ≥ 1, 1 ≤ page_size ≤ 100."""

    def __init__(
        self,
        page: Annotated[int, Query(ge=1, description="Номер страницы, с 1")] = 1,
        page_size: Annotated[
            int, Query(ge=1, le=100, description="Размер страницы, максимум 100")
        ] = 20,
    ) -> None:
        self.page = page
        self.page_size = page_size

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.page_size
