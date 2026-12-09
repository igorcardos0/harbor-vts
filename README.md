# Harbor VTS

Real-time maritime traffic monitoring, in the style of a VTS (Vessel Traffic Service) console.
Ingests AIS data, processes it through Kafka, stores it in PostgreSQL/PostGIS and shows vessels, alerts and playback on a web map.

> 🚧 Em construção. Veja o progresso em [`docs/ROADMAP.md`](docs/ROADMAP.md).

**Live demo:** https://harbor-vts.vercel.app (click **Continue as guest**, no account needed; read-only, two-hour session). Simulated traffic of the Port of Santos. The front end runs on Vercel; the API and the WebSocket run on a VPS behind Caddy (HTTPS).

![Harbor VTS: live map with collision alerts, vessel panel and playback](docs/img/harbor-vts-demo.gif)

Live map with the simulated traffic of the Port of Santos, a collision alert, the vessel panel and the playback of the last minutes.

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

Current state (milestone M6): AIS source → Kafka → processor → PostgreSQL/PostGIS → REST + WebSocket API → live map in the browser, plus the alert engine (collision risk by CPA/TCPA, restricted zones, speed limit, AIS lost), an alerts panel with toasts and CPA lines on the map, acknowledge for operators and zone drawing for admins. Playback (replay of the last 15 min to 2 h at 1x/10x/60x, with a draggable timeline) is at `/playback`.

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

## Technical decisions
See [`docs/adr`](docs/adr).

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

## Data and credits
The simulated routes follow the real estuary of the Port of Santos. Land and water outlines come from OpenStreetMap (© OpenStreetMap contributors, ODbL) and are used only in a test that checks that no simulated vessel sails over land. Basemap tiles: CARTO / OpenStreetMap. Nautical marks: OpenSeaMap.
