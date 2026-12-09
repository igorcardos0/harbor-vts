# Harbor VTS

Real-time maritime traffic monitoring, in the style of a VTS (Vessel Traffic Service) console.
Ingests AIS data, processes it through Kafka, stores it in PostgreSQL/PostGIS and shows vessels, alerts and playback on a web map.

> 🚧 Em construção. Veja o progresso em [`docs/ROADMAP.md`](docs/ROADMAP.md).

<!-- Coloque aqui um GIF do mapa ao vivo quando o marco M4 estiver pronto -->

## Features
- Live map with hundreds or thousands of vessels (MapLibre + deck.gl, WebGL)
- AIS ingestion from AISStream or a built-in vessel simulator
- Kafka pipeline with idempotent consumers, retries and dead-letter topic
- Alerts: zone entry, speed limit, collision risk (CPA/TCPA)
- Track playback over the last 24h
- Role-based access (viewer, operator, admin)

## Architecture
```mermaid
flowchart LR
  A[AISStream WS] --> I[ingestor]
  S[simulator] --> I
  I -->|ais.raw.v1| K[(Kafka)]
  K --> P[processor]
  P -->|vessel.position.v1| K
  P --> DB[(PostgreSQL + PostGIS)]
  K --> AL[alert-engine]
  AL -->|alert.v1| K
  AL --> DB
  K --> API[FastAPI REST + WebSocket]
  DB --> API
  API --> WEB[React + MapLibre + deck.gl]
```

## Stack
Python 3.12 · FastAPI · asyncio · aiokafka · Kafka · PostgreSQL 16 + PostGIS · SQLAlchemy 2 · Alembic · React · TypeScript · Vite · MapLibre GL · deck.gl · TanStack Query · Jotai · Tailwind · Radix · Storybook · pytest · Vitest · Playwright · k6 · Docker · GitHub Actions

## Running locally

Requirements: Docker with Compose, [uv](https://docs.astral.sh/uv/), Node 22+ and pnpm.

Current state (milestone M0): infrastructure and tooling only. Services, API and web app arrive in the next milestones.

```bash
cp .env.example .env
uv sync --all-packages   # Python workspace
make up                  # Kafka (KRaft), topics, PostGIS, kafka-ui at http://localhost:8080
make lint
make test
make down
```

Planned for the next milestones: `make migrate` (M2), `make sim` (M1) and the web app at http://localhost:5173 (M4).

Kafka is reachable from the host at `localhost:9094` and from other containers at `kafka:9092`.

## Technical decisions
See [`docs/adr`](docs/adr).

## Performance
<!-- Preencher no marco M7: navios simultâneos, FPS, latência ponta a ponta, msgs/s -->
