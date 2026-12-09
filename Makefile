ENV_FILE ?= .env
COMPOSE_FILE ?= docker-compose.yml
DC := docker compose --env-file $(ENV_FILE) -f $(COMPOSE_FILE)
TEST_DC := docker compose --env-file /dev/null -p auth-service-integration-tests -f docker-compose.test.yml
TEST_DB_URL := postgresql://auth_test:auth_test@127.0.0.1:55432/auth_service_test
TEST_REDIS_PORT := 56379
BACKEND_TARGETS := unit-tests e2e-tests lint format coverage migrate run clean

.PHONY: up setup-local down down-volumes build restart logs ps help create-admin integration-tests $(BACKEND_TARGETS)

up:
	$(DC) up -d

setup-local: up

down:
	$(DC) down

down-volumes:
	$(DC) down -v

build:
	$(DC) build

restart:
	$(DC) restart

logs:
	$(DC) logs -f

ps:
	$(DC) ps

run migrate create-admin: export UV_ENV_FILE := $(abspath $(ENV_FILE))

$(BACKEND_TARGETS):
	$(MAKE) -C backend $@

create-admin:
	@cd backend && uv run --locked python -m app.cli create-admin

integration-tests:
	@set -e; trap '$(TEST_DC) down || exit 1' EXIT; \
	$(TEST_DC) up -d --wait --wait-timeout 60 postgres-test redis-test; \
	"$(MAKE_COMMAND)" -C backend integration-tests TEST_DATABASE_URL="$(TEST_DB_URL)" TEST_REDIS_PORT="$(TEST_REDIS_PORT)"

help:
	@echo "Available commands:"
	@echo "  make up              - Start services"
	@echo "  make setup-local     - Start services and run migrations through Compose"
	@echo "  make down            - Stop services"
	@echo "  make down-volumes    - Stop services and delete volumes"
	@echo "  make build           - Build images"
	@echo "  make restart         - Restart services"
	@echo "  make logs            - Follow logs"
	@echo "  make ps              - Show service status"
	@echo "  make create-admin    - Create a confirmed administrator from the host"
	@echo "  make integration-tests - Run backend integration tests with isolated PostgreSQL and Redis"
	@echo "  Backend commands: $(BACKEND_TARGETS)"
