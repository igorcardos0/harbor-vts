# Estratégia de testes — Harbor VTS

## Pirâmide
| Nível | Ferramenta | O que cobre | Onde roda |
|---|---|---|---|
| Unidade (Python) | pytest | parser AIS, normalização, cálculo de CPA/TCPA, regras de alerta, event_id | CI, sempre |
| Unidade (front) | Vitest + Testing Library | formatadores, dead reckoning, store, componentes | CI, sempre |
| Integração | pytest + testcontainers (Postgres/PostGIS + Kafka) | idempotência no banco, upsert fora de ordem, DLQ, consultas espaciais, rotas da API | CI, sempre |
| Contrato | jsonschema / Pydantic | todo evento produzido valida contra `packages/contracts` | CI, sempre |
| E2E | Playwright | fluxos do operador com o simulador de seed fixa | CI, em PR e na main |
| Carga | k6 | 500 clientes WebSocket simultâneos; ingestão de 5.000 msgs/s | manual / marco M7 |

## Casos obrigatórios
### Processor
- [x] Mesma mensagem 2× → 1 linha em `positions`.
- [x] Mensagem antiga depois de uma nova → `vessel_last_position` não regride.
- [x] Lat 91 / heading 511 / SOG 102.3 → descartados ou convertidos em `null` corretamente.
- [x] Payload inválido → vai para a DLQ com os headers certos e o consumo continua.
- [x] Banco fora do ar → retenta, não avança o offset e processa quando o banco volta.
- [x] Reiniciar o processor no meio do lote → nenhum dado perdido ou duplicado.

### Alert engine
- [x] Dois navios em rumo de colisão (cenário fixo) → alerta `collision_risk` com o CPA/TCPA esperado (tolerância de ±2%).
- [x] Navios paralelos (`|dv| ≈ 0`) → sem alerta.
- [x] Navios se afastando (TCPA < 0) → sem alerta.
- [x] Mesmo par detectado 10× → 1 alerta aberto, atualizado.
- [x] Condição some por 2 min → alerta fecha.
- [x] Velocidade acima do limite só em 1 leitura → sem alerta; em 2 seguidas → alerta.

### API
- [x] Toda rota sem token → 401; com perfil abaixo do exigido → 403.
- [x] bbox inválida ou intervalo maior que o permitido → 422 no formato problem+json.
- [x] WS: `subscribe` recebe só navios dentro da bbox; um cliente lento não atrasa os outros.

### E2E (Playwright)
- [x] Login com operator → o mapa carrega e mostra > 0 navios em até 5 s.
- [x] Busca "SIM-COLLISION-A" → o painel abre com os dados.
- [x] Alerta de colisão aparece na lista → operator clica em "Reconhecer" → estado muda.
- [x] Login com viewer → o botão "Reconhecer" não existe.
- [x] Playback: escolher os últimos 10 min, dar play em 10x → a posição do navio muda.
- [x] Admin desenha uma zona no mapa, salva e apaga.
- [x] Zona criada sobre a rota de um navio simulado → aparece um alerta `zone_entry` (`zone-entry.spec.ts`, leva ~4 min por causa do recarregamento de zonas a cada 30 s e do tempo de o navio chegar).

## Metas
- Cobertura ≥ 80% nas pastas de domínio (`alerts/`, `normalize/`, `geo/`). Não perseguir 100% em código de cola.
- CI completo (lint + unit + integração + E2E) em **< 10 min**.

## CI (GitHub Actions — `.github/workflows/ci.yml`)
Jobs em paralelo:
1. `python-lint-test`: `uv sync` → `ruff` → `mypy` → `pytest` (integração com testcontainers, que roda no runner do GitHub).
2. `web-lint-test`: `pnpm i` → `eslint` → `tsc --noEmit` → `vitest run`.
3. `contracts`: regenera o OpenAPI e os tipos e falha se houver diff não commitado.
4. `e2e` (depende dos dois primeiros): `docker compose -f infra/docker-compose.yml -f infra/docker-compose.test.yml up -d` → `pnpm playwright test` → sobe o relatório como artefato.
