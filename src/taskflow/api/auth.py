from __future__ import annotations

from fastapi import APIRouter, Request, Response, status

from taskflow.api.deps import CurrentUser, SessionDep
from taskflow.core.errors import RateLimited, Unauthorized
from taskflow.core.ratelimit import SlidingWindowRateLimiter
from taskflow.schemas.users import (
    LoginRequest,
    LogoutRequest,
    RefreshRequest,
    RegisterRequest,
    TokenPair,
    UserOut,
)
from taskflow.services import auth as auth_service

router = APIRouter(prefix="/auth", tags=["auth"])

_ERR_401 = {401: {"description": "Неверные учётные данные или токен"}}


@router.post(
    "/register",
    status_code=status.HTTP_201_CREATED,
    response_model=UserOut,
    summary="Регистрация (публичный)",
    responses={409: {"description": "email_taken"}},
)
async def register(data: RegisterRequest, session: SessionDep) -> UserOut:
    user = await auth_service.register(session, data)
    return UserOut.model_validate(user)


@router.post(
    "/login",
    response_model=TokenPair,
    summary="Вход, выдача пары токенов (публичный)",
    responses={
        **_ERR_401,
        403: {"description": "account_disabled"},
        429: {"description": "rate_limited"},
    },
)
async def login(data: LoginRequest, request: Request, session: SessionDep) -> TokenPair:
    # Лимит считается по неудачным попыткам для пары (IP, email):
    # после 5 неудачных входов за минуту следующие попытки получают 429.
    limiter: SlidingWindowRateLimiter = request.app.state.login_limiter
    client_ip = request.client.host if request.client else "unknown"
    key = f"{client_ip}|{data.email.strip().lower()}"
    retry_after = limiter.check(key)
    if retry_after is not None:
        raise RateLimited(retry_after)
    try:
        return await auth_service.login(session, data.email, data.password)
    except Unauthorized:
        limiter.hit(key)
        raise


@router.post(
    "/refresh",
    response_model=TokenPair,
    summary="Обмен refresh-токена на новую пару (публичный)",
    responses=_ERR_401,
)
async def refresh(data: RefreshRequest, session: SessionDep) -> TokenPair:
    return await auth_service.refresh(session, data.refresh_token)


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Отзыв refresh-токена",
    responses=_ERR_401,
)
async def logout(data: LogoutRequest, user: CurrentUser, session: SessionDep) -> Response:
    await auth_service.logout(session, user, data.refresh_token)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
