"""Точка входа: сборка FastAPI-приложения."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from taskflow import __version__
from taskflow.api import auth, comments, health, projects, tasks, users
from taskflow.config import get_settings
from taskflow.core.errors import register_exception_handlers
from taskflow.core.logging import configure_logging
from taskflow.core.middleware import BodySizeLimitMiddleware, RequestContextMiddleware
from taskflow.core.ratelimit import SlidingWindowRateLimiter
from taskflow.db.session import dispose_engine

API_PREFIX = "/api/v1"


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    yield
    await dispose_engine()


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)

    app = FastAPI(
        title="TaskFlow API",
        version=__version__,
        description="REST API командного трекера задач.",
        docs_url="/docs",
        redoc_url=None,
        openapi_url="/openapi.json",
        lifespan=lifespan,
    )
    register_exception_handlers(app)
    app.state.login_limiter = SlidingWindowRateLimiter(
        settings.login_rate_limit, settings.login_rate_window_seconds
    )

    # /health доступен и в корне, и под префиксом API.
    app.include_router(health.router)
    app.include_router(health.router, prefix=API_PREFIX, include_in_schema=False)
    for router in (auth.router, users.router, projects.router, tasks.router, comments.router):
        app.include_router(router, prefix=API_PREFIX)

    # Порядок: последний добавленный middleware — внешний.
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=settings.max_body_bytes)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
        expose_headers=["X-Request-ID", "Retry-After"],
        max_age=600,
    )
    app.add_middleware(RequestContextMiddleware)
    return app


app = create_app()
