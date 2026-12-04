"""Модульные тесты: пароли, JWT, конфигурация, генерация секретов."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pytest

from taskflow.config import Settings, get_settings
from taskflow.core import security
from taskflow.secrets_init import ensure_secrets

SECRET = "x" * 40


def test_password_hash_and_verify():
    h = security.hash_password("Secret123")
    assert h.startswith("$argon2id$")
    assert security.verify_password("Secret123", h)
    assert not security.verify_password("Secret124", h)
    assert not security.verify_password("Secret123", None)
    assert not security.verify_password("Secret123", "not-a-hash")


def test_hash_token_is_sha256():
    assert len(security.hash_token("abc")) == 64
    assert security.hash_token("abc") == security.hash_token("abc")


def test_access_token_roundtrip():
    uid = uuid.uuid4()
    issued = security.create_access_token(uid)
    claims = security.decode_token(issued.token, security.ACCESS)
    assert claims["sub"] == str(uid)
    assert issued.expires_in == 900


def test_refresh_token_has_family_and_type():
    uid, fam = uuid.uuid4(), uuid.uuid4()
    issued = security.create_refresh_token(uid, fam)
    claims = security.decode_token(issued.token, security.REFRESH)
    assert claims["fam"] == str(fam)
    assert claims["jti"] == str(issued.jti)
    with pytest.raises(security.TokenError) as exc:
        security.decode_token(issued.token, security.ACCESS)
    assert exc.value.code == "invalid_token"


def _forge(**claims) -> str:
    return jwt.encode(claims, get_settings().jwt_secret, algorithm="HS256")


def test_expired_token():
    past = datetime.now(UTC) - timedelta(minutes=1)
    token = _forge(sub=str(uuid.uuid4()), type="access", jti="1", exp=past)
    with pytest.raises(security.TokenError) as exc:
        security.decode_token(token, security.ACCESS)
    assert exc.value.code == "token_expired"


@pytest.mark.parametrize(
    "token",
    [
        "garbage",
        jwt.encode({"sub": "x", "type": "access", "jti": "1", "exp": 9999999999}, "other" * 10),
    ],
)
def test_invalid_tokens(token):
    with pytest.raises(security.TokenError) as exc:
        security.decode_token(token, security.ACCESS)
    assert exc.value.code == "invalid_token"


def test_token_with_non_uuid_subject():
    token = _forge(sub="admin", type="access", jti="1", exp=datetime.now(UTC) + timedelta(hours=1))
    with pytest.raises(security.TokenError):
        security.decode_token(token, security.ACCESS)


def test_alg_none_rejected():
    token = jwt.encode(
        {"sub": str(uuid.uuid4()), "type": "access", "jti": "1", "exp": 9999999999},
        key=None,
        algorithm="none",
    )
    with pytest.raises(security.TokenError):
        security.decode_token(token, security.ACCESS)


# --- конфигурация ---------------------------------------------------------------------


def _settings(**kw) -> Settings:
    base = {"_env_file": None, "jwt_secret": SECRET}
    base.update(kw)
    return Settings(**base)


def test_settings_requires_secret(monkeypatch):
    monkeypatch.delenv("JWT_SECRET", raising=False)
    with pytest.raises(ValueError, match="JWT_SECRET"):
        Settings(_env_file=None, jwt_secret=None)
    with pytest.raises(ValueError, match="32"):
        Settings(_env_file=None, jwt_secret="short")


def test_settings_reads_secret_files(tmp_path, monkeypatch):
    for var in ("JWT_SECRET", "DATABASE_URL", "DB_PASSWORD", "ADMIN_PASSWORD", "ADMIN_EMAIL"):
        monkeypatch.delenv(var, raising=False)
    (tmp_path / "jwt").write_text(SECRET + "\n")
    (tmp_path / "db").write_text("dbpass")
    (tmp_path / "admin").write_text("adminpass")
    s = Settings(
        _env_file=None,
        jwt_secret="",
        jwt_secret_file=tmp_path / "jwt",
        db_password="",
        db_password_file=tmp_path / "db",
        admin_password_file=tmp_path / "admin",
        admin_email="",
        database_url=None,
        db_host="db",
    )
    assert s.jwt_secret == SECRET
    assert s.admin_password == "adminpass"
    assert s.admin_email is None
    assert s.sqlalchemy_url == "postgresql+asyncpg://taskflow:dbpass@db:5432/taskflow"


@pytest.mark.parametrize(
    "url,expected",
    [
        ("postgresql://u:p@h/db", "postgresql+asyncpg://u:p@h/db"),
        ("postgres://u:p@h/db", "postgresql+asyncpg://u:p@h/db"),
        ("postgresql+asyncpg://u:p@h/db", "postgresql+asyncpg://u:p@h/db"),
    ],
)
def test_database_url_normalized(url, expected):
    assert _settings(database_url=url).sqlalchemy_url == expected


def test_cors_origins_list():
    s = _settings(cors_origins=" http://a.example , ,http://b.example")
    assert s.cors_origin_list == ["http://a.example", "http://b.example"]


def test_secrets_init_creates_once(tmp_path):
    created = ensure_secrets(tmp_path / "secrets")
    assert sorted(created) == ["admin_password", "db_password", "jwt_secret"]
    jwt_secret = (tmp_path / "secrets" / "jwt_secret").read_text()
    assert len(jwt_secret) >= 32
    assert ensure_secrets(tmp_path / "secrets") == []
    assert (tmp_path / "secrets" / "jwt_secret").read_text() == jwt_secret


def test_secrets_init_main(tmp_path, monkeypatch, capsys):
    from taskflow import secrets_init

    monkeypatch.setattr("sys.argv", ["secrets_init", str(tmp_path)])
    secrets_init.main()
    assert "created=" in capsys.readouterr().out
