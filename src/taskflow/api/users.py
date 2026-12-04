from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from taskflow.api.deps import AdminUser, CurrentUser, SessionDep
from taskflow.schemas.common import Page, Pagination
from taskflow.schemas.users import AdminUpdateUserRequest, UpdateMeRequest, UserOut
from taskflow.services import auth as auth_service
from taskflow.services import users as users_service

router = APIRouter(tags=["users"])


@router.get("/users/me", response_model=UserOut, summary="Профиль текущего пользователя")
async def get_me(user: CurrentUser) -> UserOut:
    return UserOut.model_validate(user)


@router.patch(
    "/users/me",
    response_model=UserOut,
    summary="Изменение full_name и пароля",
    description=(
        "Для смены пароля передайте current_password и new_password. "
        "После смены пароля все refresh-токены пользователя отзываются. "
        "Поля email и role изменить нельзя — они игнорируются."
    ),
)
async def update_me(data: UpdateMeRequest, user: CurrentUser, session: SessionDep) -> UserOut:
    updated = await auth_service.update_me(session, user, data)
    return UserOut.model_validate(updated)


@router.get(
    "/admin/users",
    response_model=Page[UserOut],
    summary="Список пользователей (только admin)",
    tags=["admin"],
)
async def list_users(
    _: AdminUser,
    session: SessionDep,
    pagination: Annotated[Pagination, Depends()],
    q: Annotated[str | None, Query(max_length=254, description="Поиск по email и имени")] = None,
) -> Page[UserOut]:
    items, total = await users_service.list_users(session, pagination, q)
    return Page[UserOut](
        items=[UserOut.model_validate(u) for u in items],
        page=pagination.page,
        page_size=pagination.page_size,
        total=total,
    )


@router.patch(
    "/admin/users/{user_id}",
    response_model=UserOut,
    summary="Блокировка/разблокировка (только admin)",
    tags=["admin"],
)
async def update_user(
    user_id: uuid.UUID, data: AdminUpdateUserRequest, admin: AdminUser, session: SessionDep
) -> UserOut:
    user = await users_service.set_active(session, admin, user_id, data.is_active)
    return UserOut.model_validate(user)
