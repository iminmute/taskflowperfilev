"""Проверки состояния БД после операций API (AUTH-17, TSK-24, каскады, хранение токенов)."""

from __future__ import annotations

from tests.helpers import DEFAULT_PASSWORD


def test_auth_17_password_is_hashed(api, db):
    user = api.user()
    row = db.execute("SELECT password_hash FROM users WHERE id = %s", (user.id,)).fetchone()
    assert row["password_hash"] != DEFAULT_PASSWORD
    assert row["password_hash"].startswith("$argon2id$")


def test_refresh_token_stored_as_hash(api, db):
    user = api.user()
    rows = db.execute(
        "SELECT token_hash, revoked_at FROM refresh_tokens WHERE user_id = %s", (user.id,)
    ).fetchall()
    assert len(rows) == 1
    assert rows[0]["token_hash"] != user.refresh
    assert len(rows[0]["token_hash"]) == 64
    assert user.refresh not in str(rows)


def test_email_stored_lowercase_and_unique_index(api, db):
    resp = api.register(email="MiXeD_Case_Integration@Test.Local")
    assert resp.status_code in (201, 409)
    row = db.execute(
        "SELECT email FROM users WHERE lower(email) = 'mixed_case_integration@test.local'"
    ).fetchone()
    assert row["email"] == "mixed_case_integration@test.local"


def test_tsk_24_soft_delete_keeps_row(api, db):
    owner = api.user()
    task = api.task(api.project(owner), owner)
    assert api.delete(f"/tasks/{task['id']}", owner).status_code == 204
    row = db.execute("SELECT deleted_at FROM tasks WHERE id = %s", (task["id"],)).fetchone()
    assert row is not None
    assert row["deleted_at"] is not None


def test_prj_13_cascade_delete(api, db):
    owner, project, (member,) = api.team(("member",))
    task = api.task(project, owner, assignee_id=member.id)
    api.comment(task, member)
    assert api.delete(f"/projects/{project['id']}", owner).status_code == 204
    pid = project["id"]
    assert (
        db.execute("SELECT count(*) AS c FROM tasks WHERE project_id = %s", (pid,)).fetchone()["c"]
        == 0
    )
    assert (
        db.execute(
            "SELECT count(*) AS c FROM comments WHERE task_id = %s", (task["id"],)
        ).fetchone()["c"]
        == 0
    )
    assert (
        db.execute(
            "SELECT count(*) AS c FROM project_members WHERE project_id = %s", (pid,)
        ).fetchone()["c"]
        == 0
    )


def test_mem_12_unassign_in_db(api, db):
    owner, project, (member,) = api.team(("member",))
    task = api.task(project, owner, assignee_id=member.id)
    api.delete(f"/projects/{project['id']}/members/{member.id}", owner)
    row = db.execute(
        "SELECT assignee_id, version FROM tasks WHERE id = %s", (task["id"],)
    ).fetchone()
    assert row["assignee_id"] is None
    assert row["version"] == 2


def test_schema_indexes_and_constraints(migrated_db, db):
    indexes = {
        r["indexname"]: r["indexdef"]
        for r in db.execute("SELECT indexname, indexdef FROM pg_indexes WHERE schemaname='public'")
    }
    assert "(project_id, status)" in indexes["ix_tasks_project_id_status"]
    assert "(assignee_id)" in indexes["ix_tasks_assignee_id"]
    assert "(task_id, created_at)" in indexes["ix_comments_task_id_created_at"]
    assert "(user_id)" in indexes["ix_project_members_user_id"]
    assert "UNIQUE" in indexes["uq_users_email_lower"]

    fks = {
        r["conname"]: r["confdeltype"]
        for r in db.execute("SELECT conname, confdeltype FROM pg_constraint WHERE contype = 'f'")
    }
    assert fks["fk_comments_task_id_tasks"] == "c"  # CASCADE
    assert fks["fk_project_members_project_id_projects"] == "c"
    assert fks["fk_tasks_project_id_projects"] == "c"
    assert fks["fk_tasks_assignee_id_users"] == "n"  # SET NULL


def test_check_constraints_enforced(migrated_db, db):
    import psycopg
    import pytest

    with pytest.raises(psycopg.errors.CheckViolation):
        db.execute(
            "INSERT INTO users (id, email, password_hash, full_name, role) "
            "VALUES (gen_random_uuid(), 'x@test.local', 'h', 'X', 'superuser')"
        )
