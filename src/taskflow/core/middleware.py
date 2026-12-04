"""ASGI-middleware: X-Request-ID, журнал запросов, заголовки безопасности,
перехват непредвиденных ошибок и ограничение размера тела запроса."""

from __future__ import annotations

import json
import logging
import re
import time
import uuid
from typing import Any

from starlette.datastructures import Headers, MutableHeaders
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from taskflow.core.errors import error_body
from taskflow.core.logging import request_context

logger = logging.getLogger("taskflow.access")
error_logger = logging.getLogger("taskflow.error")

_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._\-]{1,128}$")

SECURITY_HEADERS = {
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "no-referrer",
    "cross-origin-opener-policy": "same-origin",
}


async def _send_json(send: Send, status: int, body: dict, extra_headers: list | None = None):
    raw = json.dumps(body, ensure_ascii=False).encode()
    headers = [
        (b"content-type", b"application/json"),
        (b"content-length", str(len(raw)).encode()),
        *(extra_headers or []),
    ]
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": raw})


class RequestContextMiddleware:
    """Внешний middleware. Для каждого HTTP-запроса:

    * принимает X-Request-ID от клиента или генерирует новый и возвращает его в ответе;
    * добавляет заголовки безопасности;
    * перехватывает необработанные исключения и отвечает 500 internal_error
      без стек-трейса;
    * пишет одну JSON-строку журнала: method, path, status, duration_ms, request_id, user_id.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        incoming = Headers(scope=scope).get("x-request-id")
        request_id = incoming if incoming and _REQUEST_ID_RE.match(incoming) else uuid.uuid4().hex
        ctx: dict[str, Any] = {"request_id": request_id, "user_id": None}
        token = request_context.set(ctx)
        state = {"status": 500, "started": False}
        start = time.perf_counter()

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                state["status"] = message["status"]
                state["started"] = True
                headers = MutableHeaders(scope=message)
                headers["x-request-id"] = request_id
                for name, value in SECURITY_HEADERS.items():
                    headers.setdefault(name, value)
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        except Exception:
            error_logger.exception("unhandled_exception")
            if not state["started"]:
                await _send_json(
                    send_wrapper,
                    500,
                    error_body("internal_error", "Внутренняя ошибка сервера"),
                )
        finally:
            duration_ms = round((time.perf_counter() - start) * 1000, 2)
            client = scope.get("client")
            logger.info(
                "request",
                extra={
                    "method": scope["method"],
                    "path": scope["path"],
                    "status": state["status"],
                    "duration_ms": duration_ms,
                    "request_id": request_id,
                    "user_id": ctx.get("user_id"),
                    "client_ip": client[0] if client else None,
                },
            )
            request_context.reset(token)


class _BodyTooLarge(HTTPException):
    """Наследник HTTPException: FastAPI пробрасывает его при чтении тела,
    а наш обработчик превращает в 413 payload_too_large."""

    def __init__(self) -> None:
        super().__init__(status_code=413)


class BodySizeLimitMiddleware:
    """Отклоняет запросы с телом больше max_bytes ответом 413.

    Проверяется и заголовок Content-Length, и фактический объём потока
    (на случай chunked-передачи).
    """

    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        too_large = error_body("payload_too_large", "Тело запроса превышает допустимый размер")
        content_length = Headers(scope=scope).get("content-length")
        if content_length is not None:
            try:
                declared = int(content_length)
            except ValueError:
                declared = 0
            if declared > self.max_bytes:
                await _send_json(send, 413, too_large)
                return

        received = 0
        started = False

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    raise _BodyTooLarge
            return message

        async def tracking_send(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracking_send)
        except _BodyTooLarge:
            if not started:
                await _send_json(send, 413, too_large)
