ENV_FILE ?= .env
COMPOSE_FILE ?= docker-compose.yml
DC := docker compose --env-file $(ENV_FILE) -f $(COMPOSE_FILE)

.PHONY: up down down-volumes build restart logs ps help

up:
	$(DC) up -d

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

help:
	@echo "Available commands:"
	@echo "  make up              - Start services"
	@echo "  make down            - Stop services"
	@echo "  make down-volumes    - Stop services and delete volumes"
	@echo "  make build           - Build images"
	@echo "  make restart         - Restart services"
	@echo "  make logs            - Follow logs"
	@echo "  make ps              - Show service status"