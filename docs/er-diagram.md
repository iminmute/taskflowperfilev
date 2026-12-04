# ER-диаграмма TaskFlow

Схема создаётся только миграциями (`migrations/versions/0001_initial_schema.py`).
Все идентификаторы — UUID, все даты — `timestamptz` (UTC), срок задачи — `date`.

```mermaid
erDiagram
    users ||--o{ refresh_tokens : "имеет сессии"
    users ||--o{ project_members : "участвует"
    users ||--o{ projects : "owner_id"
    projects ||--o{ project_members : "состав (CASCADE)"
    projects ||--o{ tasks : "содержит (CASCADE)"
    users |o--o{ tasks : "assignee_id (SET NULL)"
    users ||--o{ tasks : "creator_id"
    tasks ||--o{ comments : "обсуждение (CASCADE)"
    users ||--o{ comments : "author_id"

    users {
        uuid id PK
        varchar email "UNIQUE lower(email), CHECK email = lower(email)"
        varchar password_hash "argon2id"
        varchar full_name "1..100"
        varchar role "user | admin"
        bool is_active
        timestamptz created_at
        timestamptz updated_at
    }

    refresh_tokens {
        uuid id PK "= jti токена"
        uuid user_id FK "CASCADE"
        varchar token_hash "SHA-256, UNIQUE"
        uuid family_id "цепочка ротаций"
        uuid replaced_by_id "кем заменён при ротации"
        timestamptz expires_at
        timestamptz revoked_at
        timestamptz created_at
    }

    projects {
        uuid id PK
        varchar name "3..100"
        text description "до 2000"
        uuid owner_id FK "RESTRICT"
        bool is_archived
        timestamptz created_at
        timestamptz updated_at
    }

    project_members {
        uuid project_id PK, FK "CASCADE"
        uuid user_id PK, FK "CASCADE"
        varchar role "owner | member | viewer"
        timestamptz joined_at
    }

    tasks {
        uuid id PK
        uuid project_id FK "CASCADE"
        varchar title "1..200"
        text description
        varchar status "todo | in_progress | done | cancelled"
        varchar priority "low | medium | high | critical"
        uuid assignee_id FK "nullable, SET NULL"
        uuid creator_id FK "RESTRICT"
        date due_date
        int version "оптимистичная блокировка, >= 1"
        timestamptz created_at
        timestamptz updated_at
        timestamptz deleted_at "мягкое удаление"
    }

    comments {
        uuid id PK
        uuid task_id FK "CASCADE"
        uuid author_id FK "RESTRICT"
        varchar body "1..2000"
        timestamptz created_at
        timestamptz updated_at
    }
```

## Индексы

| Индекс | Назначение |
|---|---|
| `uq_users_email_lower` — UNIQUE `lower(email)` | уникальность email без учёта регистра |
| `uq_refresh_tokens_token_hash` — UNIQUE | поиск refresh-токена по хешу |
| `ix_refresh_tokens_user_id`, `ix_refresh_tokens_family_id` | отзыв всех токенов пользователя / цепочки |
| `pk_project_members (project_id, user_id)` | уникальность пары, проверка членства |
| `ix_project_members_user_id` | список проектов пользователя |
| `ix_projects_owner_id` | FK |
| `ix_tasks_project_id_status` | список задач проекта с фильтром по статусу |
| `ix_tasks_project_id_created_at` | список задач проекта с сортировкой по умолчанию |
| `ix_tasks_assignee_id` | фильтр по исполнителю, `SET NULL` при удалении пользователя |
| `ix_comments_task_id_created_at` | комментарии задачи по порядку (покрывает и `comments(task_id)`) |
| `ix_comments_author_id` | FK |

## Ограничения целостности

* `CHECK` на длины строк и допустимые значения перечислений (`role`, `status`, `priority`) —
  дублируют валидацию API на уровне БД.
* `ON DELETE CASCADE`: участники и задачи удаляются вместе с проектом, комментарии — вместе с задачей.
* `ON DELETE SET NULL` для `tasks.assignee_id`.
* `ON DELETE RESTRICT` для авторства (`creator_id`, `author_id`, `owner_id`) — пользователи не удаляются,
  только блокируются.
