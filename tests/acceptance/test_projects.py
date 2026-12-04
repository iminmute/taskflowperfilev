"""12.3. Проекты (PRJ)."""

from __future__ import annotations

import uuid

import pytest

from tests.helpers import assert_error


def test_prj_01_create(api):
    owner = api.user()
    resp = api.post("/projects", owner, json={"name": "Alpha", "description": "Описание"})
    assert resp.status_code == 201
    project = resp.json()
    assert project["owner_id"] == owner.id
    assert project["is_archived"] is False
    members = api.get(f"/projects/{project['id']}/members", owner).json()["items"]
    assert [(m["user_id"], m["role"]) for m in members] == [(owner.id, "owner")]


@pytest.mark.parametrize("name", ["ab", "x" * 101, "   "])
def test_prj_02_name_length(api, name):
    owner = api.user()
    assert_error(api.post("/projects", owner, json={"name": name}), 422, "validation_error")


def test_prj_03_description_too_long(api):
    owner = api.user()
    resp = api.post("/projects", owner, json={"name": "Valid", "description": "x" * 2001})
    assert_error(resp, 422, "validation_error")


def test_prj_04_only_own_projects(api):
    u1, u2 = api.user(), api.user()
    mine = api.project(u1)
    other = api.project(u2)
    ids = {p["id"] for p in api.get("/projects", u1, params={"page_size": 100}).json()["items"]}
    assert mine["id"] in ids
    assert other["id"] not in ids


def test_prj_05_foreign_project_is_404(api):
    u1, u2 = api.user(), api.user()
    project = api.project(u1)
    assert_error(api.get(f"/projects/{project['id']}", u2), 404, "not_found")


def test_prj_06_pagination(api):
    owner = api.user()
    for i in range(25):
        api.project(owner, name=f"Project {i:02d}")
    resp = api.get("/projects", owner, params={"page": 3, "page_size": 10})
    assert resp.status_code == 200
    body = resp.json()
    assert len(body["items"]) == 5
    assert body["total"] == 25
    assert body["page"] == 3
    assert body["page_size"] == 10


def test_prj_07_page_size_too_big(api):
    owner = api.user()
    err = assert_error(api.get("/projects", owner, params={"page_size": 101}), 422)
    assert err["details"][0]["field"] == "page_size"


def test_prj_08_search(api):
    owner = api.user()
    api.project(owner, name="Project ALPHA one")
    api.project(owner, name="alphabet soup")
    api.project(owner, name="Beta")
    items = api.get("/projects", owner, params={"q": "alpha"}).json()["items"]
    assert sorted(p["name"] for p in items) == ["Project ALPHA one", "alphabet soup"]


def test_prj_08b_search_wildcards_are_literal(api):
    owner = api.user()
    api.project(owner, name="100% done")
    api.project(owner, name="1000 things")
    items = api.get("/projects", owner, params={"q": "0%"}).json()["items"]
    assert [p["name"] for p in items] == ["100% done"]


def test_prj_09_update_by_owner(api):
    owner = api.user()
    project = api.project(owner)
    resp = api.patch(
        f"/projects/{project['id']}", owner, json={"name": "Renamed", "description": "New"}
    )
    assert resp.status_code == 200
    assert resp.json()["name"] == "Renamed"
    assert resp.json()["description"] == "New"


def test_prj_10_update_forbidden_for_member_and_viewer(api):
    _owner, project, (member, viewer) = api.team(("member", "viewer"))
    for user in (member, viewer):
        resp = api.patch(f"/projects/{project['id']}", user, json={"name": "Hacked"})
        assert_error(resp, 403, "forbidden")


def test_prj_11_archive(api):
    owner = api.user()
    project = api.project(owner)
    resp = api.post(f"/projects/{project['id']}/archive", owner)
    assert resp.status_code == 200
    assert resp.json()["is_archived"] is True
    assert api.get(f"/projects/{project['id']}", owner).status_code == 200


def test_prj_11b_archived_filter(api):
    owner = api.user()
    active = api.project(owner)
    archived = api.project(owner)
    api.post(f"/projects/{archived['id']}/archive", owner)
    only_archived = api.get("/projects", owner, params={"archived": "true"}).json()["items"]
    only_active = api.get("/projects", owner, params={"archived": "false"}).json()["items"]
    assert [p["id"] for p in only_archived] == [archived["id"]]
    assert [p["id"] for p in only_active] == [active["id"]]


def test_prj_12_archived_is_read_only(api):
    owner = api.user()
    other = api.user()
    project = api.project(owner)
    api.post(f"/projects/{project['id']}/archive", owner)
    pid = project["id"]
    assert_error(
        api.post(f"/projects/{pid}/tasks", owner, json={"title": "T"}), 409, "project_archived"
    )
    assert_error(
        api.patch(f"/projects/{pid}", owner, json={"name": "New name"}), 409, "project_archived"
    )
    assert_error(
        api.post(f"/projects/{pid}/members", owner, json={"email": other.email, "role": "member"}),
        409,
        "project_archived",
    )
    assert_error(api.post(f"/projects/{pid}/archive", owner), 409, "project_archived")


def test_prj_13_delete_by_owner(api):
    owner = api.user()
    project = api.project(owner)
    task = api.task(project, owner)
    comment = api.comment(task, owner)
    assert api.delete(f"/projects/{project['id']}", owner).status_code == 204
    assert_error(api.get(f"/projects/{project['id']}", owner), 404)
    assert_error(api.get(f"/tasks/{task['id']}", owner), 404)
    assert_error(api.patch(f"/comments/{comment['id']}", owner, json={"body": "x"}), 404)


def test_prj_14_delete_by_member_forbidden(api):
    _owner, project, (member,) = api.team(("member",))
    assert_error(api.delete(f"/projects/{project['id']}", member), 403, "forbidden")


def test_prj_15_unknown_uuid(api):
    owner = api.user()
    assert_error(api.get(f"/projects/{uuid.uuid4()}", owner), 404, "not_found")


def test_prj_16_not_a_uuid(api):
    owner = api.user()
    resp = api.get("/projects/abc", owner)
    assert resp.status_code in (400, 422)
    assert "error" in resp.json()
