# Arquitetura — Harbor VTS

## Visão geral
```mermaid
flowchart LR
  subgraph Fontes
    A[AISStream WebSocket]
    S[Simulador]
  end
  A --> I[ingestor<br/>Python asyncio]
  S --> I
  I -->|ais.raw.v1<br/>key=mmsi| K[(Kafka)]
  K -->|grupo: processor| P[processor<br/>normaliza + persiste]
  P -->|vessel.position.v1<br/>vessel.static.v1| K
  P --> DB[(PostgreSQL 16<br/>+ PostGIS)]
  K -->|grupo: alert-engine| AE[alert-engine<br/>zonas, velocidade, CPA]
  AE -->|alert.v1| K
  AE --> DB
  K -->|grupo por instância<br/>broadcast| API[api<br/>FastAPI REST + WS]
  DB --> API
  API <-->|REST + WebSocket| WEB[web<br/>React + MapLibre + deck.gl]
  P -. falha após retentativas .-> DLQ[(ais.raw.v1.dlq)]
```

## Componentes
| Componente | Pasta | Responsabilidade |
|---|---|---|
| **ingestor** | `services/ingestor` | Conecta na AISStream ou roda o simulador, valida o mínimo, embrulha no envelope padrão e publica em `ais.raw.v1` com chave = MMSI. Reconexão com backoff exponencial. |
| **processor** | `services/processor` | Consome `ais.raw.v1`, descarta valores inválidos, normaliza unidades, grava posição (idempotente), atualiza a última posição só se for mais nova, e publica `vessel.position.v1` / `vessel.static.v1`. Falha → retentativa → DLQ. |
| **alert-engine** | `services/alert-engine` | Consome `vessel.position.v1`, mantém em memória o estado recente por navio, avalia zona, velocidade, CPA/TCPA e perda de sinal, deduplica e grava/publica `alert.v1`. |
| **api** | `apps/api` | REST (navios, rastro, playback, zonas, alertas, auth) e WebSocket `/ws/live`. Consome `vessel.position.v1` e `alert.v1` e faz fan-out para os clientes conectados, filtrando pela área visível de cada um. |
| **web** | `apps/web` | Console do operador: mapa, painel do navio, alertas, playback, zonas. |
| **contracts** | `packages/contracts` | JSON Schema dos eventos e o OpenAPI gerado. Os tipos TypeScript do front são gerados daqui. |

Código Python compartilhado (envelope, settings, logging, conexão com Kafka/DB) fica em `packages/py-common`, como workspace do `uv`.

## Por que assim (resumo dos ADRs)
- **Kafka entre os serviços**: desacopla ingestão de processamento, permite reprocessar (rebobinar o offset) e escala por partição. Particionar por MMSI garante a **ordem por navio**. Ver ADR 0002.
- **PostGIS**: consultas espaciais (navios na área, ponto em polígono, distância) dentro do banco, com índice GiST.
- **Fan-out na própria API**: cada instância da API consome os tópicos com um *consumer group* próprio (recebe tudo) e envia para os seus clientes WebSocket. Dispensa Redis no MVP. Com várias instâncias, cada uma recebe o stream completo, o que é aceitável aqui.
- **deck.gl sobre MapLibre**: WebGL para milhares de pontos. Marcadores DOM travam a partir de algumas centenas. Ver ADR 0003.

## Estrutura de pastas
```
harbor-vts/
├── apps/
│   ├── api/
│   │   ├── src/harbor_api/
│   │   │   ├── main.py
│   │   │   ├── routes/ (vessels.py, alerts.py, zones.py, playback.py, auth.py, ws.py)
│   │   │   ├── live/ (broadcaster.py, kafka_consumer.py)
│   │   │   ├── db/ (models.py, session.py, repositories/)
│   │   │   └── security.py
│   │   ├── migrations/            # Alembic
│   │   ├── tests/
│   │   ├── pyproject.toml
│   │   └── Dockerfile
│   └── web/
│       ├── src/
│       │   ├── app/               # rotas, providers
│       │   ├── features/          # live-map, vessel-panel, alerts, playback, zones, auth
│       │   ├── shared/ui/         # átomos e moléculas (componentes próprios + Tailwind)
│       │   ├── shared/lib/        # ws client, api client, geo utils
│       │   └── shared/types/      # gerados de packages/contracts
│       ├── e2e/                   # Playwright
│       ├── .storybook/
│       └── package.json
├── services/
│   ├── ingestor/  (src/, tests/, pyproject.toml, Dockerfile)
│   ├── processor/
│   └── alert-engine/
├── packages/
│   ├── contracts/ (events/*.schema.json, openapi.json)
│   └── py-common/
├── infra/
│   ├── docker-compose.yml
│   ├── docker-compose.test.yml
│   └── k6/
├── docs/
├── .github/workflows/ci.yml
├── pyproject.toml                 # workspace uv
├── Makefile
├── .env.example
└── README.md
```

## Docker Compose (serviços)
| Serviço | Imagem | Porta |
|---|---|---|
| kafka | `apache/kafka` (KRaft, 1 broker) | 9092 |
| kafka-ui (opcional) | `provectuslabs/kafka-ui` | 8080 |
| postgres | `postgis/postgis:16-3.4` | 5432 |
| ingestor | build | — |
| processor | build | — |
| alert-engine | build | — |
| api | build | 8000 |
| web | build (dev: `pnpm dev`) | 5173 |

Tópicos criados por um container *init* na subida (ver `docs/EVENTOS.md`).

## Configuração (.env.example)
```
DATABASE_URL=postgresql+asyncpg://harbor:harbor@postgres:5432/harbor
KAFKA_BOOTSTRAP=kafka:9092
AIS_SOURCE=simulator            # simulator | aisstream
AISSTREAM_API_KEY=
AIS_BBOX=-24.10,-46.45,-23.85,-46.20
SIM_VESSELS=40
SIM_SEED=42
JWT_SECRET=change-me
WS_FLUSH_MS=1000
```

## Observabilidade
- Logs JSON (`structlog`) com `event_id`, `mmsi` e `trace_id`.
- `/health` (vivo) e `/ready` (DB e Kafka ok) em cada serviço.
- Métricas Prometheus (`prometheus-client`): mensagens/s, lag do consumer, erros, DLQ, clientes WS. Grafana é opcional no marco M7.

## Deploy (marco M8)
- **web**: Vercel (build estático do Vite).
- **back**: uma VPS pequena (2 vCPU / 4 GB) com Docker Compose e Caddy (HTTPS). Para economizar, a demo pública roda com o **simulador**.
- Alternativa mais leve para produção: Redpanda no lugar do Kafka (compatível com a API do Kafka, usa menos memória). Se trocar, registre um ADR.
