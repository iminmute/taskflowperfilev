"""Помощники для тестов API: создание пользователей, проектов, задач."""

from __future__ import annotations

import os
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import pytest

from tests.conftest import BLACK_BOX, TEST_DATABASE_URL, psycopg_url

DEFAULT_PASSWORD = "Passw0rd123"


def unique_email() -> str:
    return f"user_{uuid.uuid4().hex}@test.local"


def ts(value: str) -> datetime:
    """Разбор даты ISO 8601 из ответа API."""
    return datetime.fromisoformat(value)


def assert_error(resp, status: int, code: str | None = None) -> dict:
    assert resp.status_code == status, f"{resp.status_code}: {resp.text}"
    body = resp.json()
    assert "error" in body, body
    assert isinstance(body["error"].get("code"), str)
    assert isinstance(body["error"].get("message"), str)
    if code is not None:
        assert body["error"]["code"] == code, body
    return body["error"]


@dataclass
class User:
    id: str
    email: str
    password: str
    full_name: str
    access: str = ""
    refresh: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.access}"}


class Api:
    def __init__(self, client, request=None) -> None:
        self.client = client
        self.request = request

    # --- низкоуровневые запросы ----------------------------------------------------
    def call(self, method: str, path: str, user: User | None = None, **kwargs):
        headers = dict(kwargs.pop("headers", {}) or {})
        if user is not None:
            headers.update(user.headers)
        return self.client.request(method, path.lstrip("/"), headers=headers, **kwargs)

    def get(self, path, user=None, **kw):
        return self.call("GET", path, user, **kw)

    def post(self, path, user=None, **kw):
        return self.call("POST", path, user, **kw)

    def patch(self, path, user=None, **kw):
        return self.call("PATCH", path, user, **kw)

    def delete(self, path, user=None, **kw):
        return self.call("DELETE", path, user, **kw)

    # --- пользователи ---------------------------------------------------------------
    def register(self, email=None, password=DEFAULT_PASSWORD, full_name="Test User", **extra):
        body = {"email": email or unique_email(), "password": password, "full_name": full_name}
        body.update(extra)
        return self.post("/auth/register", json=body)

    def login(self, email: str, password: str = DEFAULT_PASSWORD):
        return self.post("/auth/login", json={"email": email, "password": password})

    def user(self, full_name: str = "Test User", password: str = DEFAULT_PASSWORD) -> User:
        email = unique_email()
        resp = self.register(email=email, password=password, full_name=full_name)
        assert resp.status_code == 201, resp.text
        data = resp.json()
        user = User(id=data["id"], email=email, password=password, full_name=full_name)
        self.relogin(user)
        return user

    def relogin(self, user: User) -> User:
        resp = self.login(user.email, user.password)
        assert resp.status_code == 200, resp.text
        tokens = resp.json()
        user.access, user.refresh = tokens["access_token"], tokens["refresh_token"]
        return user

    def admin(self) -> User:
        if BLACK_BOX:
            email, password = os.environ.get("ADMIN_EMAIL"), os.environ.get("ADMIN_PASSWORD")
            if not (email and password):
                pytest.skip("Для тестов администратора задайте ADMIN_EMAIL и ADMIN_PASSWORD")
            resp = self.login(email, password)
            assert resp.status_code == 200, resp.text
            me = self.get(
                "/users/me", headers={"Authorization": f"Bearer {resp.json()['access_token']}"}
            )
            admin = User(id=me.json()["id"], email=email, password=password, full_name="Admin")
            admin.access = resp.json()["access_token"]
            admin.refresh = resp.json()["refresh_token"]
            return admin
        user = self.user(full_name="Admin")
        import psycopg

        with psycopg.connect(psycopg_url(TEST_DATABASE_URL), autocommit=True) as conn:
            conn.execute("UPDATE users SET role = 'admin' WHERE id = %s", (user.id,))
        return user

    # --- проекты, участники, задачи -------------------------------------------------
    def project(self, owner: User, name: str | None = None, **extra) -> dict[str, Any]:
        body = {"name": name or f"Project {uuid.uuid4().hex[:8]}", **extra}
        resp = self.post("/projects", owner, json=body)
        assert resp.status_code == 201, resp.text
        return resp.json()

    def add_member(self, project: dict, owner: User, member: User, role: str = "member"):
        resp = self.post(
            f"/projects/{project['id']}/members", owner, json={"email": member.email, "role": role}
        )
        assert resp.status_code == 201, resp.text
        return resp.json()

    def team(self, roles: tuple[str, ...] = ("member", "viewer")):
        """Владелец U1, проект P и по участнику на каждую роль из roles."""
        owner = self.user("Owner")
        project = self.project(owner)
        members = []
        for role in roles:
            u = self.user(role.capitalize())
            self.add_member(project, owner, u, role)
            members.append(u)
        return owner, project, members

    def task(self, project: dict, user: User, **fields) -> dict[str, Any]:
        body = {"title": f"Task {uuid.uuid4().hex[:6]}", **fields}
        resp = self.post(f"/projects/{project['id']}/tasks", user, json=body)
        assert resp.status_code == 201, resp.text
        return resp.json()

    def patch_task(self, task: dict, user: User, **fields):
        body = {"version": task["version"], **fields}
        return self.patch(f"/tasks/{task['id']}", user, json=body)

    def comment(self, task: dict, user: User, body: str = "Комментарий") -> dict[str, Any]:
        resp = self.post(f"/tasks/{task['id']}/comments", user, json={"body": body})
        assert resp.status_code == 201, resp.text
        return resp.json()
