"""Регистрация, вход, ротация refresh-токенов, выход, смена пароля."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from taskflow.core.errors import AppError, Conflict, Unauthorized, ValidationFailed
from taskflow.core.security import (
    REFRESH,
    TokenError,
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    hash_token,
    verify_password,
)
from taskflow.db.models import RefreshToken, User
from taskflow.schemas.users import RegisterRequest, TokenPair, UpdateMeRequest


class AccountDisabled(AppError):
    status_code = 403
    code = "account_disabled"
    message = "Учётная запись заблокирована"


INVALID_CREDENTIALS = "Неверный email или пароль"


def _now() -> datetime:
    return datetime.now(UTC)


async def get_user_by_email(session: AsyncSession, email: str) -> User | None:
    return await session.scalar(select(User).where(func.lower(User.email) == email.lower()))


async def register(session: AsyncSession, data: RegisterRequest) -> User:
    if await get_user_by_email(session, data.email) is not None:
        raise Conflict("Пользователь с таким email уже существует", code="email_taken")
    # role не берётся из запроса: регистрация всегда создаёт обычного пользователя.
    user = User(
        email=data.email,
        full_name=data.full_name,
        password_hash=hash_password(data.password),
        role="user",
    )
    session.add(user)
    try:
        await session.commit()
    except IntegrityError as exc:  # гонка двух одновременных регистраций
        await session.rollback()
        raise Conflict("Пользователь с таким email уже существует", code="email_taken") from exc
    await session.refresh(user)
    return user


async def _issue_pair(
    session: AsyncSession, user_id: uuid.UUID, family_id: uuid.UUID | None = None
) -> tuple[TokenPair, RefreshToken]:
    access = create_access_token(user_id)
    family_id = family_id or uuid.uuid4()
    refresh = create_refresh_token(user_id, family_id)
    row = RefreshToken(
        id=refresh.jti,
        user_id=user_id,
        token_hash=hash_token(refresh.token),
        family_id=family_id,
        expires_at=refresh.expires_at,
    )
    session.add(row)
    pair = TokenPair(
        access_token=access.token, refresh_token=refresh.token, expires_in=access.expires_in
    )
    return pair, row


async def login(session: AsyncSession, email: str, password: str) -> TokenPair:
    user = await get_user_by_email(session, email.strip())
    # verify_password выполняется и для несуществующего email (по фиктивному хешу),
    # поэтому время ответа и сообщение одинаковы в обоих случаях.
    if not verify_password(password, user.password_hash if user else None) or user is None:
        raise Unauthorized(INVALID_CREDENTIALS, code="invalid_credentials")
    if not user.is_active:
        raise AccountDisabled()
    pair, _ = await _issue_pair(session, user.id)
    await session.commit()
    return pair


async def revoke_family(session: AsyncSession, family_id: uuid.UUID) -> None:
    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=_now())
    )


async def revoke_all_for_user(session: AsyncSession, user_id: uuid.UUID) -> None:
    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=_now())
    )


async def refresh(session: AsyncSession, token: str) -> TokenPair:
    invalid = Unauthorized("Недействительный refresh-токен")
    try:
        decode_token(token, REFRESH)
    except TokenError as exc:
        if exc.code == "token_expired":
            raise Unauthorized("Срок действия токена истёк", code="token_expired") from exc
        raise invalid from exc

    # FOR UPDATE: два одновременных обмена одного токена выполняются по очереди,
    # второй увидит токен уже обменянным и сработает защита от повторного использования.
    row = await session.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == hash_token(token)).with_for_update()
    )
    if row is None:
        raise invalid

    if row.revoked_at is not None:
        if row.replaced_by_id is not None:
            # Повторное использование уже обменянного токена: вероятна кража.
            # Отзываем всю цепочку, включая выданный взамен токен.
            await revoke_family(session, row.family_id)
            await session.commit()
        raise invalid

    if row.expires_at <= _now():
        raise Unauthorized("Срок действия токена истёк", code="token_expired")

    user = await session.get(User, row.user_id)
    if user is None or not user.is_active:
        await revoke_family(session, row.family_id)
        await session.commit()
        raise invalid

    pair, new_row = await _issue_pair(session, user.id, row.family_id)
    row.revoked_at = _now()
    row.replaced_by_id = new_row.id
    await session.commit()
    return pair


async def logout(session: AsyncSession, user: User, token: str) -> None:
    """Отзывает refresh-токен (и всю его цепочку — это одна сессия входа).
    Операция идемпотентна: неизвестный или уже отозванный токен не даёт ошибки."""
    row = await session.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == hash_token(token))
    )
    if row is not None and row.user_id == user.id:
        await revoke_family(session, row.family_id)
        await session.commit()


async def update_me(session: AsyncSession, user: User, data: UpdateMeRequest) -> User:
    fields = data.model_fields_set
    if "full_name" in fields:
        if data.full_name is None:
            raise ValidationFailed("full_name", "required", "Имя не может быть пустым")
        user.full_name = data.full_name

    if data.new_password is not None:
        if not data.current_password or not verify_password(
            data.current_password, user.password_hash
        ):
            raise ValidationFailed("current_password", "invalid", "Текущий пароль указан неверно")
        user.password_hash = hash_password(data.new_password)
        # После смены пароля все существующие сессии (refresh-токены) отзываются.
        await revoke_all_for_user(session, user.id)

    await session.commit()
    await session.refresh(user)
    return user
