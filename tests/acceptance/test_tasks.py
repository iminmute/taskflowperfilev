"""12.5. Задачи (TSK)."""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from tests.helpers import assert_error, ts


def test_tsk_01_create_defaults(api):
    _owner, project, (member,) = api.team(("member",))
    resp = api.post(f"/projects/{project['id']}/tasks", member, json={"title": "Первая задача"})
    assert resp.status_code == 201
    task = resp.json()
    assert task["status"] == "todo"
    assert task["priority"] == "medium"
    assert task["version"] == 1
    assert task["creator_id"] == member.id
    assert task["assignee_id"] is None
    assert task["project_id"] == project["id"]


def test_tsk_02_viewer_cannot_create(api):
    _owner, project, (viewer,) = api.team(("viewer",))
    assert_error(api.post(f"/projects/{project['id']}/tasks", viewer, json={"title": "T"}), 403)


def test_tsk_03_outsider_cannot_create(api):
    owner = api.user()
    outsider = api.user()
    project = api.project(owner)
    assert_error(api.post(f"/projects/{project['id']}/tasks", outsider, json={"title": "T"}), 404)


@pytest.mark.parametrize("title", ["", "x" * 201])
def test_tsk_04_title_length(api, title):
    owner = api.user()
    project = api.project(owner)
    resp = api.post(f"/projects/{project['id']}/tasks", owner, json={"title": title})
    assert_error(resp, 422, "validation_error")


@pytest.mark.parametrize("field,value", [("priority", "urgent"), ("status", "finished")])
def test_tsk_05_invalid_enum(api, field, value):
    owner = api.user()
    project = api.project(owner)
    resp = api.post(f"/projects/{project['id']}/tasks", owner, json={"title": "T", field: value})
    err = assert_error(resp, 422, "validation_error")
    assert err["details"][0]["field"] == field


def test_tsk_06_assignee_not_member(api):
    owner, outsider = api.user(), api.user()
    project = api.project(owner)
    resp = api.post(
        f"/projects/{project['id']}/tasks", owner, json={"title": "T", "assignee_id": outsider.id}
    )
    err = assert_error(resp, 422)
    assert err["details"][0]["field"] == "assignee_id"


def test_tsk_07_assignee_member(api):
    owner, project, (member,) = api.team(("member",))
    task = api.task(project, owner, assignee_id=member.id)
    assert task["assignee_id"] == member.id
    assert task["assignee"]["id"] == member.id


def test_tsk_08_bad_due_date(api):
    owner = api.user()
    project = api.project(owner)
    resp = api.post(
        f"/projects/{project['id']}/tasks", owner, json={"title": "T", "due_date": "01.12.2026"}
    )
    err = assert_error(resp, 422)
    assert err["details"][0]["field"] == "due_date"


def test_tsk_08b_valid_due_date(api):
    owner = api.user()
    project = api.project(owner)
    task = api.task(project, owner, due_date="2026-12-15")
    assert task["due_date"] == "2026-12-15"


def test_tsk_09_member_gets_task(api):
    owner, project, (viewer,) = api.team(("viewer",))
    task = api.task(project, owner)
    resp = api.get(f"/tasks/{task['id']}", viewer)
    assert resp.status_code == 200
    assert resp.json()["id"] == task["id"]


def test_tsk_10_outsider_gets_404(api):
    owner, outsider = api.user(), api.user()
    task = api.task(api.project(owner), owner)
    assert_error(api.get(f"/tasks/{task['id']}", outsider), 404)


def test_tsk_11_patch_title(api):
    owner = api.user()
    task = api.task(api.project(owner), owner)
    time.sleep(0.01)
    resp = api.patch_task(task, owner, title="Новый заголовок")
    assert resp.status_code == 200
    body = resp.json()
    assert body["title"] == "Новый заголовок"
    assert body["version"] == task["version"] + 1
    assert ts(body["updated_at"]) > ts(task["updated_at"])


def test_tsk_12_patch_without_version(api):
    owner = api.user()
    task = api.task(api.project(owner), owner)
    err = assert_error(api.patch(f"/tasks/{task['id']}", owner, json={"title": "X"}), 422)
    assert err["details"][0]["field"] == "version"


def test_tsk_13_stale_version(api):
    owner = api.user()
    task = api.task(api.project(owner), owner)
    assert api.patch_task(task, owner, title="v2").status_code == 200
    assert_error(api.patch_task(task, owner, title="stale"), 409, "version_conflict")
    current = api.get(f"/tasks/{task['id']}", owner).json()
    assert current["title"] == "v2" and current["version"] == 2


@pytest.mark.star
def test_tsk_14_concurrent_patch(api):
    owner = api.user()
    task = api.task(api.project(owner), owner)

    def do(title):
        return api.patch_task(task, owner, title=title).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = sorted(pool.map(do, ["A", "B"]))
    assert results == [200, 409]
    assert api.get(f"/tasks/{task['id']}", owner).json()["version"] == 2


