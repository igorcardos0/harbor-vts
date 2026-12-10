# Tecnologias usadas — Harbor VTS

Cada item com a versão, para que serve e por que foi escolhido. As faixas de versão vêm de `pyproject.toml`, `apps/web/package.json` e dos arquivos do `infra/`. Trocar algo da stack exige um ADR.

## Back end (Python 3.12, `uv`)

| Tecnologia | Versão | Para que serve | Por que esta |
|---|---|---|---|
| uv | workspace | dependências e ambiente de todos os pacotes Python | rápido e com lockfile único para o monorepo |
| FastAPI + Uvicorn | ≥ 0.115 / ≥ 0.32 | API REST, WebSocket, OpenAPI | tipagem Pydantic e documentação gerada do código |
| asyncio | — | concorrência de I/O em todos os serviços | muitas conexões e mensagens sem uma thread cada |
| aiokafka | ≥ 0.12 | produtor e consumidor Kafka | cliente assíncrono, casa com o resto |
| SQLAlchemy 2 (async) + asyncpg | ≥ 2.0 / ≥ 0.30 | acesso ao banco | driver rápido; consultas espaciais em SQL explícito |
| Alembic | ≥ 1.14 | migrações versionadas | nada de alterar schema à mão |
| Pydantic v2 + pydantic-settings | ≥ 2.9 / ≥ 2.6 | validação e configuração por ambiente | contratos e `.env` tipados |
| jsonschema | ≥ 4.23 | valida cada evento contra `packages/contracts` | o contrato JSON é a fonte da verdade |
| PyJWT | ≥ 2.9 | tokens de acesso | autenticação sem estado (ADR 0007) |
| argon2-cffi | ≥ 23.1 | hash de senhas | algoritmo recomendado pela OWASP |
| Shapely | ≥ 2.0 | zonas e geometria no alert engine | predicados geométricos prontos |
| tenacity | ≥ 9.0 | retentativas com backoff | política clara (ADR 0006) |
| structlog | ≥ 24.4 | logs JSON estruturados | fácil de buscar e correlacionar |
| prometheus-client | ≥ 0.21 | métricas `/metrics` | padrão de mercado |
| aiomqtt, websockets | ≥ 2.3 / ≥ 13 | fontes AIS Digitraffic (MQTT) e AISStream (WebSocket) | uma fonte real e uma opcional |

## Dados e mensageria

| Tecnologia | Versão | Para que serve |
|---|---|---|
| Apache Kafka (KRaft) | 3.9.0 | fila de eventos (`ais.raw.v1`, `vessel.position.v1`, `alert.v1`, DLQ), sem ZooKeeper |
| PostgreSQL + PostGIS | 16 / 3.4 | posições (particionadas, índice BRIN), última posição (GiST), zonas e alertas |
| Kafka UI | 0.7.2 | inspeção de tópicos no desenvolvimento |
| Prometheus | 3.1.0 | coleta de métricas (opcional, `make obs`) |

## Front end (TypeScript estrito, `pnpm`)

| Tecnologia | Versão | Para que serve |
|---|---|---|
| React + React DOM | 19 | interface |
| Vite | 8 | build e servidor de desenvolvimento |
| MapLibre GL | 5 | mapa vetorial |
| deck.gl | 9 | camadas WebGL dos navios e linhas de CPA |
| terra-draw | 1 | desenho de zonas no mapa |
| TanStack Query | 5 | estado do servidor (REST) |
| Jotai | 3 | estado local pequeno, sem re-renderizar a árvore a cada mensagem |
| React Router | 7 | rotas (`/`, `/playback`, `/login`) |
| Tailwind CSS | 4 | estilos |
| Storybook | 9 | catálogo dos componentes, com teste de acessibilidade |
| openapi-typescript | 7 | tipos do front gerados do OpenAPI da API |

## Qualidade

| Ferramenta | Uso |
|---|---|
| pytest, pytest-asyncio, testcontainers | testes Python com PostGIS e Kafka reais em contêiner |
| Vitest, Testing Library | testes de unidade e de componente |
| Playwright | E2E no navegador contra a stack real com o simulador |
| k6 | carga: 500 clientes WebSocket simultâneos |
| ruff, mypy | lint, formatação e tipos do Python |
| ESLint, Prettier, tsc | lint, formatação e tipos do front |

## Infra e entrega

| Tecnologia | Uso |
|---|---|
| Docker + Compose | stack local e de produção; imagens multi-stage, usuário não-root |
| Caddy 2 | proxy reverso, HTTPS automático, compressão |
| GitHub Actions | CI: lint, testes, build do Storybook e E2E |
| Vercel | hospedagem do front end |
| Hetzner (VPS) | hospedagem do back end |
| sslip.io | nome DNS para o HTTPS sem domínio próprio |

## Dados e licenças de terceiros

| Dado | Fonte | Licença |
|---|---|---|
| Contornos de terra e água (teste do simulador) | OpenStreetMap | ODbL 1.0 |
| Tiles do mapa-base | CARTO / OpenStreetMap | termos do CARTO, ODbL |
| Marcas náuticas | OpenSeaMap | ODbL |
| Tráfego AIS real (Golfo da Finlândia) | Fintraffic / digitraffic.fi | CC BY 4.0 |
| AISStream | AISStream.io | serviço encerrado em 31/12/2026 |

O código do projeto é MIT (ver `LICENSE`). As dependências mantêm as próprias licenças, todas permissivas ou de uso livre para este fim.
