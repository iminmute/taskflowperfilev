"""12.7. Комментарии (CMT)."""

from __future__ import annotations

import time

import pytest

from tests.helpers import assert_error, ts


@pytest.fixture
def setup(api):
    owner, project, (member, other, viewer) = api.team(("member", "member", "viewer"))
    task = api.task(project, owner)
    return {
        "owner": owner,
        "member": member,
        "other": other,
        "viewer": viewer,
        "project": project,
        "task": task,
    }


def test_cmt_01_member_adds(api, setup):
    resp = api.post(
        f"/tasks/{setup['task']['id']}/comments", setup["member"], json={"body": "Привет"}
    )
    assert resp.status_code == 201
    assert resp.json()["author_id"] == setup["member"].id
    assert resp.json()["body"] == "Привет"


def test_cmt_02_viewer_cannot_add(api, setup):
    resp = api.post(f"/tasks/{setup['task']['id']}/comments", setup["viewer"], json={"body": "Hi"})
    assert_error(resp, 403)


@pytest.mark.parametrize("body", ["", "x" * 2001])
def test_cmt_03_body_length(api, setup, body):
    resp = api.post(f"/tasks/{setup['task']['id']}/comments", setup["member"], json={"body": body})
    assert_error(resp, 422, "validation_error")


def test_cmt_04_pagination_and_order(api, setup):
    for i in range(25):
        api.comment(setup["task"], setup["member"], body=f"#{i}")
    resp = api.get(
        f"/tasks/{setup['task']['id']}/comments", setup["viewer"], params={"page_size": 10}
    )
    assert resp.status_code == 200
    body = resp.json()
    assert len(body["items"]) == 10
    assert body["total"] == 25
    stamps = [ts(c["created_at"]) for c in body["items"]]
    assert stamps == sorted(stamps)
    assert [c["body"] for c in body["items"]] == [f"#{i}" for i in range(10)]


def test_cmt_05_author_edits(api, setup):
    comment = api.comment(setup["task"], setup["member"])
    time.sleep(0.01)
    resp = api.patch(f"/comments/{comment['id']}", setup["member"], json={"body": "Исправлено"})
    assert resp.status_code == 200
    assert resp.json()["body"] == "Исправлено"
    assert ts(resp.json()["updated_at"]) > ts(comment["updated_at"])


def test_cmt_06_other_member_cannot_edit(api, setup):
    comment = api.comment(setup["task"], setup["member"])
    assert_error(api.patch(f"/comments/{comment['id']}", setup["other"], json={"body": "x"}), 403)


def test_cmt_07_owner_cannot_edit(api, setup):
    comment = api.comment(setup["task"], setup["member"])
    assert_error(api.patch(f"/comments/{comment['id']}", setup["owner"], json={"body": "x"}), 403)


def test_cmt_08_author_and_owner_delete(api, setup):
    own = api.comment(setup["task"], setup["member"])
    foreign = api.comment(setup["task"], setup["member"])
    assert api.delete(f"/comments/{own['id']}", setup["member"]).status_code == 204
    assert api.delete(f"/comments/{foreign['id']}", setup["owner"]).status_code == 204
    items = api.get(f"/tasks/{setup['task']['id']}/comments", setup["owner"]).json()["items"]
    assert items == []


def test_cmt_09_member_cannot_delete_foreign(api, setup):
    comment = api.comment(setup["task"], setup["member"])
    assert_error(api.delete(f"/comments/{comment['id']}", setup["other"]), 403)


def test_cmt_10_deleted_task(api, setup):
    task = setup["task"]
    comment = api.comment(task, setup["member"])
    api.delete(f"/tasks/{task['id']}", setup["owner"])
    assert_error(
        api.post(f"/tasks/{task['id']}/comments", setup["member"], json={"body": "x"}), 404
    )
    assert_error(api.get(f"/tasks/{task['id']}/comments", setup["member"]), 404)
    assert_error(api.patch(f"/comments/{comment['id']}", setup["member"], json={"body": "x"}), 404)


def test_cmt_11_archived_project(api, setup):
    comment = api.comment(setup["task"], setup["member"])
    api.post(f"/projects/{setup['project']['id']}/archive", setup["owner"])
    resp = api.post(f"/tasks/{setup['task']['id']}/comments", setup["member"], json={"body": "x"})
    assert_error(resp, 409, "project_archived")
    resp = api.patch(f"/comments/{comment['id']}", setup["member"], json={"body": "y"})
    assert_error(resp, 409, "project_archived")
    assert_error(api.delete(f"/comments/{comment['id']}", setup["owner"]), 409, "project_archived")


def test_cmt_12_xss_text_returned_as_is(api, setup):
    payload = "<script>alert(1)</script>"
    resp = api.post(
        f"/tasks/{setup['task']['id']}/comments", setup["member"], json={"body": payload}
    )
    assert resp.status_code == 201
    assert resp.headers["content-type"].startswith("application/json")
    assert resp.json()["body"] == payload
