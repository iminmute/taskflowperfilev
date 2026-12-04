"""12.4. Участники проекта (MEM)."""

from __future__ import annotations

import pytest

from tests.helpers import assert_error, unique_email


def _members(api, project, user):
    resp = api.get(f"/projects/{project['id']}/members", user)
    assert resp.status_code == 200
    return {m["user_id"]: m["role"] for m in resp.json()["items"]}


def test_mem_01_add_member(api):
    owner, u2 = api.user(), api.user()
    project = api.project(owner)
    resp = api.post(
        f"/projects/{project['id']}/members", owner, json={"email": u2.email, "role": "member"}
    )
    assert resp.status_code == 201
    assert resp.json()["user_id"] == u2.id and resp.json()["role"] == "member"
    ids = [p["id"] for p in api.get("/projects", u2).json()["items"]]
    assert project["id"] in ids


def test_mem_01b_add_member_email_case_insensitive(api):
    owner, u2 = api.user(), api.user()
    project = api.project(owner)
    resp = api.post(
        f"/projects/{project['id']}/members",
        owner,
        json={"email": u2.email.upper(), "role": "viewer"},
    )
    assert resp.status_code == 201


def test_mem_02_unknown_email(api):
    owner = api.user()
    project = api.project(owner)
    resp = api.post(
        f"/projects/{project['id']}/members",
        owner,
        json={"email": unique_email(), "role": "member"},
    )
    assert_error(resp, 404)


def test_mem_03_duplicate(api):
    owner, project, (member,) = api.team(("member",))
    resp = api.post(
        f"/projects/{project['id']}/members", owner, json={"email": member.email, "role": "viewer"}
    )
    assert_error(resp, 409)


def test_mem_04_invalid_role(api):
    owner, u2 = api.user(), api.user()
    project = api.project(owner)
    resp = api.post(
        f"/projects/{project['id']}/members", owner, json={"email": u2.email, "role": "superuser"}
    )
    assert_error(resp, 422, "validation_error")


def test_mem_05_member_cannot_add(api):
    _owner, project, (member,) = api.team(("member",))
    u3 = api.user()
    resp = api.post(
        f"/projects/{project['id']}/members", member, json={"email": u3.email, "role": "member"}
    )
    assert_error(resp, 403, "forbidden")


def test_mem_06_downgrade_to_viewer(api):
    owner, project, (u2,) = api.team(("member",))
    resp = api.patch(f"/projects/{project['id']}/members/{u2.id}", owner, json={"role": "viewer"})
    assert resp.status_code == 200
    assert resp.json()["role"] == "viewer"
    assert_error(api.post(f"/projects/{project['id']}/tasks", u2, json={"title": "T"}), 403)


def test_mem_07_last_owner_cannot_downgrade(api):
    owner = api.user()
    project = api.project(owner)
    resp = api.patch(
        f"/projects/{project['id']}/members/{owner.id}", owner, json={"role": "member"}
    )
    assert_error(resp, 409, "last_owner")


def test_mem_08_last_owner_cannot_leave(api):
    owner = api.user()
    project = api.project(owner)
    assert_error(
        api.delete(f"/projects/{project['id']}/members/{owner.id}", owner), 409, "last_owner"
    )


def test_mem_09_second_owner_then_downgrade_first(api):
    u1, project, (u2,) = api.team(("member",))
    pid = project["id"]
    assert (
        api.patch(f"/projects/{pid}/members/{u2.id}", u1, json={"role": "owner"}).status_code == 200
    )
    assert (
        api.patch(f"/projects/{pid}/members/{u1.id}", u1, json={"role": "member"}).status_code
        == 200
    )
    assert _members(api, project, u2) == {u1.id: "member", u2.id: "owner"}
    # owner_id переходит к оставшемуся владельцу
    assert api.get(f"/projects/{pid}", u2).json()["owner_id"] == u2.id
    # бывший владелец теперь не может управлять проектом
    assert_error(api.patch(f"/projects/{pid}", u1, json={"name": "Nope"}), 403)


def test_mem_10_remove_member(api):
    owner, project, (u2,) = api.team(("member",))
    assert api.delete(f"/projects/{project['id']}/members/{u2.id}", owner).status_code == 204
    assert_error(api.get(f"/projects/{project['id']}", u2), 404)


def test_mem_10b_member_can_leave(api):
    owner, project, (u2,) = api.team(("member",))
    assert api.delete(f"/projects/{project['id']}/members/{u2.id}", u2).status_code == 204
    assert u2.id not in _members(api, project, owner)


def test_mem_10c_member_cannot_remove_others(api):
    _owner, project, (member, viewer) = api.team(("member", "viewer"))
    assert_error(api.delete(f"/projects/{project['id']}/members/{viewer.id}", member), 403)


def test_mem_10d_remove_unknown_member(api):
    owner, u2 = api.user(), api.user()
    project = api.project(owner)
    assert_error(api.delete(f"/projects/{project['id']}/members/{u2.id}", owner), 404)


def test_mem_11_viewer_lists_members(api):
    owner, project, (viewer,) = api.team(("viewer",))
    assert _members(api, project, viewer) == {owner.id: "owner", viewer.id: "viewer"}


@pytest.mark.star
def test_mem_12_removed_member_tasks_unassigned(api):
    owner, project, (u2,) = api.team(("member",))
    t1 = api.task(project, owner, assignee_id=u2.id)
    t2 = api.task(project, owner, assignee_id=u2.id)
    assert api.delete(f"/projects/{project['id']}/members/{u2.id}", owner).status_code == 204
    for t in (t1, t2):
        assert api.get(f"/tasks/{t['id']}", owner).json()["assignee_id"] is None
