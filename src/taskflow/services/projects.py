"""Проекты и участники."""

from __future__ import annotations

import uuid

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from taskflow.core.errors import Conflict, NotFound
from taskflow.db.models import Project, ProjectMember, Task, User
from taskflow.schemas.common import Pagination
from taskflow.schemas.projects import MemberAdd, ProjectCreate, ProjectUpdate
from taskflow.services.access import OWNER, ProjectAccess, get_project_access
from taskflow.services.auth import get_user_by_email
from taskflow.services.query import escape_like

# --- проекты --------------------------------------------------------------------------


async def create_project(session: AsyncSession, user: User, data: ProjectCreate) -> ProjectAccess:
    project = Project(name=data.name, description=data.description, owner_id=user.id)
    session.add(project)
    await session.flush()
    # Создатель автоматически становится owner — в той же транзакции.
    session.add(ProjectMember(project_id=project.id, user_id=user.id, role=OWNER))
    await session.commit()
    await session.refresh(project)
    return ProjectAccess(project=project, role=OWNER)


async def list_projects(
    session: AsyncSession,
    user: User,
    pagination: Pagination,
    q: str | None,
    archived: bool | None,
) -> tuple[list[ProjectAccess], int]:
    stmt = (
        select(Project, ProjectMember.role)
        .join(ProjectMember, ProjectMember.project_id == Project.id)
        .where(ProjectMember.user_id == user.id)
    )
    if q:
        stmt = stmt.where(Project.name.ilike(f"%{escape_like(q)}%", escape="\\"))
    if archived is not None:
        stmt = stmt.where(Project.is_archived.is_(archived))

    total = await session.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = await session.execute(
        stmt.order_by(Project.created_at.desc(), Project.id)
        .offset(pagination.offset)
        .limit(pagination.page_size)
    )
    return [ProjectAccess(project=p, role=r) for p, r in rows.all()], int(total or 0)


async def update_project(
    session: AsyncSession, access: ProjectAccess, data: ProjectUpdate
) -> ProjectAccess:
    access.require(OWNER)
    access.require_writable()
    fields = data.model_fields_set
    if "name" in fields and data.name is not None:
        access.project.name = data.name
    if "description" in fields:
        access.project.description = data.description
    await session.commit()
    await session.refresh(access.project)
    return access


async def archive_project(session: AsyncSession, access: ProjectAccess) -> ProjectAccess:
    access.require(OWNER)
    access.require_writable()  # повторная архивация — тоже изменение архивного проекта
    access.project.is_archived = True
    await session.commit()
    await session.refresh(access.project)
    return access


async def delete_project(session: AsyncSession, access: ProjectAccess) -> None:
    # Удаление разрешено и для архивного проекта: иначе архивный проект
    # нельзя было бы удалить никогда. Задачи, комментарии и участники
    # удаляются каскадно внешними ключами (ON DELETE CASCADE).
    access.require(OWNER)
    await session.delete(access.project)
    await session.commit()


# --- участники -------------------------------------------------------------------------


async def list_members(
    session: AsyncSession, access: ProjectAccess, pagination: Pagination
) -> tuple[list[tuple[ProjectMember, User]], int]:
    base = select(ProjectMember, User).join(User, User.id == ProjectMember.user_id)
    base = base.where(ProjectMember.project_id == access.project.id)
    total = await session.scalar(
        select(func.count())
        .select_from(ProjectMember)
        .where(ProjectMember.project_id == access.project.id)
    )
    rows = await session.execute(
        base.order_by(ProjectMember.joined_at, User.email)
        .offset(pagination.offset)
        .limit(pagination.page_size)
    )
    return [(m, u) for m, u in rows.all()], int(total or 0)


async def _lock_access(session: AsyncSession, project_id: uuid.UUID, user: User) -> ProjectAccess:
    return await get_project_access(session, project_id, user, for_update=True)


async def _owners_count(session: AsyncSession, project_id: uuid.UUID) -> int:
    count = await session.scalar(
        select(func.count())
        .select_from(ProjectMember)
        .where(ProjectMember.project_id == project_id, ProjectMember.role == OWNER)
    )
    return int(count or 0)


