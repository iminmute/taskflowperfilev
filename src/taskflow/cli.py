"""Служебные команды.

python -m taskflow.cli migrate        — дождаться БД и применить миграции
python -m taskflow.cli bootstrap      — migrate + администратор из ADMIN_EMAIL/ADMIN_PASSWORD
python -m taskflow.cli create-admin EMAIL [--name NAME]  — пароль запрашивается интерактивно
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import logging
import sys
import time
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import create_async_engine

from taskflow.config import get_settings
from taskflow.core.logging import configure_logging

logger = logging.getLogger("taskflow.cli")
ROOT = Path(__file__).resolve().parents[2]


async def _probe(url: str) -> None:
    engine = create_async_engine(url, connect_args={"timeout": 3})
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    finally:
        await engine.dispose()


def wait_for_db(timeout: int | None = None) -> None:
    """Ждёт готовности БД с экспоненциальной паузой (до timeout секунд)."""
    settings = get_settings()
    timeout = timeout or settings.db_connect_timeout
    deadline = time.monotonic() + timeout
    delay = 0.5
    attempt = 0
    while True:
        attempt += 1
        try:
            asyncio.run(_probe(settings.sqlalchemy_url))
            logger.info("database_ready", extra={"attempt": attempt})
            return
        except Exception as exc:
            if time.monotonic() >= deadline:
                logger.error("database_unavailable", extra={"error": str(exc)})
                raise SystemExit(1) from exc
            logger.info("waiting_for_database", extra={"attempt": attempt, "error": str(exc)})
            time.sleep(delay)
            delay = min(delay * 2, 5)


def alembic_config(url: str | None = None) -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.attributes["configure_logger"] = False
    if url:
        cfg.attributes["sqlalchemy_url"] = url
    return cfg


def migrate() -> None:
    wait_for_db()
    command.upgrade(alembic_config(), "head")
    logger.info("migrations_applied")


async def _ensure_admin(email: str, password: str, full_name: str) -> str:
    from taskflow.core.security import hash_password
    from taskflow.db.models import User
    from taskflow.db.session import dispose_engine, get_sessionmaker

    email = email.strip().lower()
    try:
        async with get_sessionmaker()() as session:
            user = await session.scalar(select(User).where(User.email == email))
            if user is None:
                session.add(
                    User(
                        email=email,
                        full_name=full_name,
                        password_hash=hash_password(password),
                        role="admin",
                    )
                )
                result = "created"
            elif user.role != "admin":
                user.role = "admin"
                result = "promoted"
            else:
                result = "exists"
            await session.commit()
            return result
    finally:
        await dispose_engine()


def bootstrap() -> None:
    migrate()
    s = get_settings()
    if s.admin_email and s.admin_password:
        result = asyncio.run(_ensure_admin(s.admin_email, s.admin_password, "Administrator"))
        logger.info("admin_bootstrap", extra={"email": s.admin_email, "result": result})


def main(argv: list[str] | None = None) -> None:
    configure_logging(get_settings().log_level)
    parser = argparse.ArgumentParser(prog="taskflow")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("migrate")
    sub.add_parser("bootstrap")
    sub.add_parser("wait-db")
    p_admin = sub.add_parser("create-admin")
    p_admin.add_argument("email")
    p_admin.add_argument("--name", default="Administrator")
    args = parser.parse_args(argv)

    if args.cmd == "migrate":
        migrate()
    elif args.cmd == "bootstrap":
        bootstrap()
    elif args.cmd == "wait-db":
        wait_for_db()
    elif args.cmd == "create-admin":
        password = getpass.getpass("Пароль администратора: ")
        if len(password) < 8:
            sys.exit("Пароль должен быть не короче 8 символов")
        print(asyncio.run(_ensure_admin(args.email, password, args.name)))


if __name__ == "__main__":
    main()
