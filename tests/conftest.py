"""Общая настройка тестов.

Два режима:
* по умолчанию — приложение запускается в процессе тестов (TestClient) поверх
  реального PostgreSQL из TEST_DATABASE_URL; схема пересоздаётся миграциями;
* если задан BASE_URL — acceptance-тесты ходят по HTTP в уже запущенное
  приложение («чёрный ящик»), тесты, которым нужен доступ к БД, пропускаются.
"""

from __future__ import annotations

import os
import secrets
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))


def _load_dotenv() -> None:
    env_file = ROOT / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip())


_load_dotenv()

BASE_URL = os.environ.get("BASE_URL")
BLACK_BOX = bool(BASE_URL)
TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql://taskflow:taskflow@localhost:5432/taskflow_test"
)
ALLOWED_ORIGIN = "http://allowed.example"

if not BLACK_BOX:
    # Приложение в процессе тестов работает с тестовой БД.
    os.environ["DATABASE_URL"] = TEST_DATABASE_URL
    os.environ.setdefault("JWT_SECRET", secrets.token_urlsafe(48))
    os.environ["CORS_ORIGINS"] = ALLOWED_ORIGIN
    os.environ["ADMIN_EMAIL"] = ""


def psycopg_url(url: str) -> str:
    for prefix in ("postgresql+asyncpg://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql://" + url[len(prefix) :]
    return url


@pytest.fixture(scope="session")
def db_url() -> str:
    if BLACK_BOX and not os.environ.get("TEST_DATABASE_URL"):
        pytest.skip("Нужен прямой доступ к БД (TEST_DATABASE_URL)")
    return psycopg_url(TEST_DATABASE_URL)


@pytest.fixture(scope="session")
def migrated_db() -> str:
    """Пересоздаёт схему тестовой БД миграциями (только в режиме in-process)."""
    import psycopg

    from taskflow.cli import alembic_config

    url = psycopg_url(TEST_DATABASE_URL)
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("DROP SCHEMA IF EXISTS public CASCADE")
        conn.execute("CREATE SCHEMA public")
    from alembic import command

    command.upgrade(alembic_config(os.environ["DATABASE_URL"]), "head")
    return url


@pytest.fixture
def db(db_url: str):
    """Синхронное соединение с БД для проверок «изнутри» (integration)."""
    import psycopg
    from psycopg.rows import dict_row

    with psycopg.connect(db_url, autocommit=True, row_factory=dict_row) as conn:
        yield conn


@pytest.fixture(scope="session")
def app(migrated_db):
    from taskflow.main import create_app

    application = create_app()

    async def boom():  # ERR-05: искусственная внутренняя ошибка
        raise RuntimeError("SELECT secret FROM internal -- should never leak")

    application.add_api_route("/api/v1/__test__/boom", boom, include_in_schema=False)
    return application


@pytest.fixture(scope="session")
def client(request):
    """HTTP-клиент с base_url = .../api/v1."""
    if BLACK_BOX:
        import httpx

        with httpx.Client(base_url=BASE_URL, timeout=30) as c:
            yield c
        return

    from starlette.testclient import TestClient

    application = request.getfixturevalue("app")
    with TestClient(application, base_url="http://testserver/api/v1") as c:
        yield c


@pytest.fixture
def api(client, request):
    from tests.helpers import Api

    return Api(client, request)
