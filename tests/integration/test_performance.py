"""LST-15 (нет N+1) и LST-16 (p95 < 300 мс на 10 000 задач)."""

from __future__ import annotations

import statistics
import time
from contextlib import contextmanager

import pytest
from sqlalchemy import event

from taskflow.db.session import get_engine


@contextmanager
def count_queries():
    statements: list[str] = []

    def before(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    engine = get_engine().sync_engine
    event.listen(engine, "before_cursor_execute", before)
    try:
        yield statements
    finally:
        event.remove(engine, "before_cursor_execute", before)


@pytest.mark.star
def test_lst_15_no_n_plus_one(api):
    owner, project, members = api.team(("member", "member", "member"))
    for i in range(25):
        api.task(project, owner, assignee_id=members[i % 3].id)

    api.get(f"/projects/{project['id']}/tasks", owner)  # прогрев пула соединений
    with count_queries() as statements:
        resp = api.get(f"/projects/{project['id']}/tasks", owner, params={"page_size": 20})
    assert resp.status_code == 200
    items = resp.json()["items"]
    assert len(items) == 20 and all(t["assignee"] for t in items)
    # 1 — пользователь из токена, 2 — проект и роль, 3 — задачи с исполнителями и total
    assert len(statements) <= 3, statements


@pytest.mark.star
@pytest.mark.slow
def test_lst_16_list_p95_under_300ms(api, db):
    owner, project, members = api.team(("member", "member"))
    member_ids = [owner.id] + [m.id for m in members]
    db.execute(
        """
        INSERT INTO tasks (id, project_id, title, status, priority, assignee_id, creator_id,
                           due_date, version, created_at, updated_at)
        SELECT gen_random_uuid(), %(pid)s, 'Нагрузочная задача ' || g,
               (ARRAY['todo','in_progress','done','cancelled'])[1 + g %% 4],
               (ARRAY['low','medium','high','critical'])[1 + (g * 7) %% 4],
               (%(members)s::uuid[])[1 + g %% 3],
               %(owner)s, DATE '2026-11-01' + (g %% 90), 1,
               now() - make_interval(secs => g), now()
        FROM generate_series(1, 10000) AS g
        """,
        {"pid": project["id"], "members": member_ids, "owner": owner.id},
    )
    db.execute("ANALYZE tasks")

    variants = [
        {},
        {"status": "todo,in_progress"},
        {"sort": "-priority,created_at"},
        {"q": "задача 99"},
        {"priority": "critical", "sort": "due_date"},
        {"assignee_id": members[0].id, "page": 5},
        {"due_after": "2026-12-01", "due_before": "2026-12-31", "page_size": 100},
        {"page": 400, "page_size": 25},
    ]
    path = f"/projects/{project['id']}/tasks"
    for params in variants:  # прогрев
        assert api.get(path, owner, params=params).status_code == 200

    durations = []
    for i in range(200):
        params = variants[i % len(variants)]
        start = time.perf_counter()
        resp = api.get(path, owner, params=params)
        durations.append((time.perf_counter() - start) * 1000)
        assert resp.status_code == 200
    assert api.get(path, owner).json()["total"] == 10000

    p95 = statistics.quantiles(durations, n=100)[94]
    print(f"\nLST-16: p50={statistics.median(durations):.1f} ms, p95={p95:.1f} ms")
    assert p95 < 300
