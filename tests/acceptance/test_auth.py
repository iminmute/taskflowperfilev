"""12.1. Аутентификация (AUTH)."""

from __future__ import annotations

import os
import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pytest

from tests.conftest import BLACK_BOX
from tests.helpers import DEFAULT_PASSWORD, assert_error, unique_email


def test_auth_01_register_ok(api):
    resp = api.register(full_name="Иван Петров")
    assert resp.status_code == 201
    body = resp.json()
    assert uuid.UUID(body["id"])
    assert body["email"].endswith("@test.local")
    assert body["full_name"] == "Иван Петров"
    assert body["role"] == "user"
    assert "password" not in body and "password_hash" not in body


def test_auth_02_email_lowercased(api):
    email = f"USER_{uuid.uuid4().hex.upper()}@Test.Local"
    resp = api.register(email=email)
    assert resp.status_code == 201
    assert resp.json()["email"] == email.lower()


def test_auth_03_duplicate_email_other_case(api):
    email = unique_email()
    assert api.register(email=email).status_code == 201
    assert_error(api.register(email=email.upper()), 409, "email_taken")


def test_auth_04_invalid_email(api):
    err = assert_error(api.register(email="not-an-email"), 422, "validation_error")
    assert any(d["field"] == "email" for d in err["details"])


@pytest.mark.parametrize("password", ["Ab1", "onlyletters", "1234567890"])
def test_auth_05_weak_password(api, password):
    err = assert_error(api.register(password=password), 422, "validation_error")
    assert any(d["field"] == "password" for d in err["details"])


def test_auth_06_empty_body(api):
    err = assert_error(api.post("/auth/register", json={}), 422, "validation_error")
    fields = {d["field"] for d in err["details"]}
    assert {"email", "password", "full_name"} <= fields


def test_auth_07_mass_assignment_role(api):
    resp = api.register(role="admin", is_active=False)
    assert resp.status_code == 201
    assert resp.json()["role"] == "user"
    assert resp.json()["is_active"] is True


def test_auth_08_login_ok(api):
    email = unique_email()
    api.register(email=email)
    resp = api.login(email)
    assert resp.status_code == 200
    body = resp.json()
    assert body["access_token"] and body["refresh_token"]
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == 900


def test_auth_09_invalid_credentials_same_message(api):
    email = unique_email()
    api.register(email=email)
    wrong_password = assert_error(api.login(email, "Wrong12345"), 401, "invalid_credentials")
    no_user = assert_error(api.login(unique_email(), "Wrong12345"), 401, "invalid_credentials")
    assert wrong_password["message"] == no_user["message"]


def test_auth_10_blocked_user_login(api):
    admin = api.admin()
    user = api.user()
    resp = api.patch(f"/admin/users/{user.id}", admin, json={"is_active": False})
    assert resp.status_code == 200
    assert_error(api.login(user.email, user.password), 403, "account_disabled")


def test_auth_11_no_token(api):
    assert_error(api.get("/users/me"), 401)


def test_auth_12_garbage_and_tampered_token(api):
    user = api.user()
    assert_error(api.get("/users/me", headers={"Authorization": "Bearer garbage"}), 401)
    header, payload, signature = user.access.split(".")
    tampered_sig = signature[:-2] + ("AA" if signature[-2:] != "AA" else "BB")
    tampered = f"{header}.{payload}.{tampered_sig}"
    assert_error(api.get("/users/me", headers={"Authorization": f"Bearer {tampered}"}), 401)


def _jwt_secret() -> str:
    secret = os.environ.get("JWT_SECRET")
    if BLACK_BOX and not secret:
        pytest.skip("Для AUTH-13 в режиме чёрного ящика задайте JWT_SECRET сервера")
    if not BLACK_BOX:
        from taskflow.config import get_settings

        secret = get_settings().jwt_secret
    return secret


def test_auth_13_expired_access_token(api):
    user = api.user()
    past = datetime.now(UTC) - timedelta(hours=1)
    token = jwt.encode(
        {
            "sub": user.id,
            "type": "access",
            "jti": str(uuid.uuid4()),
            "iat": past - timedelta(minutes=15),
            "exp": past,
        },
        _jwt_secret(),
        algorithm="HS256",
    )
    assert_error(
        api.get("/users/me", headers={"Authorization": f"Bearer {token}"}), 401, "token_expired"
    )


def test_auth_14_refresh_rotation(api):
    user = api.user()
    resp = api.post("/auth/refresh", json={"refresh_token": user.refresh})
    assert resp.status_code == 200
    pair = resp.json()
    assert pair["access_token"] and pair["refresh_token"] != user.refresh
    assert (
        api.get(
            "/users/me", headers={"Authorization": f"Bearer {pair['access_token']}"}
        ).status_code
        == 200
    )
    assert_error(api.post("/auth/refresh", json={"refresh_token": user.refresh}), 401)


@pytest.mark.star
def test_auth_15_refresh_reuse_revokes_chain(api):
    user = api.user()
    new_refresh = api.post("/auth/refresh", json={"refresh_token": user.refresh}).json()[
        "refresh_token"
    ]
    # повторное использование старого токена
    assert_error(api.post("/auth/refresh", json={"refresh_token": user.refresh}), 401)
    # выданный взамен токен из той же цепочки тоже отозван
    assert_error(api.post("/auth/refresh", json={"refresh_token": new_refresh}), 401)


def test_auth_16_logout_then_refresh(api):
    user = api.user()
    resp = api.post("/auth/logout", user, json={"refresh_token": user.refresh})
    assert resp.status_code == 204
    assert_error(api.post("/auth/refresh", json={"refresh_token": user.refresh}), 401)


@pytest.mark.star
def test_auth_18_login_rate_limit(api):
    email = unique_email()
    api.register(email=email)
    statuses = [api.login(email, "Wrong12345").status_code for _ in range(5)]
    assert statuses == [401] * 5
    sixth = api.login(email, "Wrong12345")
    assert_error(sixth, 429, "rate_limited")
    assert int(sixth.headers["Retry-After"]) > 0
    # даже верный пароль блокируется до истечения окна
    assert api.login(email, DEFAULT_PASSWORD).status_code == 429


def test_auth_refresh_with_access_token_rejected(api):
    user = api.user()
    assert_error(api.post("/auth/refresh", json={"refresh_token": user.access}), 401)


def test_auth_rate_limit_is_per_email(api):
    """Лимит считается по паре IP+email: другой email не блокируется."""
    email = unique_email()
    api.register(email=email)
    for _ in range(6):
        api.login(email, "Wrong12345")
    other = api.user()
    assert api.login(other.email, other.password).status_code == 200
