"""Модульные тесты валидации входных данных и формата ошибок."""

from __future__ import annotations

import pytest
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError

from taskflow.core.errors import _field_name, error_body, validation_details
from taskflow.schemas.comments import CommentCreate
from taskflow.schemas.common import normalize_email
from taskflow.schemas.projects import ProjectCreate
from taskflow.schemas.tasks import TaskCreate, TaskUpdate
from taskflow.schemas.users import RegisterRequest, UpdateMeRequest


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("USER@Test.Local", "user@test.local"),
        ("  a.b+tag@sub.example.com ", "a.b+tag@sub.example.com"),
        ("user_123@test.local", "user_123@test.local"),
    ],
)
def test_email_normalized(raw, expected):
    assert normalize_email(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "not-an-email",
        "a@b",
        "@test.local",
        "a@.local",
        ".a@test.local",
        "a..b@test.local",
        "a b@test.local",
        "a@test.local.",
        "a" * 65 + "@test.local",
        "a@-test.local",
    ],
)
def test_email_invalid(raw):
    with pytest.raises(ValueError):
        normalize_email(raw)


@pytest.mark.parametrize(
    "password,issue",
    [
        ("Ab1", "too_short"),
        ("abcdefgh", "weak_password"),
        ("12345678", "weak_password"),
        ("A1" * 65, "too_long"),
    ],
)
def test_password_rules(password, issue):
    with pytest.raises(ValidationError) as exc:
        RegisterRequest(email="a@test.local", password=password, full_name="X")
    assert exc.value.errors()[0]["type"] == issue


def test_register_ignores_extra_fields():
    data = RegisterRequest.model_validate(
        {"email": "a@test.local", "password": "Passw0rd", "full_name": " Иван ", "role": "admin"}
    )
    assert data.full_name == "Иван"
    assert not hasattr(data, "role")


def test_update_me_accepts_password_alias():
    data = UpdateMeRequest.model_validate({"current_password": "x", "password": "NewPass123"})
    assert data.new_password == "NewPass123"


def test_project_name_trimmed():
    assert ProjectCreate(name="  Alpha  ").name == "Alpha"
    with pytest.raises(ValidationError):
        ProjectCreate(name="  ab  ")


@pytest.mark.parametrize("value", ["01.12.2026", "2026-13-01", "2026-12-01T10:00:00Z", "tomorrow"])
def test_due_date_strict(value):
    with pytest.raises(ValidationError) as exc:
        TaskCreate(title="T", due_date=value)
    assert exc.value.errors()[0]["type"] == "invalid_format"


def test_due_date_ok_and_null():
    assert str(TaskCreate(title="T", due_date="2026-12-01").due_date) == "2026-12-01"
    assert TaskUpdate(version=1, due_date=None).due_date is None


def test_task_update_requires_positive_version():
    with pytest.raises(ValidationError):
        TaskUpdate(version=0)


@pytest.mark.parametrize("body", ["", "   ", "x" * 2001])
def test_comment_body_invalid(body):
    with pytest.raises(ValidationError):
        CommentCreate(body=body)


def test_comment_body_kept_as_is():
    assert CommentCreate(body="  <b>hi</b>  ").body == "  <b>hi</b>  "


def test_field_name():
    assert _field_name(("body", "email")) == "email"
    assert _field_name(("query", "page_size")) == "page_size"
    assert _field_name(("body",)) == "body"
    assert _field_name(("body", "items", 0, "name")) == "items.0.name"


def test_validation_details_mapping():
    exc = RequestValidationError(
        [
            {"type": "missing", "loc": ("body", "email"), "msg": "Field required"},
            {"type": "string_too_long", "loc": ("body", "title"), "msg": "too long"},
            {"type": "custom_issue", "loc": ("query", "x"), "msg": "custom"},
        ]
    )
    details = validation_details(exc)
    assert [(d["field"], d["issue"]) for d in details] == [
        ("email", "required"),
        ("title", "too_long"),
        ("x", "custom_issue"),
    ]


def test_error_body_without_details():
    assert error_body("not_found", "Нет") == {"error": {"code": "not_found", "message": "Нет"}}
