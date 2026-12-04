from __future__ import annotations

import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status

from taskflow.api.deps import CurrentUser, SessionDep
from taskflow.core.errors import ValidationFailed
from taskflow.db.models import TASK_PRIORITIES, TASK_STATUSES
from taskflow.schemas.common import Page, Pagination
from taskflow.schemas.tasks import TaskCreate, TaskOut, TaskUpdate
from taskflow.schemas.users import UserBrief
from taskflow.services import tasks as service
from taskflow.services.access import get_project_access

router = APIRouter(tags=["tasks"])

_COMMON = {
    403: {"description": "forbidden"},
    404: {"description": "not_found"},
    409: {"description": "version_conflict / invalid_status_transition / project_archived"},
}


def task_out(view: service.TaskView) -> TaskOut:
    out = TaskOut.model_validate(view.task)
    out.assignee = UserBrief.model_validate(view.assignee) if view.assignee else None
    return out


def _csv(raw: str | None, allowed: tuple[str, ...], field: str) -> list[str]:
    if not raw:
        return []
    values = [v.strip() for v in raw.split(",") if v.strip()]
    for v in values:
        if v not in allowed:
            raise ValidationFailed(
                field, "invalid_choice", f"Недопустимое значение {v!r}. Допустимые: {allowed}"
            )
    return values


@router.post(
    "/projects/{project_id}/tasks",
    status_code=status.HTTP_201_CREATED,
    response_model=TaskOut,
    summary="Создать задачу",
    responses={
        **_COMMON,
        422: {"description": "validation_error (в т. ч. исполнитель не в проекте)"},
    },
)
async def create_task(
    project_id: uuid.UUID, data: TaskCreate, user: CurrentUser, session: SessionDep
) -> TaskOut:
    access = await get_project_access(session, project_id, user)
    return task_out(await service.create_task(session, access, user, data))


@router.get(
    "/projects/{project_id}/tasks",
    response_model=Page[TaskOut],
    summary="Список задач с фильтрами и сортировкой",
    responses=_COMMON,
)
async def list_tasks(
    project_id: uuid.UUID,
    user: CurrentUser,
    session: SessionDep,
    pagination: Annotated[Pagination, Depends()],
    status_: Annotated[
        str | None,
        Query(alias="status", description="Статусы через запятую: todo,in_progress"),
    ] = None,
    priority: Annotated[str | None, Query(description="Приоритеты через запятую")] = None,
    assignee_id: uuid.UUID | None = None,
    due_before: Annotated[date | None, Query(description="Срок не позже (YYYY-MM-DD)")] = None,
    due_after: Annotated[date | None, Query(description="Срок не раньше (YYYY-MM-DD)")] = None,
    q: Annotated[
        str | None, Query(max_length=200, description="Подстрока в заголовке, без учёта регистра")
    ] = None,
    sort: Annotated[
        str | None,
        Query(
            description="Поля через запятую, '-' — по убыванию. "
            "Допустимые: created_at, updated_at, due_date, priority, title. "
            "По умолчанию -created_at",
            examples=["-priority,created_at"],
        ),
    ] = None,
) -> Page[TaskOut]:
    filters = service.TaskFilters(
        statuses=_csv(status_, TASK_STATUSES, "status"),
        priorities=_csv(priority, TASK_PRIORITIES, "priority"),
        assignee_id=assignee_id,
        due_before=due_before,
        due_after=due_after,
        q=q,
        sort=service.parse_sort(sort),
    )
    access = await get_project_access(session, project_id, user)
    views, total = await service.list_tasks(session, access, filters, pagination)
    return Page[TaskOut](
        items=[task_out(v) for v in views],
        page=pagination.page,
        page_size=pagination.page_size,
        total=total,
    )


@router.get(
    "/tasks/{task_id}", response_model=TaskOut, summary="Получить задачу", responses=_COMMON
)
async def get_task(task_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> TaskOut:
    return task_out(await service.get_task(session, task_id, user))


@router.patch(
    "/tasks/{task_id}",
    response_model=TaskOut,
    summary="Частичное обновление (нужен version)",
    description="Передайте текущее значение version. Если задача уже изменена — 409 "
    "version_conflict. Допустимые переходы статуса: todo → in_progress | cancelled; "
    "in_progress → todo | done | cancelled; done → in_progress; cancelled → todo.",
    responses=_COMMON,
)
async def update_task(
    task_id: uuid.UUID, data: TaskUpdate, user: CurrentUser, session: SessionDep
) -> TaskOut:
    return task_out(await service.update_task(session, task_id, user, data))


@router.delete(
    "/tasks/{task_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Мягкое удаление",
    responses=_COMMON,
)
async def delete_task(task_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> Response:
    await service.delete_task(session, task_id, user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
