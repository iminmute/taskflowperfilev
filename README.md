# TaskFlow — backend командного трекера задач

REST API для командного трекера задач (упрощённый аналог Jira/Trello): пользователи,
проекты с ролями участников, задачи с жизненным циклом статусов и оптимистичной
блокировкой, комментарии. Клиентской части нет — работа через HTTP и Swagger UI.

**Стек:** Python 3.12 · FastAPI · PostgreSQL 16 · SQLAlchemy 2 (async, asyncpg) · Alembic ·
argon2id · JWT · pytest · ruff · Docker Compose.

* Swagger UI: http://localhost:8000/docs
* Базовый префикс API: `/api/v1`
* Служебные: `/health`, `/health/ready` (доступны и в корне, и под `/api/v1`)

## Требования

* Docker 24+ и Docker Compose **2.24+** (для `env_file` с `required: false`)
* Для запуска без Docker: Python 3.12+, PostgreSQL 14+, GNU Make

## Быстрый старт

```bash
docker compose up --build        # или: make run
```

Что происходит без ручных действий:

1. `init-secrets` генерирует пароль БД, JWT-секрет и пароль администратора в volume `secrets`
   (только при первом запуске, дальше они сохраняются);
2. поднимается PostgreSQL 16;
3. приложение ждёт готовности БД, применяет миграции, создаёт администратора
   `admin@taskflow.local` и запускает сервер на порту 8000.

```bash
curl http://localhost:8000/health                       # {"status":"ok"}
docker compose exec app cat /secrets/admin_password     # пароль администратора
```

Остановка: `docker compose down` (данные сохраняются), `docker compose down -v` — с удалением данных и секретов.

## Запуск без Docker

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt        # или: make install
cp .env.example .env                       # заполните DB_* и JWT_SECRET
make migrate                               # ожидание БД + миграции
make dev                                   # uvicorn с автоперезагрузкой на :8000
```

Создать администратора вручную: `PYTHONPATH=src python -m taskflow.cli create-admin admin@example.com`.

## Переменные окружения

Полный список с комментариями — в [`.env.example`](.env.example).

| Переменная | По умолчанию | Описание |
|---|---|---|
| `DATABASE_URL` | — | Полный URL PostgreSQL; если не задан, собирается из `DB_*` |
| `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER` | `localhost`, `5432`, `taskflow`, `taskflow` | Параметры подключения |
| `DB_PASSWORD` / `DB_PASSWORD_FILE` | — | Пароль БД или путь к файлу с ним |
| `DB_POOL_SIZE` | `10` | Размер пула соединений |
| `DB_CONNECT_TIMEOUT` | `60` | Сколько секунд ждать БД при старте |
| `JWT_SECRET` / `JWT_SECRET_FILE` | — | **Обязательно.** Секрет подписи JWT, ≥ 32 символов |
| `ACCESS_TOKEN_TTL_SECONDS` | `900` | Время жизни access-токена (15 минут) |
| `REFRESH_TOKEN_TTL_SECONDS` | `604800` | Время жизни refresh-токена (7 дней) |
| `CORS_ORIGINS` | пусто | Разрешённые источники CORS через запятую |
| `MAX_BODY_BYTES` | `1048576` | Максимальный размер тела запроса (больше — 413) |
| `LOGIN_RATE_LIMIT`, `LOGIN_RATE_WINDOW_SECONDS` | `5`, `60` | Лимит неудачных входов на IP+email |
| `ADMIN_EMAIL`, `ADMIN_PASSWORD` / `ADMIN_PASSWORD_FILE` | — | Администратор, создаваемый при старте |
| `LOG_LEVEL` | `INFO` | Уровень логирования |

## Тесты

```bash
make test               # unit + integration + acceptance in-process, отчёт о покрытии
make lint               # ruff check + ruff format --check
```

Для `make test` нужен PostgreSQL: тестовая БД задаётся в `TEST_DATABASE_URL`
(по умолчанию `postgresql://taskflow:taskflow@localhost:5432/taskflow_test`).
**Схема этой БД пересоздаётся при каждом прогоне.** Отчёт о покрытии в HTML — `reports/htmlcov/`.

Структура:

| Каталог | Что внутри |
|---|---|
| `tests/unit/` | Чистая логика без БД: статусы, rate limit, JWT, пароли, валидация, конфигурация |
| `tests/integration/` | Проверки в БД (хеши, мягкое удаление, каскады, индексы), N+1 (LST-15), нагрузка (LST-16), SIGTERM (NFR-07), миграции (NFR-06), `/health/ready` без БД |
| `tests/acceptance/` | Все HTTP-сценарии раздела 12 ТЗ; имена тестов совпадают с ID (`test_tsk_14_...`) |

Результат последнего прогона: **243 теста, покрытие 93 %**, p95 списка задач на 10 000 записей — ≈ 26 мс.

### Acceptance-тесты против работающего сервиса («чёрный ящик»)

```bash
docker compose up -d
export ADMIN_EMAIL=admin@taskflow.local
export ADMIN_PASSWORD=$(docker compose exec -T app cat /secrets/admin_password)
export JWT_SECRET=$(docker compose exec -T app cat /secrets/jwt_secret)   # нужен только для AUTH-13
BASE_URL=http://localhost:8000/api/v1 pytest tests/acceptance -v          # или: make test-acceptance
```

В этом режиме тесты ходят только по HTTP. Пропускаются три проверки, которым нужен доступ
внутрь процесса (искусственная 500-я ошибка, chunked-тело, разрешённый CORS-источник), —
они выполняются в `make test`.

