.DEFAULT_GOAL := help

ifeq ($(OS),Windows_NT)
SHELL := powershell.exe
.SHELLFLAGS := -NoProfile -Command
INIT_ENV := if (-not (Test-Path -LiteralPath '.env')) { Copy-Item -LiteralPath '.env.example' -Destination '.env' }
HEALTH_CMD := Invoke-RestMethod -Uri 'http://localhost:8000/api/health' | ConvertTo-Json -Depth 5
NPM := npm.cmd
else
INIT_ENV := test -f .env || cp .env.example .env
HEALTH_CMD := curl --fail --silent http://localhost:8000/api/health && echo
NPM := npm
endif

DOCKER ?= docker
COMPOSE := $(DOCKER) compose

.PHONY: test-unit help init setup setup-backend run up build rebuild stop down clean restart ps logs \
	logs-backend logs-frontend health shell-backend shell-frontend db redis config test test-backend test-frontend \
	dev-deps dev-backend dev-frontend dev-stop

help: ## Show available commands
	@echo "ELEC5623 Group 5 - development commands"
	@echo ""
	@echo "  make init           Create .env if it does not exist"
	@echo "  make setup          Install frontend dependencies for the local IDE"
	@echo "  make run            Build (if needed) and start the whole project"
	@echo "  make stop           Stop and remove containers (keeps data)"
	@echo ""
	@echo "Hybrid development (Docker DB/Redis/storage + Local Frontend/Backend):"
	@echo "  make dev-deps       Start only PostgreSQL, Redis and S3 storage in Docker"
	@echo "  make dev-backend    Run FastAPI locally with uvicorn"
	@echo "  make dev-frontend   Run Vite frontend locally with npm"
	@echo "  make dev-stop       Stop the background db, redis and storage containers"
	@echo ""
	@echo "Other useful commands:"
	@echo "  make up             Start without forcing a rebuild"
	@echo "  make build          Build images"
	@echo "  make rebuild        Rebuild and start all services"
	@echo "  make down           Alias for make stop"
	@echo "  make clean          Remove containers and locally built images (keeps data)"
	@echo "  make restart        Restart all services"
	@echo "  make ps             Show service status"
	@echo "  make logs           Follow logs for all services"
	@echo "  make logs-backend   Follow backend logs"
	@echo "  make logs-frontend  Follow frontend logs"
	@echo "  make test           Run the backend and frontend test suites"
	@echo "  make health         Check backend health endpoint"
	@echo "  make shell-backend  Open a shell in the backend container"
	@echo "  make shell-frontend Open a shell in the frontend container"
	@echo "  make db             Open PostgreSQL psql"
	@echo "  make redis          Open Redis CLI"
	@echo "  make config         Validate and print Compose configuration"

init: ## Create the local environment file
	@$(INIT_ENV)

setup: init ## Install frontend dependencies for local editor type checking
	cd frontend; $(NPM) ci

setup-backend: ## Install backend Python dependencies locally
	python3 -m pip install -r backend/requirements.txt

dev-deps: init ## Start only PostgreSQL (db), Redis and S3 storage in Docker
	-$(COMPOSE) stop backend frontend 2>/dev/null || true
	$(COMPOSE) up --detach db redis storage

dev-stop: ## Stop the background db, redis and storage containers
	$(COMPOSE) stop db redis storage

dev-backend: ## Run backend locally with uvicorn (connecting to Docker db & redis)
	python3 -m uvicorn app.main:app --app-dir backend --reload --port 8000

dev-frontend: ## Run frontend locally with Vite
	cd frontend && $(NPM) run dev

up: init ## Start all services
	$(COMPOSE) up --detach

run: init ## Build if needed and start all services
	$(COMPOSE) up --detach --build

build: ## Build all images
	$(COMPOSE) build

rebuild: init ## Rebuild and start all services
	$(COMPOSE) up --detach --build

stop: ## Stop and remove containers while keeping persistent data
	$(COMPOSE) down --remove-orphans

down: stop ## Alias for stop

clean: ## Remove containers and locally built images while keeping volumes
	$(COMPOSE) down --remove-orphans --rmi local

restart: ## Restart all services
	$(COMPOSE) restart

ps: ## Show service status
	$(COMPOSE) ps

logs: ## Follow logs for all services
	$(COMPOSE) logs --follow --tail=200

logs-backend: ## Follow backend logs
	$(COMPOSE) logs --follow --tail=200 backend

logs-frontend: ## Follow frontend logs
	$(COMPOSE) logs --follow --tail=200 frontend

test: test-backend test-frontend ## Run current backend and frontend test suites

test-unit: ## Run offline backend unit tests without model or database services
	cd backend; python -m unittest discover -s unit_tests -q

test-backend: ## Run the backend test suite against a throwaway database
	$(COMPOSE) exec -T backend sh -c "pip install --quiet --disable-pip-version-check -r requirements-dev.txt && python -m pytest"

test-frontend: ## Run the frontend test suite (needs make setup first)
	cd frontend; $(NPM) test

health: ## Check the backend health endpoint
	@$(HEALTH_CMD)

shell-backend: ## Open a shell in the backend container
	$(COMPOSE) exec backend /bin/sh

shell-frontend: ## Open a shell in the frontend container
	$(COMPOSE) exec frontend /bin/sh

db: ## Open PostgreSQL psql
	$(COMPOSE) exec db sh -c 'psql -U "$$POSTGRES_USER" -d "$$POSTGRES_DB"'

redis: ## Open Redis CLI
	$(COMPOSE) exec redis redis-cli

config: ## Validate and print the resolved Compose configuration
	$(COMPOSE) config
