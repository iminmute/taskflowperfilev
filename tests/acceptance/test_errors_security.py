"""12.8. Формат ошибок и безопасность (ERR, SEC)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.conftest import ALLOWED_ORIGIN, BLACK_BOX
from tests.helpers import assert_error

ROOT = Path(__file__).resolve().parents[2]


def test_err_01_error_format(api):
    """Ошибки 4xx всех видов содержат error.code и error.message (проверяется
    также во всех остальных тестах через assert_error)."""
    user = api.user()
    assert_error(api.get("/users/me"), 401)
    assert_error(api.get("/admin/users", user), 403)
    assert_error(api.post("/projects", user, json={"name": "x"}), 422)


def test_err_02_unknown_route(api):
    assert_error(api.get("/definitely/not/here"), 404, "not_found")


def test_err_03_method_not_allowed(api):
    resp = api.delete("/auth/login")
    assert_error(resp, 405)


def test_err_04_invalid_json(api):
    resp = api.post(
        "/auth/register", content=b"{not json", headers={"Content-Type": "application/json"}
    )
    assert_error(resp, 400, "bad_request")


@pytest.mark.skipif(BLACK_BOX, reason="нужен тестовый маршрут, доступный только in-process")
def test_err_05_internal_error(api):
    resp = api.get("/__test__/boom")
    err = assert_error(resp, 500, "internal_error")
    text = resp.text
    assert "Traceback" not in text and "SELECT" not in text and "RuntimeError" not in text
    assert err["message"]
    assert resp.headers.get("x-request-id")


def _walk(value):
    if isinstance(value, dict):
        for k, v in value.items():
            yield k
            yield from _walk(v)
    elif isinstance(value, list):
        for v in value:
            yield from _walk(v)


def test_sec_01_no_secrets_in_responses(api):
    admin = api.admin()
    owner, project, (member,) = api.team(("member",))
    task = api.task(project, owner, assignee_id=member.id)
    api.comment(task, owner)
    responses = [
        api.get("/users/me", owner),
        api.patch("/users/me", owner, json={"full_name": "Z"}),
        api.get("/admin/users", admin, params={"page_size": 100}),
        api.get("/projects", owner),
        api.get(f"/projects/{project['id']}/members", owner),
        api.get(f"/projects/{project['id']}/tasks", owner),
        api.get(f"/tasks/{task['id']}", owner),
        api.get(f"/tasks/{task['id']}/comments", owner),
        api.login(owner.email, owner.password),
        api.register(),
    ]
    forbidden = {"password", "password_hash", "token_hash"}
    for resp in responses:
        assert resp.status_code < 400, resp.text
        keys = set(_walk(resp.json()))
        assert not keys & forbidden, (resp.request.url, keys & forbidden)
        assert "$argon2" not in resp.text


def test_sec_02_idor(api):
    u1, project, (member,) = api.team(("member",))
    u2 = api.user()
    task = api.task(project, u1)
    comment = api.comment(task, u1)
    pid = project["id"]
    checks = [
        api.get(f"/tasks/{task['id']}", u2),
        api.patch(f"/tasks/{task['id']}", u2, json={"version": 1, "title": "pwn"}),
        api.delete(f"/tasks/{task['id']}", u2),
        api.get(f"/tasks/{task['id']}/comments", u2),
        api.post(f"/tasks/{task['id']}/comments", u2, json={"body": "pwn"}),
        api.patch(f"/comments/{comment['id']}", u2, json={"body": "pwn"}),
        api.delete(f"/comments/{comment['id']}", u2),
        api.get(f"/projects/{pid}/members", u2),
        api.patch(f"/projects/{pid}/members/{member.id}", u2, json={"role": "viewer"}),
        api.delete(f"/projects/{pid}/members/{member.id}", u2),
        api.get(f"/projects/{pid}/tasks", u2),
        api.delete(f"/projects/{pid}", u2),
    ]
    for resp in checks:
        assert_error(resp, 404)
    # ничего не изменилось
    assert api.get(f"/tasks/{task['id']}", u1).json()["title"] == task["title"]


def test_sec_03_body_too_large(api):
    user = api.user()
    big = "x" * (1024 * 1024 + 10)
    resp = api.post("/projects", user, json={"name": "Big", "description": big})
    assert_error(resp, 413)


@pytest.mark.skipif(BLACK_BOX, reason="chunked-тело проверяется in-process")
def test_sec_03b_chunked_body_too_large(api):
    def chunks():
        for _ in range(11):
            yield b"x" * (100 * 1024)

    resp = api.post("/auth/login", content=chunks(), headers={"Content-Type": "application/json"})
    assert_error(resp, 413)


def test_sec_04_security_headers(api):
    resp = api.get("/health")
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["x-frame-options"] in ("DENY", "SAMEORIGIN")


def test_sec_05_cors_unknown_origin(api):
    resp = api.get("/health", headers={"Origin": "http://evil.example"})
    assert "access-control-allow-origin" not in resp.headers
    preflight = api.call(
        "OPTIONS",
        "/projects",
        headers={"Origin": "http://evil.example", "Access-Control-Request-Method": "POST"},
    )
    assert "access-control-allow-origin" not in preflight.headers


@pytest.mark.skipif(BLACK_BOX, reason="список разрешённых источников известен только in-process")
def test_sec_05b_cors_allowed_origin(api):
    resp = api.get("/health", headers={"Origin": ALLOWED_ORIGIN})
    assert resp.headers["access-control-allow-origin"] == ALLOWED_ORIGIN


_SECRET_PATTERNS = [
    re.compile(
        r"(?i)(jwt_secret|secret_key|db_password|admin_password)\s*[:=]\s*['\"]?[A-Za-z0-9_\-]{12,}"
    ),
    re.compile(r"eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
]


def test_sec_06_no_secrets_in_repository():
    assert (ROOT / ".env.example").exists()
    files = [ROOT / "Dockerfile", ROOT / "docker-compose.yml", ROOT / ".env.example"]
    files += list((ROOT / "src").rglob("*.py")) + list((ROOT / "migrations").rglob("*.py"))
    for path in files:
        text = path.read_text(encoding="utf-8")
        for pattern in _SECRET_PATTERNS:
            assert not pattern.search(text), f"Похоже на секрет в {path}: {pattern.pattern}"
    ignored = (ROOT / ".gitignore").read_text()
    assert ".env" in ignored.split()
    docker_ignored = (ROOT / ".dockerignore").read_text()
    assert ".env" in docker_ignored.split()
