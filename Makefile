COMPOSE := docker compose -f infra/docker-compose.yml $(if $(wildcard .env),--env-file .env,)

.DEFAULT_GOAL := help

.PHONY: help up down logs ps sim live lint test test-py test-web

help: ## List available commands
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "} {printf "  %-10s %s\n", $$1, $$2}'

up: ## Start infra (kafka, topics, postgis, kafka-ui)
	$(COMPOSE) up -d --wait kafka postgres kafka-ui
	$(COMPOSE) up kafka-init

down: ## Stop the stack (keeps volumes)
	$(COMPOSE) down

logs: ## Follow logs (usage: make logs s=kafka)
	$(COMPOSE) logs -f $(s)

ps: ## Show container status
	$(COMPOSE) ps

sim: ## Run the AIS simulator against the local Kafka (needs `make up`)
	KAFKA_BOOTSTRAP=localhost:9094 uv run python -m harbor_ingestor

live: ## Ingest REAL traffic (Digitraffic, Gulf of Finland) into the local Kafka
	KAFKA_BOOTSTRAP=localhost:9094 AIS_SOURCE=digitraffic uv run python -m harbor_ingestor

lint: ## Ruff, mypy and web lint
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy packages/py-common/src services/ingestor/src
	pnpm --dir apps/web run lint

test: test-py test-web ## Run every test suite

test-py: ## Python tests
	uv run pytest packages/py-common services/ingestor

test-web: ## Web tests
	pnpm --dir apps/web run test
