from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from pydantic import AfterValidator
from pydantic_core import PydanticCustomError

from taskflow.schemas.common import InputModel, OutputModel


def _check_body(value: str) -> str:
    # Текст хранится как есть (без экранирования): API отдаёт JSON, а не HTML,
    # экранирование при выводе — задача клиента.
    if not value.strip():
        raise PydanticCustomError("too_short", "Комментарий не может быть пустым")
    if len(value) > 2000:
        raise PydanticCustomError("too_long", "Комментарий длиннее 2000 символов")
    return value


CommentBody = Annotated[str, AfterValidator(_check_body)]


class CommentCreate(InputModel):
    body: CommentBody


class CommentUpdate(InputModel):
    body: CommentBody


class CommentOut(OutputModel):
    id: uuid.UUID
    task_id: uuid.UUID
    author_id: uuid.UUID
    body: str
    created_at: datetime
    updated_at: datetime
