"""Единый формат ошибок API и обработчики исключений.

Любая ошибка возвращается как:
    {"error": {"code": "...", "message": "...", "details": [...]}}
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException


class AppError(Exception):
    status_code: int = 400
    code: str = "bad_request"
    message: str = "Некорректный запрос"

    def __init__(
        self,
        message: str | None = None,
        *,
        code: str | None = None,
        details: list[dict[str, Any]] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.message = message or self.message
        self.code = code or self.code
        self.details = details
        self.headers = headers
        super().__init__(self.message)


class BadRequest(AppError):
    status_code = 400
    code = "bad_request"
    message = "Некорректный запрос"


class Unauthorized(AppError):
    status_code = 401
    code = "unauthorized"
    message = "Требуется аутентификация"

    def __init__(self, message: str | None = None, *, code: str | None = None) -> None:
        super().__init__(message, code=code, headers={"WWW-Authenticate": "Bearer"})


class Forbidden(AppError):
    status_code = 403
    code = "forbidden"
    message = "Недостаточно прав для выполнения действия"


class NotFound(AppError):
    status_code = 404
    code = "not_found"
    message = "Ресурс не найден"


class Conflict(AppError):
    status_code = 409
    code = "conflict"
    message = "Конфликт состояния ресурса"


class ValidationFailed(AppError):
    status_code = 422
    code = "validation_error"
    message = "Некорректные данные запроса"

    def __init__(self, field: str, issue: str, message: str | None = None) -> None:
        detail = {"field": field, "issue": issue}
        if message:
            detail["message"] = message
        super().__init__(details=[detail])


class RateLimited(AppError):
    status_code = 429
    code = "rate_limited"
    message = "Слишком много запросов, повторите позже"

    def __init__(self, retry_after: int) -> None:
        super().__init__(headers={"Retry-After": str(retry_after)})


class PayloadTooLarge(AppError):
    status_code = 413
    code = "payload_too_large"
    message = "Тело запроса превышает допустимый размер"


def error_body(code: str, message: str, details: list[dict[str, Any]] | None = None) -> dict:
    body: dict[str, Any] = {"code": code, "message": message}
    if details:
        body["details"] = details
    return {"error": body}


def error_response(
    status_code: int,
    code: str,
    message: str,
    details: list[dict[str, Any]] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code, content=error_body(code, message, details), headers=headers
    )


# --- преобразование ошибок валидации pydantic в details -------------------------------

_ISSUE_MAP = {
    "missing": "required",
    "string_too_short": "too_short",
    "string_too_long": "too_long",
    "too_short": "too_short",
    "too_long": "too_long",
    "literal_error": "invalid_choice",
    "enum": "invalid_choice",
    "uuid_parsing": "invalid_format",
    "uuid_type": "invalid_format",
    "date_parsing": "invalid_format",
    "date_from_datetime_parsing": "invalid_format",
    "date_from_datetime_inexact": "invalid_format",
    "datetime_parsing": "invalid_format",
    "datetime_from_date_parsing": "invalid_format",
    "int_parsing": "invalid_format",
    "bool_parsing": "invalid_format",
    "greater_than_equal": "out_of_range",
    "less_than_equal": "out_of_range",
    "greater_than": "out_of_range",
    "less_than": "out_of_range",
    "string_type": "invalid_type",
    "int_type": "invalid_type",
    "model_attributes_type": "invalid_type",
    "dict_type": "invalid_type",
}

_LOCATIONS = {"body", "query", "path", "header", "cookie"}


def _field_name(loc: tuple[Any, ...]) -> str:
    parts = list(loc)
    if len(parts) > 1 and parts[0] in _LOCATIONS:
        parts = parts[1:]
    return ".".join(str(p) for p in parts) or "body"


def validation_details(exc: RequestValidationError) -> list[dict[str, Any]]:
    details = []
    for err in exc.errors():
        err_type = err.get("type", "invalid")
        details.append(
            {
                "field": _field_name(tuple(err.get("loc", ()))),
                "issue": _ISSUE_MAP.get(err_type, err_type),
                "message": err.get("msg", ""),
            }
        )
    return details


async def _app_error_handler(_: Request, exc: AppError) -> JSONResponse:
    return error_response(exc.status_code, exc.code, exc.message, exc.details, exc.headers)


async def _validation_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    if any(e.get("type") == "json_invalid" for e in exc.errors()):
        return error_response(400, "bad_request", "Тело запроса не является корректным JSON")
    return error_response(
        422, "validation_error", "Некорректные данные запроса", validation_details(exc)
    )


_HTTP_CODES = {
    400: ("bad_request", "Некорректный запрос"),
    401: ("unauthorized", "Требуется аутентификация"),
    403: ("forbidden", "Недостаточно прав"),
    404: ("not_found", "Ресурс не найден"),
    405: ("method_not_allowed", "Метод не поддерживается"),
    413: ("payload_too_large", "Тело запроса превышает допустимый размер"),
}


async def _http_exception_handler(_: Request, exc: StarletteHTTPException) -> JSONResponse:
    code, message = _HTTP_CODES.get(exc.status_code, ("http_error", "Ошибка запроса"))
    return error_response(exc.status_code, code, message, headers=getattr(exc, "headers", None))


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, _app_error_handler)  # type: ignore[arg-type]
    app.add_exception_handler(RequestValidationError, _validation_handler)  # type: ignore[arg-type]
    app.add_exception_handler(StarletteHTTPException, _http_exception_handler)  # type: ignore[arg-type]
