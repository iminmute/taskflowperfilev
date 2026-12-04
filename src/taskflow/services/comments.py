"""Комментарии к задачам."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from taskflow.core.errors import Forbidden, NotFound
from taskflow.db.models import Comment, Project, ProjectMember, Task, User
from taskflow.schemas.common import Pagination
from taskflow.services.access import EDITORS, OWNER, archived_error
from taskflow.services.tasks import get_task_access


@dataclass
class CommentAccess:
    comment: Comment
    role: str
    is_archived: bool


async def _get_comment_access(
    session: AsyncSession, comment_id: uuid.UUID, user: User
) -> CommentAccess:
    """Комментарий + роль пользователя в проекте одним запросом.
    Комментарий удалённой задачи или чужого проекта — 404."""
    row = (
        await session.execute(
            select(Comment, ProjectMember.role, Project.is_archived)
            .join(Task, Task.id == Comment.task_id)
            .join(Project, Project.id == Task.project_id)
            .join(
                ProjectMember,
                (ProjectMember.project_id == Task.project_id) & (ProjectMember.user_id == user.id),
            )
            .where(Comment.id == comment_id, Task.deleted_at.is_(None))
        )
    ).first()
    if row is None:
        raise NotFound("Комментарий не найден")
    return CommentAccess(comment=row[0], role=row[1], is_archived=row[2])


async def create_comment(
    session: AsyncSession, task_id: uuid.UUID, user: User, body: str
) -> Comment:
    access = await get_task_access(session, task_id, user)
    access.require_editor()
    access.require_writable()
    comment = Comment(task_id=task_id, author_id=user.id, body=body)
    session.add(comment)
    await session.commit()
    await session.refresh(comment)
    return comment


async def list_comments(
    session: AsyncSession, task_id: uuid.UUID, user: User, pagination: Pagination
) -> tuple[list[Comment], int]:
    await get_task_access(session, task_id, user)  # 404 для чужой или удалённой задачи
    total = await session.scalar(
        select(func.count()).select_from(Comment).where(Comment.task_id == task_id)
    )
    rows = await session.scalars(
        select(Comment)
        .where(Comment.task_id == task_id)
        .order_by(Comment.created_at, Comment.id)
        .offset(pagination.offset)
        .limit(pagination.page_size)
    )
    return list(rows), int(total or 0)


async def update_comment(
    session: AsyncSession, comment_id: uuid.UUID, user: User, body: str
) -> Comment:
    access = await _get_comment_access(session, comment_id, user)
    # Редактировать может только автор (и только пока у него есть право писать).
    if access.comment.author_id != user.id or access.role not in EDITORS:
        raise Forbidden("Редактировать комментарий может только его автор")
    if access.is_archived:
        raise archived_error()
    access.comment.body = body
    await session.commit()
    await session.refresh(access.comment)
    return access.comment


async def delete_comment(session: AsyncSession, comment_id: uuid.UUID, user: User) -> None:
    access = await _get_comment_access(session, comment_id, user)
    is_author = access.comment.author_id == user.id and access.role in EDITORS
    if not is_author and access.role != OWNER:
        raise Forbidden("Удалить комментарий может автор или владелец проекта")
    if access.is_archived:
        raise archived_error()
    await session.delete(access.comment)
    await session.commit()
