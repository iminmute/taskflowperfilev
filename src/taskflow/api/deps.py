"""Общие зависимости FastAPI: сессия БД, текущий пользователь, проверка роли."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from taskflow.core.errors import Forbidden, Unauthorized
from taskflow.core.logging import set_user_id
from taskflow.core.security import ACCESS, TokenError, decode_token
from taskflow.db.models import User
from taskflow.db.session import get_session

_bearer = HTTPBearer(auto_error=False, description="Access-токен из /auth/login")

SessionDep = Annotated[AsyncSession, Depends(get_session)]


async def get_current_user(
    session: SessionDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> User:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise Unauthorized()
    try:
        claims = decode_token(credentials.credentials, ACCESS)
    except TokenError as exc:
        if exc.code == "token_expired":
            raise Unauthorized("Срок действия токена истёк", code="token_expired") from exc
        raise Unauthorized("Недействительный токен") from exc

    # Пользователь читается из БД на каждый запрос: блокировка (is_active = false)
    # действует сразу, не дожидаясь истечения access-токена.
    user = await session.get(User, uuid.UUID(claims["sub"]))
    if user is None or not user.is_active:
        raise Unauthorized("Недействительный токен")
    set_user_id(str(user.id))
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


async def require_admin(user: CurrentUser) -> User:
    if user.role != "admin":
        raise Forbidden("Доступно только администратору")
    return user


AdminUser = Annotated[User, Depends(require_admin)]
