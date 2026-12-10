# Harbor VTS

Real-time maritime traffic monitoring, in the style of a VTS (Vessel Traffic Service) console.
Ingests AIS data, processes it through Kafka, stores it in PostgreSQL/PostGIS and shows vessels, alerts and playback on a web map.

[![CI](https://github.com/igorcardos0/harbor-vts/actions/workflows/ci.yml/badge.svg)](https://github.com/igorcardos0/harbor-vts/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.12](https://img.shields.io/badge/python-3.12-3776AB?logo=python&logoColor=white)
![React 19](https://img.shields.io/badge/react-19-61DAFB?logo=react&logoColor=black)
![Kafka](https://img.shields.io/badge/kafka-3.9-231F20?logo=apachekafka)
![PostGIS](https://img.shields.io/badge/postgis-16--3.4-336791?logo=postgresql&logoColor=white)

**Live demo:** https://harbor-vts.vercel.app (click **Continue as guest**, no account needed; read-only, two-hour session). Simulated traffic of the Port of Santos. The front end runs on Vercel; the API and the WebSocket run on a VPS behind Caddy (HTTPS).

![Harbor VTS: live map with collision alerts, vessel panel and playback](docs/img/harbor-vts-demo.gif)

Live map with the simulated traffic of the Port of Santos, a collision alert, the vessel panel and the playback of the last minutes.

**Contents:** [Features](#features) · [Architecture](#architecture) · [Stack](#stack) · [Running locally](#running-locally) · [Production deploy](#production-deploy) · [Testing](#testing) · [Performance](#performance) · [Project layout](#project-layout) · [Documentation](#documentation) · [Security](#security) · [Data and credits](#data-and-credits) · [License](#license)

## Features
- Live map with hundreds or thousands of vessels (MapLibre + deck.gl, WebGL)
- AIS ingestion from AISStream or a built-in vessel simulator
- Kafka pipeline with idempotent consumers, retries and dead-letter topic
- Alerts: zone entry, speed limit, collision risk (CPA/TCPA)
- Track playback over the last 24h
- Role-based access (viewer, operator, admin) and a one-click, read-only guest visit
- Observability: structured JSON logs, `/health`, Prometheus metrics on every service
- Production images, HTTPS and a split deploy (front end on Vercel, back end on a VPS)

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

| Layer | Technology | Used for |
|---|---|---|
| Back end | Python 3.12, `uv` workspace | all services and the API |
| | FastAPI, Uvicorn, asyncio | REST + WebSocket API |
| | aiokafka, Apache Kafka 3.9 (KRaft) | event pipeline, retries, dead-letter topic |
| | SQLAlchemy 2 (async), asyncpg, Alembic | database access and versioned migrations |
| | Pydantic v2, jsonschema | settings and event contracts |
| | PyJWT, argon2-cffi | stateless auth and password hashing |
| | Shapely, tenacity, structlog, prometheus-client | geometry, retries, JSON logs, metrics |
| Data | PostgreSQL 16 + PostGIS 3.4 | positions (partitioned, BRIN), last position (GiST), zones, alerts |
| Front end | React 19, TypeScript (strict), Vite | single-page console |
| | MapLibre GL, deck.gl, terra-draw | map, WebGL vessel layers, zone drawing |
| | TanStack Query, Jotai, React Router | server state, local state, routing |
| | Tailwind CSS 4, Storybook | styling and the component catalog |
| Quality | pytest, testcontainers, Vitest, Testing Library, Playwright, k6 | unit, integration, E2E and load tests |
| | ruff, mypy, ESLint, Prettier | lint, types, format |
| Infra | Docker Compose, Caddy 2, GitHub Actions, Prometheus, Vercel, Hetzner VPS | local stack, HTTPS, CI, metrics, hosting |

Every dependency, its version range and why it was chosen: [`docs/STACK.md`](docs/STACK.md).

## Running locally

Requirements: Docker with Compose, [uv](https://docs.astral.sh/uv/), Node 22+ and pnpm.

Status: milestones M0 to M8 are done (see the [roadmap](docs/ROADMAP.md)). AIS source → Kafka → processor → PostgreSQL/PostGIS → REST + WebSocket API → live map in the browser, plus the alert engine (collision risk by CPA/TCPA, restricted zones, speed limit, AIS lost), an alerts panel with toasts and CPA lines on the map, acknowledge for operators and zone drawing for admins. Playback (replay of the last 15 min to 2 h at 1x/10x/60x, with a draggable timeline) is at `/playback`. Observability, load tests and the production deploy are covered below.

![Operator console: live vessels around the Port of Santos](docs/img/console.jpg)

```bash
cp .env.example .env
uv sync --all-packages   # Python workspace
make up                  # Kafka (KRaft), topics, PostGIS, kafka-ui at http://localhost:8080
make migrate             # create the database schema (Alembic)
make seed                # dev users (admin/operator/viewer @harbor.local, password harbor-dev) + Santos zones
make sim                 # simulated Santos traffic, 40 vessels -> topic ais.raw.v1 (Ctrl+C to stop)
make sim-busy            # same with 300 vessels: dense map, many alerts
make processor           # in another terminal: ais.raw.v1 -> PostgreSQL + vessel.position/static topics
make alerts              # in another terminal: vessel.position.v1 -> alerts table + alert.v1 topic
make api                 # in another terminal: http://localhost:8000 (interactive docs at /docs)
make web                 # in another terminal: http://localhost:5173 (the map; sign in with a demo account)
make storybook           # shared UI components, light and dark themes: http://localhost:6006
make obs                 # optional: Prometheus at http://localhost:9090 (every service exposes /metrics)
make lint
make test
make down                # keeps the data volumes
```

Open http://localhost:8080 → Topics → `ais.raw.v1` → Messages to watch the traffic.

Inspect the result:

```bash
docker exec -it harbor-postgres psql -U harbor -d harbor \
  -c "SELECT v.name, v.ship_type_group, round(l.sog_kn::numeric,1) AS sog, l.ts FROM vessels v JOIN vessel_last_position l USING (mmsi) ORDER BY l.ts DESC LIMIT 10"
make reprocess-dlq ARGS="--dry-run"   # count dead-lettered messages without replaying them
```

Try the API without a front end: open http://localhost:8000/docs, call `POST /auth/login` with `operator@harbor.local` / `harbor-dev`, copy the `access_token`, press **Authorize** and try `GET /vessels`, `GET /zones`, `GET /stats`. The WebSocket protocol is in [`docs/API.md`](docs/API.md).

| User | Role | Can |
|---|---|---|
| `viewer@harbor.local` | viewer | read everything |
| `operator@harbor.local` | operator | + acknowledge alerts |
| `admin@harbor.local` | admin | + create, edit and delete zones |

Open http://localhost:5173 and sign in (the demo accounts are one click away on the login page). Click a vessel to see its live data and its last-hour track; `/` focuses the search, `Esc` clears the selection. What each piece is for: [`docs/GUIA-DO-PROJETO.md`](docs/GUIA-DO-PROJETO.md).

### Data sources

`AIS_SOURCE` selects where the traffic comes from. Every source is converted to the same event format.

| `AIS_SOURCE` | What it is | Command |
|---|---|---|
| `simulator` (default) | deterministic traffic in Santos, always available | `make sim` |
| `digitraffic` | **real live traffic** in the Gulf of Finland (Fintraffic open data, MQTT over WebSocket) | `make live` |
| `aisstream` | AISStream.io client; the service shuts down on 2026-12-31 and no longer issues keys, so it is only tested against a fake server | needs `AISSTREAM_API_KEY` |

Why these choices: [`docs/adr/0004-fonte-ais.md`](docs/adr/0004-fonte-ais.md) and [`docs/adr/0005-digitraffic.md`](docs/adr/0005-digitraffic.md). What each piece is for: [`docs/GUIA-DO-PROJETO.md`](docs/GUIA-DO-PROJETO.md). Real data: Fintraffic / digitraffic.fi.

### Simulator

40 vessels by default (`SIM_VESSELS`, 4 to 5000; `make sim-busy` runs 300), deterministic for a given `SIM_SEED`. Set `SIM_START=2026-12-09T12:00:00Z` to also fix the virtual clock, which makes every `event_id` reproducible. `SIM_SPEED=60` runs a minute of traffic per second.

Four forced scenarios are always present, for the alert engine and the E2E tests:

| Vessel | Behaviour |
|---|---|
| `SIM-COLLISION-A` / `SIM-COLLISION-B` | on crossing courses, CPA ≈ 0.1 NM, TCPA 15 min after the start |
| `SIM-SPEEDER` | 18 kn inside the access channel |
| `SIM-LOSTSIGNAL` | stops transmitting from minute 5 to minute 20 while still sailing |

The geography of the Port of Santos is approximate and not for navigation.

Kafka is reachable from the host at `localhost:9094` and from other containers at `kafka:9092`.

## Performance

Measured on a development machine (WSL2, Docker, everything on one host), single processor instance.

| What | Result |
|---|---|
| Processor throughput (validate → PostgreSQL → publish derived events), 50,000 messages, 6 partitions | ~2,400 msg/s (3 runs: 2,358 / 2,399 / 2,448) |
| Load for reference | default simulator ~50 msg/s; 5,000 vessels ~800 msg/s |
| Vessels in the visible area, 200k rows in `vessel_last_position` | 0.41 ms with GiST (23 ms without) |
| Track of one vessel, 1 h, 2.6M rows in `positions` | 0.69 ms (85 ms without the primary-key index) |
| Playback sample, 10 min of a whole area | 18 ms with BRIN summarized (150 ms before) |
| WebSocket, 300 vessels | 1 frame/s per client, 1 item per vessel per frame, however many messages arrive |
| WebSocket, 500 simultaneous clients (k6) | all connected, connect p95 31 ms, 0 frames dropped, 1.6 MB/s in total ([details](docs/perf/carga.md)) |
| Map, 300 / 2,000 / 5,000 vessels | 113 / 105 / 110 FPS on the page, feed updating every second ([details](docs/perf/frontend.md)) |

Query plans and the two index problems they exposed: [`docs/perf/consultas.md`](docs/perf/consultas.md).

## Production deploy

The live demo is split in two on purpose:

```mermaid
flowchart LR
  U[Browser] -->|static files| V[Vercel<br/>React build]
  U -->|REST /api, WebSocket /ws<br/>HTTPS, CORS| C[Caddy on a VPS]
  C --> API[api] --> K[(Kafka)] & DB[(PostGIS)]
```

- **Front end** on Vercel: `apps/web` is built with `VITE_API_URL` pointing at the API.
- **Back end** on a Hetzner VPS: `make prod-up` runs `infra/docker-compose.prod.yml` (Kafka, PostGIS, migrations, API, processor, alert engine, simulator, Caddy). Only Caddy publishes ports (80/443); Caddy issues the HTTPS certificate by itself.
- The WebSocket goes straight to the VPS, because Vercel rewrites do not proxy WebSocket upgrades.

Step by step, environment variables and the rollback routine: [`docs/DEPLOY.md`](docs/DEPLOY.md).

## Testing

```bash
make test        # Python (pytest + testcontainers) and web (Vitest)
make e2e         # Playwright against the real stack with the simulator
make lint        # ruff, mypy, ESLint, Prettier, tsc
```

About 400 Python tests (real PostGIS in containers, no database mocks), 111 web tests and 10 browser E2E tests that drive the whole pipeline. CI runs all three on every push. Strategy and the list of mandatory cases: [`docs/TESTES.md`](docs/TESTES.md).

## Project layout

```
apps/api          FastAPI REST + WebSocket API
apps/web          React console (map, alerts, playback)
services/         ingestor (sources + simulator), processor, alert-engine
packages/         contracts (JSON Schema events, OpenAPI) and py-common
infra/            compose files, Dockerfiles, Caddy, Kafka topics, Prometheus, k6, seeds
docs/             product, domain, architecture, ADRs, performance reports
```

## Documentation

Index with reading order: [`docs/README.md`](docs/README.md). Highlights: [architecture](docs/ARQUITETURA.md), [events](docs/EVENTOS.md), [database](docs/BANCO-DE-DADOS.md), [API](docs/API.md), [domain glossary](docs/DOMINIO.md) and the [architecture decisions](docs/adr). The docs are written in Portuguese; code, commits and this README are in English.

## Security

Passwords use argon2, tokens are short-lived JWTs, login and guest endpoints are rate limited, the API only accepts the configured CORS origins, and containers run as a non-root user. Secrets live in `.env` and are never committed. Reporting a problem: [`SECURITY.md`](SECURITY.md).

## Data and credits

| Data | Source | License / terms |
|---|---|---|
| Land and water outlines (used in a test that keeps simulated vessels off land) | OpenStreetMap contributors | ODbL 1.0 |
| Basemap tiles | CARTO, OpenStreetMap | CARTO basemap terms, ODbL |
| Nautical marks | OpenSeaMap | ODbL |
| Live AIS traffic, Gulf of Finland (`AIS_SOURCE=digitraffic`) | Fintraffic / digitraffic.fi | CC BY 4.0 |
| AIS client (`AIS_SOURCE=aisstream`) | AISStream.io | service ends on 2026-12-31; only tested against a fake server |

The simulated traffic and the geography of the Port of Santos are approximate and **not for navigation**. This is a portfolio project, not a certified VTS system.

## License

[MIT](LICENSE) © 2026 Igor S. Cardoso.