async def _get_member(
    session: AsyncSession, project_id: uuid.UUID, user_id: uuid.UUID
) -> tuple[ProjectMember, User]:
    row = (
        await session.execute(
            select(ProjectMember, User)
            .join(User, User.id == ProjectMember.user_id)
            .where(ProjectMember.project_id == project_id, ProjectMember.user_id == user_id)
        )
    ).first()
    if row is None:
        raise NotFound("Участник не найден")
    return row[0], row[1]


async def _reassign_owner_id(session: AsyncSession, project: Project, leaving: uuid.UUID) -> None:
    """Если owner_id проекта перестаёт быть владельцем, owner_id переходит
    к другому владельцу (самому раннему по дате вступления)."""
    if project.owner_id != leaving:
        return
    new_owner = await session.scalar(
        select(ProjectMember.user_id)
        .where(
            ProjectMember.project_id == project.id,
            ProjectMember.role == OWNER,
            ProjectMember.user_id != leaving,
        )
        .order_by(ProjectMember.joined_at)
        .limit(1)
    )
    if new_owner is not None:
        project.owner_id = new_owner


async def add_member(
    session: AsyncSession, project_id: uuid.UUID, current: User, data: MemberAdd
) -> tuple[ProjectMember, User]:
    access = await _lock_access(session, project_id, current)
    access.require(OWNER)
    access.require_writable()

    user = await get_user_by_email(session, data.email)
    if user is None:
        raise NotFound("Пользователь с таким email не найден", code="user_not_found")
    exists = await session.scalar(
        select(ProjectMember.user_id).where(
            ProjectMember.project_id == project_id, ProjectMember.user_id == user.id
        )
    )
    if exists is not None:
        raise Conflict("Пользователь уже состоит в проекте", code="already_member")

    member = ProjectMember(project_id=project_id, user_id=user.id, role=data.role)
    session.add(member)
    await session.commit()
    await session.refresh(member)
    return member, user


async def change_member_role(
    session: AsyncSession, project_id: uuid.UUID, current: User, user_id: uuid.UUID, role: str
) -> tuple[ProjectMember, User]:
    access = await _lock_access(session, project_id, current)
    access.require(OWNER)
    access.require_writable()
    member, user = await _get_member(session, project_id, user_id)

    if member.role == OWNER and role != OWNER:
        if await _owners_count(session, project_id) <= 1:
            raise Conflict(
                "Нельзя понизить роль единственного владельца проекта", code="last_owner"
            )
        await _reassign_owner_id(session, access.project, user_id)

    member.role = role
    await session.commit()
    await session.refresh(member)
    return member, user


async def remove_member(
    session: AsyncSession, project_id: uuid.UUID, current: User, user_id: uuid.UUID
) -> None:
    access = await _lock_access(session, project_id, current)
    # Управлять участниками может owner; любой участник может выйти из проекта сам.
    if user_id != current.id:
        access.require(OWNER)
    access.require_writable()
    member, _ = await _get_member(session, project_id, user_id)

    if member.role == OWNER:
        if await _owners_count(session, project_id) <= 1:
            raise Conflict("Нельзя удалить единственного владельца проекта", code="last_owner")
        await _reassign_owner_id(session, access.project, user_id)

    # Задачи, назначенные удаляемому участнику, остаются без исполнителя
    # (исполнитель обязан быть участником проекта).
    await session.execute(
        update(Task)
        .where(Task.project_id == project_id, Task.assignee_id == user_id)
        .values(assignee_id=None, version=Task.version + 1, updated_at=func.now())
    )
    await session.execute(
        delete(ProjectMember).where(
            ProjectMember.project_id == project_id, ProjectMember.user_id == user_id
        )
    )
    await session.commit()


async def is_member(session: AsyncSession, project_id: uuid.UUID, user_id: uuid.UUID) -> bool:
    found = await session.scalar(
        select(ProjectMember.role).where(
            ProjectMember.project_id == project_id, ProjectMember.user_id == user_id
        )
    )
    return found is not None
