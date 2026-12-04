"""Хеширование паролей (argon2id) и работа с JWT."""

from __future__ import annotations

import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from taskflow.config import get_settings

# argon2id с параметрами по умолчанию библиотеки (RFC 9106, low-memory профиль).
_hasher = PasswordHasher()

# Хеш случайного пароля: используется, чтобы проверка несуществующего email
# занимала столько же времени, сколько проверка существующего (защита от перебора email).
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(16))

ACCESS = "access"
REFRESH = "refresh"


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    try:
        return _hasher.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def hash_token(token: str) -> str:
    """SHA-256 от refresh-токена: в БД хранится только хеш."""
    return hashlib.sha256(token.encode()).hexdigest()


class TokenError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code  # token_expired | invalid_token


@dataclass(frozen=True)
class IssuedToken:
    token: str
    jti: uuid.UUID
    expires_at: datetime
    expires_in: int


def _now() -> datetime:
    return datetime.now(UTC)


def _encode(claims: dict) -> str:
    s = get_settings()
    return jwt.encode(claims, s.jwt_secret, algorithm=s.jwt_algorithm)


def create_access_token(user_id: uuid.UUID) -> IssuedToken:
    ttl = get_settings().access_token_ttl_seconds
    now = _now()
    jti = uuid.uuid4()
    exp = now + timedelta(seconds=ttl)
    token = _encode({"sub": str(user_id), "type": ACCESS, "jti": str(jti), "iat": now, "exp": exp})
    return IssuedToken(token=token, jti=jti, expires_at=exp, expires_in=ttl)


def create_refresh_token(user_id: uuid.UUID, family_id: uuid.UUID) -> IssuedToken:
    ttl = get_settings().refresh_token_ttl_seconds
    now = _now()
    jti = uuid.uuid4()
    exp = now + timedelta(seconds=ttl)
    token = _encode(
        {
            "sub": str(user_id),
            "type": REFRESH,
            "jti": str(jti),
            "fam": str(family_id),
            "iat": now,
            "exp": exp,
        }
    )
    return IssuedToken(token=token, jti=jti, expires_at=exp, expires_in=ttl)


def decode_token(token: str, expected_type: str) -> dict:
    s = get_settings()
    try:
        claims = jwt.decode(
            token,
            s.jwt_secret,
            algorithms=[s.jwt_algorithm],
            options={"require": ["sub", "exp", "type", "jti"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise TokenError("token_expired") from exc
    except jwt.PyJWTError as exc:
        raise TokenError("invalid_token") from exc
    if claims.get("type") != expected_type:
        raise TokenError("invalid_token")
    try:
        uuid.UUID(claims["sub"])
    except (ValueError, TypeError) as exc:
        raise TokenError("invalid_token") from exc
    return claims
