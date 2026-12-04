.PHONY: help install run dev test test-acceptance lint format migrate up down logs

PYTHON ?= python3
export PYTHONPATH := src

help:
	@echo "make install          — установить зависимости (включая dev)"
	@echo "make run              — запустить приложение через docker compose"
	@echo "make dev              — запустить локально с автоперезагрузкой"
	@echo "make migrate          — применить миграции"
	@echo "make test             — все собственные тесты с отчётом о покрытии"
	@echo "make test-acceptance  — acceptance-тесты против BASE_URL (чёрный ящик)"
	@echo "make lint             — линтер и проверка форматирования"
	@echo "make format           — автоформатирование"

install:
	$(PYTHON) -m pip install -r requirements-dev.txt

run up:
	docker compose up --build

down:
	docker compose down

logs:
	docker compose logs -f app

dev:
	$(PYTHON) -m taskflow.cli migrate && \
	$(PYTHON) -m uvicorn taskflow.main:app --reload --host 0.0.0.0 --port 8000

migrate:
	$(PYTHON) -m taskflow.cli migrate

test:
	$(PYTHON) -m pytest tests --cov --cov-report=term-missing --cov-report=html:reports/htmlcov

test-acceptance:
	BASE_URL=$${BASE_URL:-http://localhost:8000/api/v1} $(PYTHON) -m pytest tests/acceptance -v

lint:
	$(PYTHON) -m ruff check src tests migrations
	$(PYTHON) -m ruff format --check src tests migrations

format:
	$(PYTHON) -m ruff check --fix src tests migrations
	$(PYTHON) -m ruff format src tests migrations
