"""Конфигурация приложения. Читается только из переменных окружения.

Секреты можно передать напрямую (JWT_SECRET) или через файл (JWT_SECRET_FILE) —
второй вариант используется в docker-compose, чтобы секреты не попадали в репозиторий.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "development"
    log_level: str = "INFO"

    # База данных: либо готовый DATABASE_URL, либо набор параметров.
    database_url: str | None = None
    db_host: str = "localhost"
    db_port: int = 5432
    db_name: str = "taskflow"
    db_user: str = "taskflow"
    db_password: str | None = None
    db_password_file: Path | None = None
    db_pool_size: int = 10
    db_connect_timeout: int = 60  # сколько секунд ждать БД при старте

    # JWT
    jwt_secret: str | None = None
    jwt_secret_file: Path | None = None
    jwt_algorithm: str = "HS256"
    access_token_ttl_seconds: int = 15 * 60
    refresh_token_ttl_seconds: int = 7 * 24 * 60 * 60

    # Безопасность
    cors_origins: str = ""  # список через запятую
    max_body_bytes: int = 1024 * 1024
    login_rate_limit: int = 5
    login_rate_window_seconds: int = 60

    # Начальный администратор (необязательно)
    admin_email: str | None = None
    admin_password: str | None = None
    admin_password_file: Path | None = None

    @model_validator(mode="after")
    def _read_secret_files(self) -> Settings:
        # Пустое значение переменной (например, JWT_SECRET= из .env.example)
        # не перекрывает секрет из файла.
        if not self.jwt_secret and self.jwt_secret_file is not None:
            self.jwt_secret = _read_file(self.jwt_secret_file)
        if not self.db_password and self.db_password_file is not None:
            self.db_password = _read_file(self.db_password_file)
        if not self.admin_password and self.admin_password_file is not None:
            self.admin_password = _read_file(self.admin_password_file)
        if not self.admin_email:
            self.admin_email = None
        if not self.jwt_secret:
            raise ValueError("JWT_SECRET (или JWT_SECRET_FILE) должен быть задан")
        if len(self.jwt_secret) < 32:
            raise ValueError("JWT_SECRET должен быть не короче 32 символов")
        return self

    @property
    def sqlalchemy_url(self) -> str:
        if self.database_url:
            url = self.database_url
            for prefix in ("postgresql://", "postgres://"):
                if url.startswith(prefix):
                    return "postgresql+asyncpg://" + url[len(prefix) :]
            return url
        password = self.db_password or ""
        return (
            f"postgresql+asyncpg://{self.db_user}:{password}"
            f"@{self.db_host}:{self.db_port}/{self.db_name}"
        )

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


def _read_file(path: Path) -> str:
    return path.read_text(encoding="utf-8").strip()


@lru_cache
def get_settings() -> Settings:
    return Settings()
