# ==============================
# Config
# ==============================

RUN_CMD ?= uv run
PYTHON := $(RUN_CMD) python
PYTEST := $(RUN_CMD) coverage run --parallel-mode -m pytest
ALEMBIC := $(RUN_CMD) alembic

.PHONY: migrate unit-tests integration-tests e2e-tests coverage run lint format clean help

# ==============================
# Colors
# ==============================

BLUE := \033[0;34m
NC := \033[0m

# ==============================
# Logging (minimal)
# ==============================

define log_step
	@echo "\n$(BLUE)==> $(1)$(NC)"
endef

# ==============================
# DB
# ==============================

migrate:
	$(call log_step,🛠️ Migration)
	@$(ALEMBIC) upgrade head

# ==============================
# Tests
# ==============================

unit-tests:
	$(call log_step,🧪 Unit Tests)
	@$(PYTEST) tests/unit

integration-tests:
	$(call log_step,🔗 Integration Tests)
	@$(PYTEST) tests/integration

e2e-tests:
	$(call log_step,🌐 E2E Tests)
	@$(PYTEST) tests/e2e

# ==============================
# Coverage
# ==============================

coverage:
	$(call log_step,📊 Coverage)
	@$(RUN_CMD) coverage combine
	@$(RUN_CMD) coverage report
	@$(RUN_CMD) coverage html

# ==============================
# App
# ==============================

run:
	$(call log_step,🚀 Application)
	@$(PYTHON) -m app.main

# ==============================
# Lint
# ==============================

lint:
	$(call log_step,🧹 Lint)
	@$(RUN_CMD) ruff check --fix .
	@$(RUN_CMD) ruff format --check .
	@$(RUN_CMD) ty check .

format:
	$(call log_step,✨ Format)
	@$(RUN_CMD) ruff check --fix .
	@$(RUN_CMD) ruff format .

# ==============================
# Cleanup
# ==============================

clean:
	$(call log_step,🧼 Cleanup)
	@find . -type f -name "*.pyc" -delete
	@find . -type d -name "__pycache__" -delete
	@rm -rf .pytest_cache .coverage coverage.xml htmlcov

# ==============================
# Help
# ==============================

help:
	@echo "\n$(BLUE)Available commands:$(NC)"
	@echo "  make migrate         	- 🛠️ Migrations"
	@echo "  make run               - 🚀 Application"
	@echo ""
	@echo "  make unit-tests      	- 🧪 Unit"
	@echo "  make integration-tests - 🔗 Integration"
	@echo "  make e2e-tests       	- 🌐 E2E"
	@echo ""
	@echo "  make lint            	- 🧹 Lint"
	@echo "  make format          	- ✨ Format"
	@echo ""
	@echo "  make coverage        	- 📊 Coverage"
	@echo "  make clean           	- 🧼 Cleanup"
