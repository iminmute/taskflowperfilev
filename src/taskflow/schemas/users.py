from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import AliasChoices, Field

from taskflow.schemas.common import Email, FullName, InputModel, OutputModel, Password


class RegisterRequest(InputModel):
    email: Email
    password: Password
    full_name: FullName


class LoginRequest(InputModel):
    email: str = Field(min_length=1, max_length=254)
    password: str = Field(min_length=1, max_length=128)


class RefreshRequest(InputModel):
    refresh_token: str = Field(min_length=1, max_length=4096)


class LogoutRequest(RefreshRequest):
    pass


class TokenPair(OutputModel):
    access_token: str
    refresh_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105
    expires_in: int = Field(description="Время жизни access-токена в секундах")


class UserOut(OutputModel):
    id: uuid.UUID
    email: str
    full_name: str
    role: str
    is_active: bool
    created_at: datetime
    updated_at: datetime


class UserBrief(OutputModel):
    id: uuid.UUID
    email: str
    full_name: str


class UpdateMeRequest(InputModel):
    """Изменение профиля. Для смены пароля нужен current_password.
    Поля email, role и прочие служебные игнорируются."""

    full_name: FullName | None = None
    current_password: str | None = Field(default=None, max_length=128)
    new_password: Password | None = Field(
        default=None, validation_alias=AliasChoices("new_password", "password")
    )


class AdminUpdateUserRequest(InputModel):
    is_active: bool
