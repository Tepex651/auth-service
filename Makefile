COMPOSE_FILE ?= docker-compose.yml
DC := docker compose --env-file .env -f $(COMPOSE_FILE)
RUN_CMD ?= uv run
PYTEST := $(RUN_CMD) coverage run --parallel-mode -m pytest

.PHONY: up local-cert infra-up migrate down down-volumes build restart logs ps help run-backend run-frontend create-admin
.PHONY: unit-tests integration-tests e2e-tests coverage lint format clean

up: local-cert
	$(MAKE) infra-up
	$(MAKE) migrate
	$(DC) up -d backend frontend
	$(DC) up -d --no-deps --force-recreate --wait --wait-timeout 40 nginx

local-cert:
	@if [ ! -s nginx/.local-tls/auth.localhost.crt ] || [ ! -s nginx/.local-tls/auth.localhost.key ]; then \
		umask 077 && mkdir -p nginx/.local-tls && \
		openssl req -x509 -newkey rsa:2048 -sha256 -nodes -days 365 \
			-subj '/CN=auth.localhost' -addext 'subjectAltName=DNS:auth.localhost' \
			-keyout nginx/.local-tls/auth.localhost.key -out nginx/.local-tls/auth.localhost.crt; \
	fi

infra-up:
	$(DC) up -d --wait db redis mailpit

migrate:
	$(DC) run --rm --build migrate

down:
	$(DC) down

down-volumes:
	$(DC) down -v

build:
	$(DC) build

restart:
	@services=$$($(DC) ps --services --status running) && \
		if [ -n "$$services" ]; then $(DC) restart $$services; fi

logs:
	$(DC) logs -f

ps:
	$(DC) ps

run-backend run-frontend create-admin integration-tests e2e-tests: export UV_ENV_FILE := $(CURDIR)/.env

run-backend:
	@cd backend && uv run --locked python -m app.main

run-frontend:
	@uv run --quiet --no-project npm --prefix frontend run dev -- --host 0.0.0.0

create-admin:
	@cd backend && uv run --locked python -m app.cli create-admin

unit-tests:
	@cd backend && $(PYTEST) tests/unit

integration-tests:
	@cd backend && $(PYTEST) tests/integration

e2e-tests:
	@cd backend && $(PYTEST) tests/e2e

coverage:
	@cd backend && $(RUN_CMD) coverage combine
	@cd backend && $(RUN_CMD) coverage report
	@cd backend && $(RUN_CMD) coverage html

lint:
	@cd backend && $(RUN_CMD) ruff check --fix .
	@cd backend && $(RUN_CMD) ruff format --check .
	@cd backend && $(RUN_CMD) ty check .

format:
	@cd backend && $(RUN_CMD) ruff check --fix .
	@cd backend && $(RUN_CMD) ruff format .

clean:
	@cd backend && find . -type f -name '*.pyc' -delete
	@cd backend && find . -type d -name '__pycache__' -delete
	@cd backend && rm -rf .pytest_cache .coverage coverage.xml htmlcov

help:
	@printf '%s\n' \
		'Local development' \
		'  make up                 Migrate and start the full stack through nginx' \
		'  make infra-up           Start PostgreSQL, Redis, and Mailpit and wait for readiness' \
		'' \
		'Standalone processes' \
		'  make run-backend        Run FastAPI on the host with reload' \
		'  make run-frontend       Run Vite on the host' \
		'' \
		'Database and accounts' \
		'  make migrate            Apply database migrations through Compose' \
		'  make create-admin       Create a confirmed administrator from the host' \
		'' \
		'Compose operations' \
		'  make down               Stop the stack and keep its volumes' \
		'  make build              Rebuild application images' \
		'  make restart            Restart running containers' \
		'  make ps                 Show service status' \
		'  make logs               Follow service logs' \
		'' \
		'Checks' \
		'  make lint               Run backend lint with autofixes and check types' \
		'  make unit-tests         Run backend unit tests' \
		'  make integration-tests  Run integration tests against the shared infrastructure' \
		'  make e2e-tests          Run HTTP E2E tests against the running local API' \
		'  make coverage           Build the coverage report' \
		'' \
		'Maintenance' \
		'  make format             Format backend code' \
		'  make clean              Remove backend caches and coverage files' \
		'  make down-volumes       Stop the stack and delete its volumes'
