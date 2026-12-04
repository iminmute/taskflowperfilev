"""Проверки доступа к проекту по матрице прав из ТЗ.

Ключевое правило: для пользователя, не состоящего в проекте, проект и всё его
содержимое (задачи, комментарии, участники) «не существуют» — ответ 404, а не 403.
Поэтому каждый ресурс загружается одним запросом с JOIN на project_members
текущего пользователя: чужой ресурс просто не находится (защита от IDOR).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from taskflow.core.errors import Conflict, Forbidden, NotFound
from taskflow.db.models import Project, ProjectMember, User

OWNER = "owner"
MEMBER = "member"
VIEWER = "viewer"
EDITORS = (OWNER, MEMBER)


@dataclass
class ProjectAccess:
    project: Project
    role: str

    def require(self, *roles: str) -> None:
        if self.role not in roles:
            raise Forbidden()

    def require_writable(self) -> None:
        if self.project.is_archived:
            raise archived_error()


async def get_project_access(
    session: AsyncSession, project_id: uuid.UUID, user: User, *, for_update: bool = False
) -> ProjectAccess:
    stmt = (
        select(Project, ProjectMember.role)
        .join(ProjectMember, ProjectMember.project_id == Project.id)
        .where(Project.id == project_id, ProjectMember.user_id == user.id)
    )
    if for_update:
        # Блокируем строку проекта: изменения состава участников выполняются
        # последовательно (защита инварианта «хотя бы один owner»).
        stmt = stmt.with_for_update(of=Project)
    row = (await session.execute(stmt)).first()
    if row is None:
        raise NotFound("Проект не найден")
    return ProjectAccess(project=row[0], role=row[1])


def archived_error() -> Conflict:
    return Conflict("Проект в архиве и доступен только для чтения", code="project_archived")
