"""Администрирование пользователей."""

from __future__ import annotations

import uuid

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from taskflow.core.errors import Conflict, NotFound
from taskflow.db.models import User
from taskflow.schemas.common import Pagination
from taskflow.services.auth import revoke_all_for_user
from taskflow.services.query import escape_like


async def list_users(
    session: AsyncSession, pagination: Pagination, q: str | None
) -> tuple[list[User], int]:
    stmt = select(User)
    if q:
        pattern = f"%{escape_like(q)}%"
        stmt = stmt.where(
            or_(User.email.ilike(pattern, escape="\\"), User.full_name.ilike(pattern, escape="\\"))
        )
    total = await session.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = await session.scalars(
        stmt.order_by(User.created_at, User.id)
        .offset(pagination.offset)
        .limit(pagination.page_size)
    )
    return list(rows), int(total or 0)


async def set_active(
    session: AsyncSession, admin: User, user_id: uuid.UUID, is_active: bool
) -> User:
    user = await session.get(User, user_id)
    if user is None:
        raise NotFound("Пользователь не найден")
    if user.id == admin.id and not is_active:
        raise Conflict("Нельзя заблокировать собственную учётную запись", code="cannot_block_self")
    if user.is_active != is_active:
        user.is_active = is_active
        if not is_active:
            # Блокировка: все refresh-токены отзываются; access-токены перестают
            # работать сразу, т. к. is_active проверяется при каждом запросе.
            await revoke_all_for_user(session, user.id)
    await session.commit()
    await session.refresh(user)
    return user