## Примеры запросов

```bash
API=http://localhost:8000/api/v1

# Регистрация и вход
curl -s -X POST $API/auth/register -H 'Content-Type: application/json' \
  -d '{"email":"anna@example.com","password":"Secret123","full_name":"Анна"}'

TOKENS=$(curl -s -X POST $API/auth/login -H 'Content-Type: application/json' \
  -d '{"email":"anna@example.com","password":"Secret123"}')
ACCESS=$(echo "$TOKENS" | python3 -c 'import sys,json; print(json.load(sys.stdin)["access_token"])')
REFRESH=$(echo "$TOKENS" | python3 -c 'import sys,json; print(json.load(sys.stdin)["refresh_token"])')
AUTH="Authorization: Bearer $ACCESS"

# Профиль
curl -s $API/users/me -H "$AUTH"

# Проект и участник
PROJECT=$(curl -s -X POST $API/projects -H "$AUTH" -H 'Content-Type: application/json' \
  -d '{"name":"Website","description":"Редизайн сайта"}' \
  | python3 -c 'import sys,json; print(json.load(sys.stdin)["id"])')
curl -s -X POST $API/projects/$PROJECT/members -H "$AUTH" -H 'Content-Type: application/json' \
  -d '{"email":"boris@example.com","role":"member"}'

# Задача: создание, смена статуса с version, список с фильтрами
TASK=$(curl -s -X POST $API/projects/$PROJECT/tasks -H "$AUTH" -H 'Content-Type: application/json' \
  -d '{"title":"Сверстать главную","priority":"high","due_date":"2026-12-20"}')
TASK_ID=$(echo "$TASK" | python3 -c 'import sys,json; print(json.load(sys.stdin)["id"])')
curl -s -X PATCH $API/tasks/$TASK_ID -H "$AUTH" -H 'Content-Type: application/json' \
  -d '{"version":1,"status":"in_progress"}'
curl -s "$API/projects/$PROJECT/tasks?status=todo,in_progress&sort=-priority,created_at&page_size=10" -H "$AUTH"

# Комментарий
curl -s -X POST $API/tasks/$TASK_ID/comments -H "$AUTH" -H 'Content-Type: application/json' \
  -d '{"body":"Макет согласован"}'

# Обновление токенов и выход
curl -s -X POST $API/auth/refresh -H 'Content-Type: application/json' -d "{\"refresh_token\":\"$REFRESH\"}"
curl -s -X POST $API/auth/logout -H "$AUTH" -H 'Content-Type: application/json' \
  -d "{\"refresh_token\":\"$REFRESH\"}"
```

Смена пароля: `PATCH /users/me` с `{"current_password": "...", "new_password": "..."}`.

## Формат ошибок

```json
{
  "error": {
    "code": "validation_error",
    "message": "Некорректные данные запроса",
    "details": [{"field": "email", "issue": "invalid_format", "message": "Некорректный формат email"}]
  }
}
```

| Статус | Коды |
|---|---|
| 400 | `bad_request` (некорректный JSON) |
| 401 | `unauthorized`, `invalid_credentials`, `token_expired` |
| 403 | `forbidden`, `account_disabled` |
| 404 | `not_found`, `user_not_found` |
| 405 | `method_not_allowed` |
| 409 | `email_taken`, `version_conflict`, `invalid_status_transition`, `project_archived`, `last_owner`, `already_member`, `cannot_block_self` |
| 413 | `payload_too_large` |
| 422 | `validation_error` |
| 429 | `rate_limited` (с заголовком `Retry-After`) |
| 500 | `internal_error` (без деталей исключения) |

## Архитектура

Кратко (подробно — в [`docs/architecture.md`](docs/architecture.md), схема БД — в
[`docs/er-diagram.md`](docs/er-diagram.md)):

* **Слои:** `api/` (HTTP) → `services/` (бизнес-правила и права) → `db/` (модели). Сервисы
  бросают типизированные исключения, один обработчик превращает их в единый формат ошибки.
* **Защита от IDOR:** любой ресурс читается одним запросом с JOIN на членство текущего
  пользователя в проекте; чужой ресурс не находится — 404.
* **Оптимистичная блокировка:** условный `UPDATE ... WHERE version = :v RETURNING`; из двух
  одновременных изменений проходит ровно одно.
* **Refresh-токены:** хранится только SHA-256; ротация с цепочками — повторное использование
  обменянного токена отзывает всю цепочку.
* **Без N+1:** список задач с исполнителями и `total` — один SQL-запрос (`LEFT JOIN` +
  `count(*) OVER ()`).
* **Наблюдаемость:** JSON-логи, `X-Request-ID`, `user_id` в каждой строке журнала.
* **Эксплуатация:** миграции и ожидание БД при старте, graceful shutdown, секреты
  генерируются при первом запуске и не хранятся в репозитории.

## Структура репозитория

```
taskflow/
├── src/taskflow/        исходный код (api, services, schemas, db, core)
├── migrations/          миграции Alembic
├── tests/
│   ├── unit/            модульные тесты
│   ├── integration/     тесты с реальной БД
│   └── acceptance/      контрактные тесты API (раздел 12 ТЗ)
├── docs/                ER-диаграмма, архитектура
├── docker/entrypoint.sh
├── Dockerfile
├── docker-compose.yml
├── .env.example
├── Makefile             make run | make test | make lint | make migrate
└── README.md
```
