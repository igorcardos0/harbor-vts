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

Current state (milestone M1): infrastructure plus the AIS simulator publishing to Kafka. The processor, API and web app arrive in the next milestones.

```bash
cp .env.example .env
uv sync --all-packages   # Python workspace
make up                  # Kafka (KRaft), topics, PostGIS, kafka-ui at http://localhost:8080
make sim                 # simulated Santos traffic -> topic ais.raw.v1 (Ctrl+C to stop)
make lint
make test
make down                # keeps the data volumes
```

Open http://localhost:8080 → Topics → `ais.raw.v1` → Messages to watch the traffic.

Planned for the next milestones: `make migrate` (M2) and the web app at http://localhost:5173 (M4).

### Data sources

`AIS_SOURCE` selects where the traffic comes from. Every source is converted to the same event format.

| `AIS_SOURCE` | What it is | Command |
|---|---|---|
| `simulator` (default) | deterministic traffic in Santos, always available | `make sim` |
| `digitraffic` | **real live traffic** in the Gulf of Finland (Fintraffic open data, MQTT over WebSocket) | `make live` |
| `aisstream` | AISStream.io client; the service shuts down on 2026-12-31 and no longer issues keys, so it is only tested against a fake server | needs `AISSTREAM_API_KEY` |

Why these choices: [`docs/adr/0004-fonte-ais.md`](docs/adr/0004-fonte-ais.md) and [`docs/adr/0005-digitraffic.md`](docs/adr/0005-digitraffic.md). What each piece is for: [`docs/GUIA-DO-PROJETO.md`](docs/GUIA-DO-PROJETO.md). Real data: Fintraffic / digitraffic.fi.

### Simulator

300 vessels by default (`SIM_VESSELS`, 4 to 5000), deterministic for a given `SIM_SEED`. Set `SIM_START=2026-12-09T12:00:00Z` to also fix the virtual clock, which makes every `event_id` reproducible. `SIM_SPEED=60` runs a minute of traffic per second.

Four forced scenarios are always present, for the alert engine and the E2E tests:

| Vessel | Behaviour |
|---|---|
| `SIM-COLLISION-A` / `SIM-COLLISION-B` | on crossing courses, CPA ≈ 0.1 NM, TCPA 15 min after the start |
| `SIM-SPEEDER` | 18 kn inside the access channel |
| `SIM-LOSTSIGNAL` | stops transmitting from minute 5 to minute 20 while still sailing |

The geography of the Port of Santos is approximate and not for navigation.

Kafka is reachable from the host at `localhost:9094` and from other containers at `kafka:9092`.

## Technical decisions
See [`docs/adr`](docs/adr).

## Performance
<!-- Preencher no marco M7: navios simultâneos, FPS, latência ponta a ponta, msgs/s -->
