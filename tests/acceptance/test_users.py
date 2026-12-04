"""12.2. Пользователи и администрирование (USR)."""

from __future__ import annotations

import time

import pytest

from tests.helpers import assert_error, ts


def test_usr_01_me(api):
    user = api.user(full_name="Мария")
    resp = api.get("/users/me", user)
    assert resp.status_code == 200
    assert resp.json()["id"] == user.id
    assert resp.json()["email"] == user.email
    assert resp.json()["full_name"] == "Мария"


def test_usr_02_update_full_name(api):
    user = api.user()
    before = api.get("/users/me", user).json()
    time.sleep(0.01)
    resp = api.patch("/users/me", user, json={"full_name": "Новое Имя"})
    assert resp.status_code == 200
    assert resp.json()["full_name"] == "Новое Имя"
    assert ts(resp.json()["updated_at"]) > ts(before["updated_at"])


def test_usr_03_full_name_too_long(api):
    user = api.user()
    assert_error(api.patch("/users/me", user, json={"full_name": "x" * 101}), 422)


def test_usr_04_wrong_current_password(api):
    user = api.user()
    resp = api.patch(
        "/users/me", user, json={"current_password": "Wrong12345", "new_password": "NewPass123"}
    )
    assert_error(resp, 422, "validation_error")
    assert api.login(user.email, user.password).status_code == 200
    assert api.login(user.email, "NewPass123").status_code == 401


def test_usr_05_change_password(api):
    user = api.user()
    resp = api.patch(
        "/users/me",
        user,
        json={"current_password": user.password, "new_password": "NewPass123"},
    )
    assert resp.status_code == 200
    assert api.login(user.email, user.password).status_code == 401
    assert api.login(user.email, "NewPass123").status_code == 200


@pytest.mark.star
def test_usr_06_password_change_revokes_refresh(api):
    user = api.user()
    old_refresh = user.refresh
    api.patch(
        "/users/me", user, json={"current_password": user.password, "new_password": "NewPass123"}
    )
    assert_error(api.post("/auth/refresh", json={"refresh_token": old_refresh}), 401)


def test_usr_07_cannot_change_role_and_email(api):
    user = api.user()
    resp = api.patch(
        "/users/me", user, json={"role": "admin", "email": "hacker@test.local", "full_name": "X"}
    )
    assert resp.status_code in (200, 422)
    me = api.get("/users/me", user).json()
    assert me["role"] == "user"
    assert me["email"] == user.email


def test_usr_08_admin_list_forbidden_for_user(api):
    user = api.user()
    assert_error(api.get("/admin/users", user), 403, "forbidden")


def test_usr_09_admin_list(api):
    admin = api.admin()
    api.user()
    resp = api.get("/admin/users", admin, params={"page_size": 5})
    assert resp.status_code == 200
    body = resp.json()
    assert set(body) >= {"items", "page", "page_size", "total"}
    assert body["page_size"] == 5 and len(body["items"]) <= 5
    for item in body["items"]:
        assert "password_hash" not in item and "password" not in item


def test_usr_09b_admin_list_search(api):
    admin = api.admin()
    target = api.user()
    resp = api.get("/admin/users", admin, params={"q": target.email.upper()})
    assert [u["id"] for u in resp.json()["items"]] == [target.id]


def test_usr_10_block_user(api):
    admin = api.admin()
    user = api.user()
    resp = api.patch(f"/admin/users/{user.id}", admin, json={"is_active": False})
    assert resp.status_code == 200
    assert resp.json()["is_active"] is False
    assert_error(api.get("/users/me", user), 401)
    assert_error(api.login(user.email, user.password), 403, "account_disabled")
    assert_error(api.post("/auth/refresh", json={"refresh_token": user.refresh}), 401)


def test_usr_11_unblock_user(api):
    admin = api.admin()
    user = api.user()
    api.patch(f"/admin/users/{user.id}", admin, json={"is_active": False})
    resp = api.patch(f"/admin/users/{user.id}", admin, json={"is_active": True})
    assert resp.status_code == 200
    assert api.login(user.email, user.password).status_code == 200


def test_usr_admin_cannot_block_self(api):
    admin = api.admin()
    assert_error(api.patch(f"/admin/users/{admin.id}", admin, json={"is_active": False}), 409)


def test_usr_admin_unknown_user(api):
    admin = api.admin()
    resp = api.patch(
        "/admin/users/00000000-0000-0000-0000-000000000000", admin, json={"is_active": False}
    )
    assert_error(resp, 404)
