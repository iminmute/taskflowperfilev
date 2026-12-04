"""12.6. Списки, фильтры, сортировка (LST)."""

from __future__ import annotations

import itertools

import pytest

from tests.helpers import assert_error, ts

STATUSES = ["todo", "in_progress", "done", "cancelled"]
PRIORITIES = ["low", "medium", "high", "critical"]
RANK = {p: i for i, p in enumerate(PRIORITIES)}


@pytest.fixture(scope="module")
def dataset(client):
    """Проект с 30 задачами разных статусов, приоритетов, исполнителей и сроков."""
    from tests.helpers import Api

    api = Api(client)
    owner, project, (u2, u3) = api.team(("member", "member"))
    assignees = itertools.cycle([None, u2.id, u3.id])
    tasks = []
    for i in range(30):
        status = STATUSES[i % 4]
        title = f"Баг №{i}" if i % 5 == 0 else f"Задача {i}"
        day = (i % 28) + 1
        month = 11 if i % 3 == 0 else 12
        task = api.task(
            project,
            owner,
            title=title,
            status=status,
            priority=PRIORITIES[(i * 7) % 4],
            assignee_id=next(assignees),
            due_date=f"2026-{month:02d}-{day:02d}",
        )
        tasks.append(task)
    return {"api": api, "owner": owner, "project": project, "u2": u2, "tasks": tasks}


def _list(dataset, **params):
    api, owner, project = dataset["api"], dataset["owner"], dataset["project"]
    return api.get(f"/projects/{project['id']}/tasks", owner, params=params)


def _all(dataset, **params):
    resp = _list(dataset, page_size=100, **params)
    assert resp.status_code == 200, resp.text
    return resp.json()["items"]


def test_lst_01_defaults(dataset):
    body = _list(dataset).json()
    assert body["page"] == 1
    assert body["page_size"] == 20
    assert len(body["items"]) == 20
    assert body["total"] == 30


def test_lst_02_status(dataset):
    items = _all(dataset, status="todo")
    assert items and all(t["status"] == "todo" for t in items)
    assert len(items) == sum(t["status"] == "todo" for t in dataset["tasks"])


def test_lst_03_multiple_statuses(dataset):
    items = _all(dataset, status="todo,in_progress")
    expected = [t for t in dataset["tasks"] if t["status"] in ("todo", "in_progress")]
    assert len(items) == len(expected)
    assert {t["status"] for t in items} == {"todo", "in_progress"}


def test_lst_04_priority(dataset):
    items = _all(dataset, priority="high")
    assert items and all(t["priority"] == "high" for t in items)


def test_lst_05_assignee(dataset):
    u2 = dataset["u2"]
    items = _all(dataset, assignee_id=u2.id)
    assert items and all(t["assignee_id"] == u2.id for t in items)
    assert all(t["assignee"]["id"] == u2.id for t in items)


def test_lst_06_due_range(dataset):
    items = _all(dataset, due_before="2026-12-31", due_after="2026-12-01")
    expected = [t for t in dataset["tasks"] if "2026-12-01" <= t["due_date"] <= "2026-12-31"]
    assert len(items) == len(expected) > 0
    assert all("2026-12-01" <= t["due_date"] <= "2026-12-31" for t in items)


def test_lst_07_search_case_insensitive(dataset):
    lower = _all(dataset, q="баг")
    upper = _all(dataset, q="БАГ")
    assert lower == upper
    assert len(lower) == 6
    assert all("баг" in t["title"].lower() for t in lower)


def test_lst_08_sort_created_desc(dataset):
    items = _all(dataset, sort="-created_at")
    stamps = [ts(t["created_at"]) for t in items]
    assert stamps == sorted(stamps, reverse=True)
    assert items[0]["id"] == dataset["tasks"][-1]["id"]


def test_lst_09_sort_priority_rank_then_created(dataset):
    items = _all(dataset, sort="-priority,created_at")
    keys = [(-RANK[t["priority"]], ts(t["created_at"])) for t in items]
    assert keys == sorted(keys)
    assert items[0]["priority"] == "critical"
    assert items[-1]["priority"] == "low"


def test_lst_09b_sort_title_and_due(dataset):
    titles = [t["title"] for t in _all(dataset, sort="title")]
    assert titles == sorted(titles)
    dues = [t["due_date"] for t in _all(dataset, sort="-due_date")]
    assert dues == sorted(dues, reverse=True)


def test_lst_10_unknown_sort_field(dataset):
    resp = _list(dataset, sort="password")
    assert resp.status_code in (400, 422)
    assert resp.json()["error"]["code"] in ("validation_error", "bad_request")


def test_lst_10b_unknown_status_filter(dataset):
    assert_error(_list(dataset, status="finished"), 422)


def test_lst_11_total_after_filter(dataset):
    body = _list(dataset, status="todo", page_size=5, page=2).json()
    expected = sum(t["status"] == "todo" for t in dataset["tasks"])
    assert body["total"] == expected
    assert len(body["items"]) == min(5, max(0, expected - 5))


def test_lst_12_page_out_of_range(dataset):
    body = _list(dataset, page=999).json()
    assert body["items"] == []
    assert body["total"] == 30


@pytest.mark.parametrize("params", [{"page": 0}, {"page_size": -1}, {"page_size": 0}])
def test_lst_13_bad_pagination(dataset, params):
    resp = _list(dataset, **params)
    assert resp.status_code in (400, 422)


def test_lst_14_sql_injection(dataset):
    resp = _list(dataset, q="';DROP TABLE tasks;--")
    assert resp.status_code == 200
    assert resp.json()["items"] == []
    assert _list(dataset).json()["total"] == 30
