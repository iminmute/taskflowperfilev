from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import StringConstraints

from taskflow.schemas.common import Email, InputModel, OutputModel

ProjectName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=100)]
ProjectDescription = Annotated[str, StringConstraints(max_length=2000)]
ProjectRole = Literal["owner", "member", "viewer"]


class ProjectCreate(InputModel):
    name: ProjectName
    description: ProjectDescription | None = None


class ProjectUpdate(InputModel):
    name: ProjectName | None = None
    description: ProjectDescription | None = None


class ProjectOut(OutputModel):
    id: uuid.UUID
    name: str
    description: str | None
    owner_id: uuid.UUID
    is_archived: bool
    created_at: datetime
    updated_at: datetime
    my_role: ProjectRole | None = None


class MemberAdd(InputModel):
    email: Email
    role: ProjectRole = "member"


class MemberUpdate(InputModel):
    role: ProjectRole


class MemberOut(OutputModel):
    user_id: uuid.UUID
    email: str
    full_name: str
    role: ProjectRole
    joined_at: datetime
