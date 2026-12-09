# Host-side connection strings (the containers use the service names instead).
DB_URL ?= postgresql+asyncpg://harbor:harbor@localhost:5432/harbor

COMPOSE := docker compose -f infra/docker-compose.yml $(if $(wildcard .env),--env-file .env,)

.DEFAULT_GOAL := help

.PHONY: prod-up prod-down k6-ws storybook obs help up down logs ps migrate seed api alerts web sim-busy openapi perf processor reprocess-dlq sim live lint test test-py test-web

help: ## List available commands
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "} {printf "  %-10s %s\n", $$1, $$2}'

up: ## Start infra (kafka, topics, postgis, kafka-ui)
	$(COMPOSE) up -d --wait kafka postgres kafka-ui
	$(COMPOSE) up kafka-init

obs: ## Start Prometheus on http://localhost:9090 (scrapes api, ingestor, processor, alert-engine)
	$(COMPOSE) --profile observability up -d prometheus

down: ## Stop the stack (keeps volumes)
	$(COMPOSE) down

logs: ## Follow logs (usage: make logs s=kafka)
	$(COMPOSE) logs -f $(s)

ps: ## Show container status
	$(COMPOSE) ps

migrate: ## Apply database migrations (needs `make up`)
	cd apps/api && DATABASE_URL=$(DB_URL) uv run alembic upgrade head

seed: ## Create the dev users (admin/operator/viewer @harbor.local, password harbor-dev) and the Santos zones
	DATABASE_URL=$(DB_URL) uv run python -c "from harbor_api.seed import main; main()"

api: ## Run the API at http://localhost:8000 (docs at /docs); needs `make up`, `make migrate`, `make seed`
	KAFKA_BOOTSTRAP=localhost:9094 DATABASE_URL=$(DB_URL) JWT_SECRET=dev-only-secret-change-me-0123456789 uv run python -m harbor_api

alerts: ## Run the alert engine (vessel.position.v1 -> alerts); needs `make up`, `make migrate`, `make seed`
	KAFKA_BOOTSTRAP=localhost:9094 DATABASE_URL=$(DB_URL) uv run python -m harbor_alerts

web: ## Run the web console at http://localhost:5173 (needs `make api`)
	pnpm --dir apps/web install --frozen-lockfile
	pnpm --dir apps/web run dev

openapi: ## Regenerate packages/contracts/openapi.json from the code
	uv run python apps/api/scripts/export_openapi.py

perf: ## Query-plan analysis on synthetic data in a throwaway database (harbor_perf)
	docker exec harbor-postgres psql -U harbor -d postgres -qc "DROP DATABASE IF EXISTS harbor_perf" -c "CREATE DATABASE harbor_perf"
	cd apps/api && DATABASE_URL=postgresql+asyncpg://harbor:harbor@localhost:5432/harbor_perf uv run alembic upgrade head
	docker exec -i harbor-postgres psql -U harbor -d harbor_perf -q < infra/perf/seed.sql
	docker exec -i harbor-postgres psql -U harbor -d harbor_perf < infra/perf/queries.sql

processor: ## Run the processor (ais.raw.v1 -> PostgreSQL); needs `make up` and `make migrate`
	KAFKA_BOOTSTRAP=localhost:9094 DATABASE_URL=$(DB_URL) uv run python -m harbor_processor

reprocess-dlq: ## Re-publish dead-lettered messages (ARGS="--error-type X --dry-run")
	KAFKA_BOOTSTRAP=localhost:9094 uv run python services/processor/scripts/reprocess_dlq.py $(ARGS)

SIM_VESSELS ?= 40

sim: ## Run the AIS simulator, calm traffic: 40 vessels, about 1 collision alert per minute (needs `make up`)
	KAFKA_BOOTSTRAP=localhost:9094 SIM_VESSELS=$(SIM_VESSELS) uv run python -m harbor_ingestor

sim-busy: ## Simulator with 300 vessels: a dense map (and a flood of alerts); for visuals and load
	KAFKA_BOOTSTRAP=localhost:9094 SIM_VESSELS=300 uv run python -m harbor_ingestor

live: ## Ingest REAL traffic (Digitraffic, Gulf of Finland) into the local Kafka
	KAFKA_BOOTSTRAP=localhost:9094 AIS_SOURCE=digitraffic uv run python -m harbor_ingestor

lint: ## Ruff, mypy and web lint
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy packages/py-common/src services/ingestor/src services/processor/src services/alert-engine/src apps/api/src
	pnpm --dir apps/web run lint

test: test-py test-web ## Run every test suite

test-py: ## Python tests
	uv run pytest packages/py-common services/ingestor services/processor services/alert-engine apps/api

k6-ws: ## Load test: 500 WebSocket clients against a running API (Docker, ~90 s)
	docker run --rm -i --add-host host.docker.internal:host-gateway -e API_URL=http://host.docker.internal:8000 grafana/k6:latest run - < infra/k6/ws-clients.js

storybook: ## Component catalogue (light and dark) at http://localhost:6006
	pnpm --dir apps/web run storybook

test-web: ## Web tests
	pnpm --dir apps/web run test

prod-up: ## Build and run the whole stack from production images (needs a .env, see .env.example)
	docker compose --env-file .env -f infra/docker-compose.prod.yml up -d --build

prod-down: ## Stop the production-like stack
	docker compose --env-file .env -f infra/docker-compose.prod.yml down
