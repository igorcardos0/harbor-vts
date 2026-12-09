# Banco de dados — Harbor VTS

PostgreSQL 16 + PostGIS. Migrações com **Alembic** (em `apps/api/migrations`). Coordenadas em `geography(Point, 4326)` para distâncias em metros sem projetar; polígonos de zona em `geometry(Polygon, 4326)` com índice GiST.

## Modelo
```mermaid
erDiagram
  vessels ||--o| vessel_last_position : has
  vessels ||--o{ positions : has
  zones ||--o{ alerts : triggers
  vessels ||--o{ alerts : involved
  users ||--o{ alerts : acknowledges
```

### `vessels`
| coluna | tipo | obs |
|---|---|---|
| mmsi | bigint PK | |
| imo | int null | |
| name | text null | |
| callsign | text null | |
| ship_type | smallint null | código AIS |
| ship_type_group | text null | cargo, tanker, passenger, tug, fishing, pleasure, other |
| length_m, beam_m, draught_m | real null | |
| destination | text null | |
| eta | timestamptz null | |
| updated_at | timestamptz | |

### `vessel_last_position` (consultada a todo momento → tabela pequena e quente)
| coluna | tipo |
|---|---|
| mmsi | bigint PK → vessels |
| ts | timestamptz |
| geom | geography(Point,4326) |
| sog_kn, cog_deg | real null |
| heading_deg | smallint null |
| nav_status | smallint null |
| source | text |

Índices: `GIST(geom)`, `(ts)`.

### `positions` (histórico, a tabela grande)
| coluna | tipo |
|---|---|
| mmsi | bigint |
| ts | timestamptz |
| geom | geography(Point,4326) |
| sog_kn, cog_deg, heading_deg, nav_status | |
| source | text |
| event_id | text |

- **Particionada por intervalo de `ts`, uma partição por dia** (`PARTITION BY RANGE (ts)`).
- PK `(mmsi, ts)`. A chave de partição precisa estar na PK, e é ela que garante a idempotência.
- Índices: a própria PK `(mmsi, ts)` atende o rastro de um navio (um B-tree também é lido de trás para frente; um índice extra `(mmsi, ts DESC)` foi medido e removido por ser redundante) e `BRIN(ts) WITH (autosummarize = on)` atende as varreduras de playback. Medições em [`docs/perf/consultas.md`](perf/consultas.md).
- **Retenção**: um job diário cria as partições dos próximos 3 dias e faz `DROP` das partições com mais de 7 dias. Apagar uma partição inteira é instantâneo; um `DELETE` em massa não seria. A extensão `pg_partman` pode fazer isso, mas fazer na mão primeiro ajuda a explicar o mecanismo na entrevista.

### `zones`
| coluna | tipo |
|---|---|
| id | uuid PK |
| name | text |
| kind | text — channel, anchorage, restricted, port_limits, berth |
| geom | geometry(Polygon,4326) — GIST |
| speed_limit_kn | real null |
| active | bool |
| created_by, created_at, updated_at | |

### `alerts`
| coluna | tipo |
|---|---|
| id | uuid PK |
| dedup_key | text |
| type, severity, state | text |
| mmsi, other_mmsi | bigint null |
| zone_id | uuid null |
| data | jsonb |
| opened_at, updated_at, closed_at | timestamptz |
| acknowledged_by | uuid null → users |
| acknowledged_at | timestamptz null |

Índices: `UNIQUE (dedup_key) WHERE state <> 'closed'`, `(state, opened_at DESC)`.

### `users`
`id uuid`, `email unique`, `password_hash` (argon2), `role` (viewer|operator|admin), `created_at`.

## Consultas principais (e como provar que estão rápidas)
1. **Navios na área visível**:
   `SELECT ... FROM vessel_last_position WHERE geom && ST_MakeEnvelope(:w,:s,:e,:n,4326)::geography AND ts > now() - interval '30 min'`
2. **Rastro de um navio**: `WHERE mmsi = :m AND ts BETWEEN :a AND :b ORDER BY ts`. Deve aparecer *partition pruning* + index scan.
3. **Playback**: posições de todos os navios na bbox num intervalo, reamostradas por `date_bin('10 seconds', ts, ...)`, pegando a última de cada balde com `DISTINCT ON`.
4. **Ponto dentro de zona**: `ST_Contains(z.geom, p.geom::geometry)` com o GIST de `zones`.

Os planos de execução (`EXPLAIN (ANALYZE, BUFFERS)`) de cada uma, antes e depois dos índices, estão em `docs/perf/consultas.md`.

## Seeds
`make seed` cria: os usuários `admin@`, `operator@` e `viewer@` (senha de dev) e as zonas de Santos (canal de acesso com limite de 10 nós, fundeadouro, área restrita de exemplo e limite do porto) a partir de `infra/seeds/zones-santos.geojson`.

## Evolução possível: Citus
Para escalar na horizontal: Citus no compose (coordenador + 2 workers), `positions` distribuída por `mmsi` (`create_distributed_table('positions','mmsi')`) e `vessels` como *reference table*. A decisão e os trade-offs entrariam num ADR.
