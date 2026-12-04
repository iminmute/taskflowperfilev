"""12.9. Эксплуатационные требования (NFR), проверяемые по HTTP.

NFR-02 (БД остановлена), NFR-04 (логи), NFR-06 (миграции), NFR-07 (SIGTERM)
проверяются в tests/integration, NFR-05 — запуском docker compose up.
"""

from __future__ import annotations

import re


def test_nfr_01_health(api):
    resp = api.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_nfr_02_ready_when_db_up(api):
    resp = api.get("/health/ready")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_nfr_03_request_id(api):
    resp = api.get("/health", headers={"X-Request-ID": "abc-123"})
    assert resp.headers["x-request-id"] == "abc-123"
    generated = api.get("/health").headers["x-request-id"]
    assert re.fullmatch(r"[0-9a-f]{32}", generated)


def test_nfr_03b_unsafe_request_id_replaced(api):
    resp = api.get("/health", headers={"X-Request-ID": "bad id\twith spaces"})
    assert resp.headers["x-request-id"] != "bad id\twith spaces"


def test_docs_available(api, client):
    # /docs и /openapi.json находятся в корне сервиса, а не под /api/v1
    root = str(client.base_url).split("/api/v1")[0]
    assert client.get(f"{root}/docs").status_code == 200
    spec = client.get(f"{root}/openapi.json").json()
    paths = spec["paths"]
    for path in (
        "/api/v1/auth/register",
        "/api/v1/auth/login",
        "/api/v1/auth/refresh",
        "/api/v1/auth/logout",
        "/api/v1/users/me",
        "/api/v1/admin/users",
        "/api/v1/admin/users/{user_id}",
        "/api/v1/projects",
        "/api/v1/projects/{project_id}",
        "/api/v1/projects/{project_id}/archive",
        "/api/v1/projects/{project_id}/members",
        "/api/v1/projects/{project_id}/members/{user_id}",
        "/api/v1/projects/{project_id}/tasks",
        "/api/v1/tasks/{task_id}",
        "/api/v1/tasks/{task_id}/comments",
        "/api/v1/comments/{comment_id}",
        "/health",
        "/health/ready",
    ):
        assert path in paths, path
