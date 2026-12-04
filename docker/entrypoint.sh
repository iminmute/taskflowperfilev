#!/bin/sh
# Ожидание БД, миграции, создание администратора — затем запуск сервера.
# exec делает uvicorn PID 1: SIGTERM от docker stop попадает прямо в него,
# и он корректно завершает текущие запросы (graceful shutdown).
set -e

python -m taskflow.cli bootstrap

exec uvicorn taskflow.main:app \
    --host 0.0.0.0 \
    --port "${PORT:-8000}" \
    --proxy-headers \
    --forwarded-allow-ips="${FORWARDED_ALLOW_IPS:-127.0.0.1}" \
    --timeout-graceful-shutdown "${GRACEFUL_SHUTDOWN_TIMEOUT:-30}" \
    --no-access-log
