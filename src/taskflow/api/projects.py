from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status

from taskflow.api.deps import CurrentUser, SessionDep
from taskflow.db.models import ProjectMember, User
from taskflow.schemas.common import Page, Pagination
from taskflow.schemas.projects import (
    MemberAdd,
    MemberOut,
    MemberUpdate,
    ProjectCreate,
    ProjectOut,
    ProjectUpdate,
)
from taskflow.services import projects as service
from taskflow.services.access import ProjectAccess, get_project_access

router = APIRouter(prefix="/projects", tags=["projects"])

_COMMON = {
    403: {"description": "forbidden — недостаточно прав"},
    404: {"description": "not_found — проекта нет или пользователь в нём не участвует"},
    409: {"description": "project_archived / last_owner / already_member"},
}


def _project_out(access: ProjectAccess) -> ProjectOut:
    out = ProjectOut.model_validate(access.project)
    out.my_role = access.role  # type: ignore[assignment]
    return out


def _member_out(member: ProjectMember, user: User) -> MemberOut:
    return MemberOut(
        user_id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=member.role,  # type: ignore[arg-type]
        joined_at=member.joined_at,
    )


@router.post("", status_code=status.HTTP_201_CREATED, response_model=ProjectOut)
async def create_project(data: ProjectCreate, user: CurrentUser, session: SessionDep) -> ProjectOut:
    """Создать проект. Создатель становится участником с ролью owner."""
    return _project_out(await service.create_project(session, user, data))


@router.get("", response_model=Page[ProjectOut], summary="Список своих проектов")
async def list_projects(
    user: CurrentUser,
    session: SessionDep,
    pagination: Annotated[Pagination, Depends()],
    q: Annotated[
        str | None, Query(max_length=100, description="Подстрока в названии, без учёта регистра")
    ] = None,
    archived: Annotated[
        bool | None, Query(description="true — только архивные, false — только активные")
    ] = None,
) -> Page[ProjectOut]:
    items, total = await service.list_projects(session, user, pagination, q, archived)
    return Page[ProjectOut](
        items=[_project_out(a) for a in items],
        page=pagination.page,
        page_size=pagination.page_size,
        total=total,
    )


@router.get("/{project_id}", response_model=ProjectOut, responses=_COMMON)
async def get_project(project_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> ProjectOut:
    return _project_out(await get_project_access(session, project_id, user))


@router.patch(
    "/{project_id}",
    response_model=ProjectOut,
    summary="Изменить название и описание",
    responses=_COMMON,
)
async def update_project(
    project_id: uuid.UUID, data: ProjectUpdate, user: CurrentUser, session: SessionDep
) -> ProjectOut:
    access = await get_project_access(session, project_id, user)
    return _project_out(await service.update_project(session, access, data))


@router.post(
    "/{project_id}/archive",
    response_model=ProjectOut,
    summary="Архивировать проект",
    responses=_COMMON,
)
async def archive_project(
    project_id: uuid.UUID, user: CurrentUser, session: SessionDep
) -> ProjectOut:
    access = await get_project_access(session, project_id, user)
    return _project_out(await service.archive_project(session, access))


@router.delete(
    "/{project_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Удалить проект со всеми данными (owner)",
    responses=_COMMON,
)
async def delete_project(project_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> Response:
    access = await get_project_access(session, project_id, user)
    await service.delete_project(session, access)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- участники -------------------------------------------------------------------------


@router.get(
    "/{project_id}/members",
    response_model=Page[MemberOut],
    summary="Список участников",
    tags=["members"],
    responses=_COMMON,
)
async def list_members(
    project_id: uuid.UUID,
    user: CurrentUser,
    session: SessionDep,
    pagination: Annotated[Pagination, Depends()],
) -> Page[MemberOut]:
    access = await get_project_access(session, project_id, user)
    rows, total = await service.list_members(session, access, pagination)
    return Page[MemberOut](
        items=[_member_out(m, u) for m, u in rows],
        page=pagination.page,
        page_size=pagination.page_size,
        total=total,
    )


@router.post(
    "/{project_id}/members",
    status_code=status.HTTP_201_CREATED,
    response_model=MemberOut,
    summary="Добавить участника по email и роли",
    tags=["members"],
    responses=_COMMON,
)
async def add_member(
    project_id: uuid.UUID, data: MemberAdd, user: CurrentUser, session: SessionDep
) -> MemberOut:
    return _member_out(*await service.add_member(session, project_id, user, data))


@router.patch(
    "/{project_id}/members/{user_id}",
    response_model=MemberOut,
    summary="Сменить роль",
    tags=["members"],
    responses=_COMMON,
)
async def change_member_role(
    project_id: uuid.UUID,
    user_id: uuid.UUID,
    data: MemberUpdate,
    user: CurrentUser,
    session: SessionDep,
) -> MemberOut:
    return _member_out(
        *await service.change_member_role(session, project_id, user, user_id, data.role)
    )


@router.delete(
    "/{project_id}/members/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Удалить участника",
    description="Удалять участников может owner; любой участник может выйти из проекта сам. "
    "Задачи удаляемого участника остаются без исполнителя.",
    tags=["members"],
    responses=_COMMON,
)
async def remove_member(
    project_id: uuid.UUID, user_id: uuid.UUID, user: CurrentUser, session: SessionDep
) -> Response:
    await service.remove_member(session, project_id, user, user_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
