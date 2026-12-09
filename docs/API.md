# API — Harbor VTS

FastAPI em `apps/api`. Documentação automática em `/docs`. O OpenAPI é exportado para `packages/contracts/openapi.json` no CI e gera os tipos do front (`openapi-typescript`).

## Autenticação e perfis
- `POST /auth/login` → `{ access_token, token_type, expires_in, user: {id, email, role} }` (JWT HS256, 8 h, o tamanho de um turno).
- O token vai no header `Authorization: Bearer ...`. No WebSocket, vai como query `?token=` (navegadores não enviam header no WS).
- Perfis: `viewer` < `operator` < `admin`. Implementado com a dependency `require_role("operator")`.
- O front esconde botões conforme o perfil, mas **quem garante é a API**: o 403 vem do back.

## REST
| Método | Rota | Perfil | Descrição |
|---|---|---|---|
| GET | `/health` · `/ready` | público | liveness / readiness |
| POST | `/auth/login` | público | login |
| GET | `/me` | viewer | usuário atual |
| GET | `/vessels?bbox=w,s,e,n&since_min=30` | viewer | últimas posições na área (snapshot inicial do mapa) |
| GET | `/vessels/search?q=` | viewer | busca por nome, MMSI ou IMO |
| GET | `/vessels/{mmsi}` | viewer | dados estáticos + última posição |
| GET | `/vessels/{mmsi}/track?from=&to=` | viewer | rastro (máx. 24 h) |
| GET | `/playback?bbox=&from=&to=&step_s=10` | viewer | quadros para o playback (máx. 2 h por requisição) |
| GET | `/zones` | viewer | zonas ativas (GeoJSON FeatureCollection) |
| POST/PUT/DELETE | `/zones[/{id}]` | admin | CRUD de zonas (GeoJSON) |
| GET | `/alerts?state=open&type=&limit=` | viewer | lista de alertas |
| POST | `/alerts/{id}/ack` | operator | reconhecer alerta |
| GET | `/stats` | viewer | navios ativos, msgs/s, alertas abertos (para o cabeçalho) |

Padrões:
- Erros no formato RFC 9457 (`application/problem+json`).
- Paginação por cursor nas listas (`?cursor=`).
- Validação de bbox e intervalo (máximos acima) para nenhuma requisição derrubar o banco.
- Rate limit simples por IP no login.

## WebSocket `/ws/live?token=...`
### Cliente → servidor
```json
{ "type": "subscribe", "bbox": [-46.45, -24.10, -46.20, -23.85] }
{ "type": "ping" }
```
O cliente reenvia `subscribe` sempre que o mapa move (com debounce de 300 ms no front).

### Servidor → cliente
```json
{ "type": "positions", "ts": "2026-12-09T11:32:11Z",
  "items": [ { "mmsi": 710000123, "lat": -23.98, "lon": -46.30, "sog": 11.2, "cog": 312.5, "hdg": 310, "st": 0, "t": 1765279930 } ] }

{ "type": "static", "items": [ { "mmsi": 710000123, "name": "MSC EXAMPLE", "grp": "cargo", "len": 300 } ] }

{ "type": "alert", "alert": { ...payload de alert.v1... } }   // só change = opened | closed

{ "type": "pong" }
```

### Como o servidor envia (o ponto-chave de desempenho)
1. O `kafka_consumer` da API (grupo `api-<instance_id>`) recebe `vessel.position.v1` e guarda **só a última posição de cada MMSI** num dicionário em memória (`pending[mmsi] = pos`).
2. A cada `WS_FLUSH_MS` (1000 ms), o `broadcaster` copia e zera `pending` e, para cada cliente, envia **um único frame** com os itens dentro da bbox dele.
3. Alertas são enviados na hora, sem lote.
4. Cliente lento (fila de envio > N frames) recebe só o frame mais recente; os antigos são descartados. Um cliente lento não pode travar os outros.

Resultado: o front recebe no máximo 1 frame por segundo, com no máximo 1 item por navio, por mais que o AIS mande 10 mensagens por segundo de cada navio.

## Testes da API
- `httpx.AsyncClient` + `pytest-asyncio` em todas as rotas (incluindo 401 e 403 por perfil).
- WebSocket testado com o `TestClient` do Starlette.
- Integração com Postgres e Kafka reais via `testcontainers`.
