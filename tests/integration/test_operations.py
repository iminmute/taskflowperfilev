"""Эксплуатация: готовность без БД (NFR-02), JSON-логи (NFR-04), повторные
миграции (NFR-06), graceful shutdown (NFR-07), ожидание БД и создание администратора."""

from __future__ import annotations

import json
import logging
import os
import signal
import socket
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

import httpx
import psycopg
import pytest
from sqlalchemy.ext.asyncio import create_async_engine

from taskflow.core.logging import JsonFormatter
from tests.conftest import TEST_DATABASE_URL, psycopg_url

ROOT = Path(__file__).resolve().parents[2]
DEAD_DB_URL = "postgresql+asyncpg://nobody:nothing@127.0.0.1:1/none"


def _env(**extra: str) -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([str(ROOT / "src"), str(ROOT)])
    env.update(extra)
    return env


def test_nfr_02_ready_when_db_down(api, monkeypatch):
    import taskflow.api.health as health

    dead = create_async_engine(DEAD_DB_URL, connect_args={"timeout": 1})
    monkeypatch.setattr(health, "get_engine", lambda: dead)
    resp = api.get("/health/ready")
    assert resp.status_code == 503
    assert resp.json()["status"] == "unavailable"
    # живость процесса от БД не зависит
    assert api.get("/health").status_code == 200


def test_nfr_04_json_logs(api, caplog):
    user = api.user()
    caplog.set_level(logging.INFO, logger="taskflow.access")
    api.get("/users/me", user, headers={"X-Request-ID": "log-check-1"})
    records = [r for r in caplog.records if r.name == "taskflow.access"]
    assert records
    formatter = JsonFormatter()
    line = json.loads(formatter.format(records[-1]))
    for key in ("method", "path", "status", "duration_ms", "request_id", "user_id"):
        assert key in line, line
    assert line["request_id"] == "log-check-1"
    assert line["user_id"] == user.id
    assert line["status"] == 200
    assert line["path"] == "/api/v1/users/me"


def test_json_formatter_exception():
    formatter = JsonFormatter()
    try:
        raise ValueError("boom")
    except ValueError:
        record = logging.getLogger("x").makeRecord(
            "x", logging.ERROR, __file__, 1, "failed", None, sys.exc_info()
        )
    payload = json.loads(formatter.format(record))
    assert payload["level"] == "error" and "ValueError" in payload["exc_info"]


def test_nfr_06_migrations_idempotent(migrated_db):
    from alembic import command
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext
    from sqlalchemy import create_engine

    from taskflow.cli import alembic_config
    from taskflow.db.models import Base

    command.upgrade(alembic_config(os.environ["DATABASE_URL"]), "head")  # повторно — без ошибок
    sync_url = psycopg_url(TEST_DATABASE_URL).replace("postgresql://", "postgresql+psycopg://")
    engine = create_engine(sync_url)
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    engine.dispose()
    assert diff == []


def test_migrations_downgrade_and_upgrade(migrated_db):
    """Полный цикл миграций на отдельной временной БД."""
    from alembic import command

    from taskflow.cli import alembic_config

    name = f"taskflow_migr_{uuid.uuid4().hex[:8]}"
    admin_url = psycopg_url(TEST_DATABASE_URL)
    try:
        with psycopg.connect(admin_url, autocommit=True) as conn:
            conn.execute(f'CREATE DATABASE "{name}"')
    except psycopg.Error as exc:
        pytest.skip(f"нет прав на CREATE DATABASE: {exc}")
    base, _ = TEST_DATABASE_URL.rsplit("/", 1)
    url = f"{base}/{name}".replace("postgresql://", "postgresql+asyncpg://")
    try:
        cfg = alembic_config(url)
        command.upgrade(cfg, "head")
        command.downgrade(cfg, "base")
        command.upgrade(cfg, "head")
    finally:
        with psycopg.connect(admin_url, autocommit=True) as conn:
            conn.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _wait_http(url: str, timeout: float = 15) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if httpx.get(url, timeout=1).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.2)
    raise AssertionError(f"{url} не ответил за {timeout} c")


@pytest.mark.star
def test_nfr_07_graceful_shutdown():
    port = _free_port()
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "tests.integration.slow_app:app",
            "--port",
            str(port),
            "--timeout-graceful-shutdown",
            "10",
            "--no-access-log",
        ],
        cwd=ROOT,
        env=_env(),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    try:
        base = f"http://127.0.0.1:{port}"
        _wait_http(f"{base}/health")
        result: dict = {}

        def slow_request():
            r = httpx.get(f"{base}/api/v1/__test__/slow", timeout=15)
            result["status"], result["body"] = r.status_code, r.json()

        worker = threading.Thread(target=slow_request)
        worker.start()
        time.sleep(0.5)  # запрос уже выполняется
        proc.send_signal(signal.SIGTERM)
        worker.join(timeout=15)
        assert result == {"status": 200, "body": {"status": "finished"}}
        # uvicorn после корректной остановки повторно поднимает SIGTERM,
        # поэтому код выхода — 0 или -SIGTERM; главное, что процесс завершился.
        assert proc.wait(timeout=15) in (0, -signal.SIGTERM)
        assert b"Finished server process" in proc.stdout.read()
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()


def test_wait_for_db_gives_up(monkeypatch):
    """Если БД так и не поднялась, CLI завершается с ошибкой, а не зависает."""
    proc = subprocess.run(
        [sys.executable, "-m", "taskflow.cli", "wait-db"],
        cwd=ROOT,
        env=_env(DATABASE_URL=DEAD_DB_URL, DB_CONNECT_TIMEOUT="2"),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 1
    assert "waiting_for_database" in proc.stdout


def test_cli_bootstrap_creates_admin(migrated_db, db):
    email = f"admin_{uuid.uuid4().hex[:8]}@test.local"
    proc = subprocess.run(
        [sys.executable, "-m", "taskflow.cli", "bootstrap"],
        cwd=ROOT,
        env=_env(ADMIN_EMAIL=email, ADMIN_PASSWORD="AdminPass123"),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    row = db.execute("SELECT role, password_hash FROM users WHERE email = %s", (email,)).fetchone()
    assert row["role"] == "admin" and row["password_hash"].startswith("$argon2")
