"""Структурированные JSON-логи с request_id и user_id из контекста запроса."""

from __future__ import annotations

import json
import logging
import sys
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

# Контекст текущего запроса. Хранится изменяемый dict, чтобы зависимость аутентификации
# могла дописать user_id, а middleware увидел его при логировании ответа.
request_context: ContextVar[dict[str, Any] | None] = ContextVar("request_context", default=None)

_RESERVED = set(logging.makeLogRecord({}).__dict__) | {"message", "asctime", "color_message"}


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(
                timespec="milliseconds"
            ),
            "level": record.levelname.lower(),
            "logger": record.name,
            "message": record.getMessage(),
        }
        ctx = request_context.get()
        if ctx:
            payload.setdefault("request_id", ctx.get("request_id"))
            if ctx.get("user_id"):
                payload.setdefault("user_id", ctx.get("user_id"))
        for key, value in record.__dict__.items():
            if key not in _RESERVED and not key.startswith("_"):
                payload[key] = value
        if record.exc_info:
            payload["exc_info"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, default=str)


def configure_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level.upper())
    # Логи доступа пишет наш middleware; логи uvicorn переводим в тот же формат.
    for name in ("uvicorn", "uvicorn.error"):
        lg = logging.getLogger(name)
        lg.handlers = []
        lg.propagate = True
    logging.getLogger("uvicorn.access").disabled = True
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)


def set_user_id(user_id: str) -> None:
    ctx = request_context.get()
    if ctx is not None:
        ctx["user_id"] = user_id
