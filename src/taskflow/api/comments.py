from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Response, status

from taskflow.api.deps import CurrentUser, SessionDep
from taskflow.schemas.comments import CommentCreate, CommentOut, CommentUpdate
from taskflow.schemas.common import Page, Pagination
from taskflow.services import comments as service

router = APIRouter(tags=["comments"])

_COMMON = {
    403: {"description": "forbidden"},
    404: {"description": "not_found"},
    409: {"description": "project_archived"},
}


@router.post(
    "/tasks/{task_id}/comments",
    status_code=status.HTTP_201_CREATED,
    response_model=CommentOut,
    summary="Добавить комментарий",
    responses=_COMMON,
)
async def create_comment(
    task_id: uuid.UUID, data: CommentCreate, user: CurrentUser, session: SessionDep
) -> CommentOut:
    comment = await service.create_comment(session, task_id, user, data.body)
    return CommentOut.model_validate(comment)


@router.get(
    "/tasks/{task_id}/comments",
    response_model=Page[CommentOut],
    summary="Список комментариев (по возрастанию created_at)",
    responses=_COMMON,
)
async def list_comments(
    task_id: uuid.UUID,
    user: CurrentUser,
    session: SessionDep,
    pagination: Annotated[Pagination, Depends()],
) -> Page[CommentOut]:
    items, total = await service.list_comments(session, task_id, user, pagination)
    return Page[CommentOut](
        items=[CommentOut.model_validate(c) for c in items],
        page=pagination.page,
        page_size=pagination.page_size,
        total=total,
    )


@router.patch(
    "/comments/{comment_id}",
    response_model=CommentOut,
    summary="Изменить комментарий (только автор)",
    responses=_COMMON,
)
async def update_comment(
    comment_id: uuid.UUID, data: CommentUpdate, user: CurrentUser, session: SessionDep
) -> CommentOut:
    comment = await service.update_comment(session, comment_id, user, data.body)
    return CommentOut.model_validate(comment)


@router.delete(
    "/comments/{comment_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Удалить комментарий (автор или owner проекта)",
    responses=_COMMON,
)
async def delete_comment(comment_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> Response:
    await service.delete_comment(session, comment_id, user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
