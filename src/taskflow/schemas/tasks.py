from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import Field, StringConstraints, field_validator
from pydantic_core import PydanticCustomError

from taskflow.schemas.common import InputModel, OutputModel
from taskflow.schemas.users import UserBrief

TaskStatus = Literal["todo", "in_progress", "done", "cancelled"]
TaskPriority = Literal["low", "medium", "high", "critical"]
TaskTitle = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
TaskDescription = Annotated[str, StringConstraints(max_length=10000)]


def _strict_date(value: object) -> object:
    """Срок принимается только в формате ISO 8601 (YYYY-MM-DD)."""
    if isinstance(value, str):
        try:
            if len(value) == 10:
                return date.fromisoformat(value)
        except ValueError:
            pass
        raise PydanticCustomError("invalid_format", "Дата должна быть в формате YYYY-MM-DD")
    return value


class TaskCreate(InputModel):
    title: TaskTitle
    description: TaskDescription | None = None
    status: TaskStatus = "todo"
    priority: TaskPriority = "medium"
    assignee_id: uuid.UUID | None = None
    due_date: date | None = Field(default=None, description="Срок, YYYY-MM-DD")

    _check_due = field_validator("due_date", mode="before")(_strict_date)


class TaskUpdate(InputModel):
    """Частичное обновление. version обязателен (оптимистичная блокировка).
    Поля id, project_id, creator_id и прочие служебные игнорируются."""

    version: int = Field(ge=1, description="Текущая версия задачи")
    title: TaskTitle | None = None
    description: TaskDescription | None = None
    status: TaskStatus | None = None
    priority: TaskPriority | None = None
    assignee_id: uuid.UUID | None = None
    due_date: date | None = None

    _check_due = field_validator("due_date", mode="before")(_strict_date)


class TaskOut(OutputModel):
    id: uuid.UUID
    project_id: uuid.UUID
    title: str
    description: str | None
    status: TaskStatus
    priority: TaskPriority
    assignee_id: uuid.UUID | None
    assignee: UserBrief | None = None
    creator_id: uuid.UUID
    due_date: date | None
    version: int
    created_at: datetime
    updated_at: datetime