def test_tsk_15_status_chain(api):
    owner = api.user()
    task = api.task(api.project(owner), owner)
    for status in ("in_progress", "done", "in_progress"):
        resp = api.patch_task(task, owner, status=status)
        assert resp.status_code == 200, resp.text
        task = resp.json()
        assert task["status"] == status


def test_tsk_16_todo_to_done_forbidden(api):
    owner = api.user()
    task = api.task(api.project(owner), owner)
    assert_error(api.patch_task(task, owner, status="done"), 409, "invalid_status_transition")
    assert api.get(f"/tasks/{task['id']}", owner).json()["status"] == "todo"


def test_tsk_17_cancel_and_reopen(api):
    owner = api.user()
    task = api.task(api.project(owner), owner)
    resp = api.patch_task(task, owner, status="cancelled")
    assert resp.status_code == 200
    resp = api.patch_task(resp.json(), owner, status="todo")
    assert resp.status_code == 200


def test_tsk_18_done_to_cancelled_forbidden(api):
    owner = api.user()
    task = api.task(api.project(owner), owner)
    task = api.patch_task(task, owner, status="in_progress").json()
    task = api.patch_task(task, owner, status="done").json()
    assert_error(api.patch_task(task, owner, status="cancelled"), 409, "invalid_status_transition")


def test_tsk_19_unassign(api):
    owner, project, (member,) = api.team(("member",))
    task = api.task(project, owner, assignee_id=member.id)
    resp = api.patch_task(task, owner, assignee_id=None)
    assert resp.status_code == 200
    assert resp.json()["assignee_id"] is None


def test_tsk_20_immutable_fields(api):
    owner = api.user()
    other_project = api.project(owner)
    task = api.task(api.project(owner), owner)
    resp = api.patch_task(
        task,
        owner,
        project_id=other_project["id"],
        creator_id="00000000-0000-0000-0000-000000000000",
        id="00000000-0000-0000-0000-000000000000",
    )
    assert resp.status_code in (200, 422)
    current = api.get(f"/tasks/{task['id']}", owner).json()
    assert current["project_id"] == task["project_id"]
    assert current["creator_id"] == task["creator_id"]
    assert current["id"] == task["id"]


def test_tsk_21_member_cannot_delete_others_task(api):
    _owner, project, (m1, m2) = api.team(("member", "member"))
    task = api.task(project, m1)
    assert_error(api.delete(f"/tasks/{task['id']}", m2), 403)


def test_tsk_22_delete_own_and_owner_any(api):
    owner, project, (member,) = api.team(("member",))
    own = api.task(project, member)
    foreign = api.task(project, member)
    assert api.delete(f"/tasks/{own['id']}", member).status_code == 204
    assert api.delete(f"/tasks/{foreign['id']}", owner).status_code == 204


def test_tsk_23_deleted_task_hidden(api):
    owner = api.user()
    project = api.project(owner)
    task = api.task(project, owner)
    api.task(project, owner)
    before = api.get(f"/projects/{project['id']}/tasks", owner).json()["total"]
    assert api.delete(f"/tasks/{task['id']}", owner).status_code == 204
    assert_error(api.get(f"/tasks/{task['id']}", owner), 404)
    listing = api.get(f"/projects/{project['id']}/tasks", owner).json()
    assert task["id"] not in [t["id"] for t in listing["items"]]
    assert listing["total"] == before - 1
    assert_error(api.patch_task(task, owner, title="x"), 404)
    assert_error(api.delete(f"/tasks/{task['id']}", owner), 404)


def test_tsk_25_patch_in_archived_project(api):
    owner = api.user()
    project = api.project(owner)
    task = api.task(project, owner)
    api.post(f"/projects/{project['id']}/archive", owner)
    assert_error(api.patch_task(task, owner, title="x"), 409, "project_archived")
    assert_error(api.delete(f"/tasks/{task['id']}", owner), 409, "project_archived")


def test_tsk_viewer_cannot_patch(api):
    owner, project, (viewer,) = api.team(("viewer",))
    task = api.task(project, owner)
    assert_error(api.patch_task(task, viewer, title="x"), 403)
    assert_error(api.delete(f"/tasks/{task['id']}", viewer), 403)


def test_tsk_null_title_rejected(api):
    owner = api.user()
    task = api.task(api.project(owner), owner)
    assert_error(api.patch_task(task, owner, title=None), 422)


def test_tsk_patch_assignee_outsider(api):
    owner, outsider = api.user(), api.user()
    task = api.task(api.project(owner), owner)
    assert_error(api.patch_task(task, owner, assignee_id=outsider.id), 422)
