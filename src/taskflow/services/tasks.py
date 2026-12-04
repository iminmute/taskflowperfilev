"""Задачи: CRUD, жизненный цикл статуса, оптимистичная блокировка, список с фильтрами."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import Select, case, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from taskflow.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from taskflow.db.models import Project, ProjectMember, Task, User
from taskflow.schemas.common import Pagination
from taskflow.schemas.tasks import TaskCreate, TaskUpdate
from taskflow.services.access import EDITORS, OWNER, ProjectAccess, archived_error
from taskflow.services.projects import is_member
from taskflow.services.query import escape_like
from taskflow.services.workflow import PRIORITY_RANK, can_transition


@dataclass
class TaskView:
    """Задача вместе с исполнителем (для ответа API)."""

    task: Task
    assignee: User | None = None


@dataclass
class TaskAccess:
    task: Task
    role: str
    is_archived: bool

    def require_editor(self) -> None:
        if self.role not in EDITORS:
            raise Forbidden()

    def require_writable(self) -> None:
        if self.is_archived:
            raise archived_error()


def version_conflict() -> Conflict:
    return Conflict(
        "Задача была изменена другим запросом. Получите актуальную версию и повторите",
        code="version_conflict",
    )


async def _ensure_assignee(
    session: AsyncSession, project_id: uuid.UUID, assignee_id: uuid.UUID | None
) -> None:
    if assignee_id is not None and not await is_member(session, project_id, assignee_id):
        raise ValidationFailed(
            "assignee_id", "not_a_member", "Исполнитель должен быть участником проекта"
        )


async def _load_user(session: AsyncSession, user_id: uuid.UUID | None) -> User | None:
    return await session.get(User, user_id) if user_id else None


# --- чтение одной задачи ---------------------------------------------------------------


async def get_task_access(session: AsyncSession, task_id: uuid.UUID, user: User) -> TaskAccess:
    """Задача + роль пользователя в её проекте одним запросом.
    Удалённая задача или задача чужого проекта — 404."""
    row = (
        await session.execute(
            select(Task, ProjectMember.role, Project.is_archived)
            .join(Project, Project.id == Task.project_id)
            .join(
                ProjectMember,
                (ProjectMember.project_id == Task.project_id) & (ProjectMember.user_id == user.id),
            )
            .where(Task.id == task_id, Task.deleted_at.is_(None))
        )
    ).first()
    if row is None:
        raise NotFound("Задача не найдена")
    return TaskAccess(task=row[0], role=row[1], is_archived=row[2])


async def get_task(session: AsyncSession, task_id: uuid.UUID, user: User) -> TaskView:
    access = await get_task_access(session, task_id, user)
    return TaskView(access.task, await _load_user(session, access.task.assignee_id))


# --- изменение -------------------------------------------------------------------------


async def create_task(
    session: AsyncSession, access: ProjectAccess, user: User, data: TaskCreate
) -> TaskView:
    access.require(*EDITORS)
    access.require_writable()
    await _ensure_assignee(session, access.project.id, data.assignee_id)
    task = Task(
        project_id=access.project.id,
        title=data.title,
        description=data.description,
        status=data.status,
        priority=data.priority,
        assignee_id=data.assignee_id,
        creator_id=user.id,
        due_date=data.due_date,
        version=1,
    )
    session.add(task)
    await session.commit()
    await session.refresh(task)
    return TaskView(task, await _load_user(session, task.assignee_id))


async def update_task(
    session: AsyncSession, task_id: uuid.UUID, user: User, data: TaskUpdate
) -> TaskView:
    access = await get_task_access(session, task_id, user)
    access.require_editor()
    access.require_writable()
    task = access.task

    if data.version != task.version:
        raise version_conflict()

    fields = data.model_fields_set - {"version"}
    values: dict = {}
    for name in ("title", "status", "priority"):
        if name in fields:
            value = getattr(data, name)
            if value is None:
                raise ValidationFailed(name, "required", "Поле не может быть null")
            values[name] = value
    for name in ("description", "due_date", "assignee_id"):
        if name in fields:
            values[name] = getattr(data, name)

    if "status" in values and not can_transition(task.status, values["status"]):
        raise Conflict(
            f"Недопустимый переход статуса: {task.status} → {values['status']}",
            code="invalid_status_transition",
        )
    if values.get("assignee_id") is not None:
        await _ensure_assignee(session, task.project_id, values["assignee_id"])

    # Условное обновление: строка меняется, только если version не изменилась
    # с момента чтения. Если параллельный запрос успел раньше — 0 строк, 409.
    # Проверка и запись атомарны на уровне PostgreSQL (строка блокируется UPDATE).
    result = await session.execute(
        update(Task)
        .where(Task.id == task.id, Task.version == data.version, Task.deleted_at.is_(None))
        .values(**values, version=Task.version + 1, updated_at=func.now())
        .returning(Task)
        .execution_options(synchronize_session=False)
    )
    updated = result.scalar_one_or_none()
    if updated is None:
        await session.rollback()
        raise version_conflict()
    await session.commit()
    await session.refresh(updated)
    return TaskView(updated, await _load_user(session, updated.assignee_id))


async def delete_task(session: AsyncSession, task_id: uuid.UUID, user: User) -> None:
    access = await get_task_access(session, task_id, user)
    access.require_editor()
    # member может удалять только свои задачи, owner — любые
    if access.role != OWNER and access.task.creator_id != user.id:
        raise Forbidden("Участник может удалять только созданные им задачи")
    access.require_writable()
    await session.execute(
        update(Task)
        .where(Task.id == task_id, Task.deleted_at.is_(None))
        .values(deleted_at=func.now(), updated_at=func.now())
    )
    await session.commit()


# --- список ----------------------------------------------------------------------------

SORT_FIELDS: dict[str, ColumnElement] = {
    "created_at": Task.created_at,
    "updated_at": Task.updated_at,
    "due_date": Task.due_date,
    "title": Task.title,
    # Приоритет сортируется по рангу (critical > high > medium > low), а не по алфавиту.
    "priority": case(PRIORITY_RANK, value=Task.priority),
}


@dataclass
class TaskFilters:
    statuses: list[str] = field(default_factory=list)
    priorities: list[str] = field(default_factory=list)
    assignee_id: uuid.UUID | None = None
    due_before: date | None = None
    due_after: date | None = None
    q: str | None = None
    sort: list[tuple[str, bool]] = field(default_factory=list)  # (поле, по убыванию)


def parse_sort(raw: str | None) -> list[tuple[str, bool]]:
    if not raw:
        return [("created_at", True)]
    result = []
    for part in raw.split(","):
        part = part.strip()
        desc = part.startswith("-")
        name = part[1:] if desc else part.lstrip("+")
        if name not in SORT_FIELDS:
            raise ValidationFailed(
                "sort",
                "invalid_choice",
                f"Недопустимое поле сортировки: {name!r}. Допустимые: " + ", ".join(SORT_FIELDS),
            )
        result.append((name, desc))
    return result


def _apply_filters(stmt: Select, project_id: uuid.UUID, f: TaskFilters) -> Select:
    stmt = stmt.where(Task.project_id == project_id, Task.deleted_at.is_(None))
    if f.statuses:
        stmt = stmt.where(Task.status.in_(f.statuses))
    if f.priorities:
        stmt = stmt.where(Task.priority.in_(f.priorities))
    if f.assignee_id is not None:
        stmt = stmt.where(Task.assignee_id == f.assignee_id)
    if f.due_before is not None:
        stmt = stmt.where(Task.due_date <= f.due_before)
    if f.due_after is not None:
        stmt = stmt.where(Task.due_date >= f.due_after)
    if f.q:
        stmt = stmt.where(Task.title.ilike(f"%{escape_like(f.q)}%", escape="\\"))
    return stmt


async def list_tasks(
    session: AsyncSession, access: ProjectAccess, filters: TaskFilters, pagination: Pagination
) -> tuple[list[TaskView], int]:
    """Страница задач с исполнителями за один SQL-запрос:
    LEFT JOIN users даёт исполнителя (нет N+1), а count(*) OVER () — общее
    число строк после фильтров. Отдельный COUNT нужен, только если страница пуста."""
    total_col = func.count().over().label("total")
    stmt = select(Task, User, total_col).outerjoin(User, User.id == Task.assignee_id)
    stmt = _apply_filters(stmt, access.project.id, filters)

    order = []
    for name, desc in filters.sort:
        col = SORT_FIELDS[name]
        order.append(col.desc().nulls_last() if desc else col.asc().nulls_last())
    order.append(Task.id)
    stmt = stmt.order_by(*order).offset(pagination.offset).limit(pagination.page_size)

    rows = (await session.execute(stmt)).all()
    if rows:
        total = rows[0].total
    else:
        count_stmt = _apply_filters(select(func.count(Task.id)), access.project.id, filters)
        total = await session.scalar(count_stmt) or 0
    return [TaskView(task, assignee) for task, assignee, _ in rows], int(total)
