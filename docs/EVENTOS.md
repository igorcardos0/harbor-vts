# Eventos e mensageria — Harbor VTS

## Tópicos
| Tópico | Chave | Partições | Retenção | Produtor | Consumidores (group) |
|---|---|---|---|---|---|
| `ais.raw.v1` | mmsi | 6 | 24 h | ingestor | `processor` |
| `ais.raw.v1.dlq` | mmsi | 1 | 7 d | processor | script de reprocessamento |
| `vessel.position.v1` | mmsi | 6 | 24 h | processor | `alert-engine`, `api-<instance_id>` |
| `vessel.static.v1` | mmsi | 6 | compactado (`cleanup.policy=compact`) | processor | `api-<instance_id>` |
| `alert.v1` | dedup_key | 3 | 7 d | alert-engine | `api-<instance_id>` |

**Por que a chave é o MMSI:** o Kafka garante ordem **dentro de uma partição**. Com a mesma chave, todas as mensagens de um navio caem na mesma partição e são processadas em ordem, por um único consumidor do grupo de cada vez.

**Por que 6 partições:** permite até 6 instâncias do processor em paralelo. Para o volume do projeto, 1 já basta; o número existe para mostrar como o sistema escala.

## Envelope padrão (todos os eventos)
```json
{
  "event_id": "b3f1c2...",          
  "event_type": "ais.raw",
  "schema_version": 1,
  "source": "aisstream",            
  "occurred_at": "2026-12-09T11:32:10.123Z",
  "ingested_at": "2026-12-09T11:32:10.450Z",
  "mmsi": 710000123,
  "payload": { }
}
```
- `source`: `aisstream` | `digitraffic` | `simulator` (o campo já prevê `radar` no futuro). Valores novos são aditivos dentro do `v1` (ver ADR 0005).
- `event_id` = `sha256(source|mmsi|occurred_at|lat|lon|msg_type)`. **Determinístico**: a mesma mensagem recebida duas vezes gera o mesmo id. Essa é a base da idempotência.

## Contratos (JSON Schema em `packages/contracts/events/`)
### `ais.raw.v1` → payload
```json
{ "msg_type": "PositionReport", "raw": { } }
```
`raw` é a mensagem no formato da AISStream (`MessageType`, `MetaData`, `Message.<tipo>`), seja ela real ou do simulador. `msg_type` aceita `PositionReport` e `ShipStaticData`.

**Atenção ao ler `raw`:** só os campos de `Message.<tipo>` são documentados pela AISStream (`Latitude`, `Longitude`, `Sog`, `Cog`, `TrueHeading`, `NavigationalStatus`, `UserID`...). O bloco `MetaData` não tem formato documentado (a capitalização de `latitude`/`longitude` e o formato de `time_utc` vêm da observação do feed). O `processor` deve ler a posição de `Message.PositionReport` e tratar `MetaData` como opcional. Os valores "indisponível" também não são documentados pela AISStream; usar os do padrão ITU-R M.1371 (lat 91, lon 181, SOG 102,3, COG 360, heading 511) e confirmar com dados reais.
### `vessel.position.v1` → payload
```json
{
  "lat": -23.98123, "lon": -46.30012,
  "sog_kn": 11.2, "cog_deg": 312.5, "heading_deg": 310,
  "nav_status": 0, "ship_class": "A"
}
```
Campos indisponíveis vêm como `null` (nunca 511, 102.3 ou 360).
### `vessel.static.v1` → payload
```json
{
  "imo": 9321483, "name": "MSC EXAMPLE", "callsign": "ABCD1",
  "ship_type": 70, "ship_type_group": "cargo",
  "length_m": 300, "beam_m": 48, "draught_m": 13.5,
  "destination": "BRSSZ", "eta": "2026-12-10T06:00:00Z"
}
```
### `alert.v1` → payload
```json
{
  "alert_id": "uuid", "dedup_key": "cpa:710000123:710000456",
  "type": "collision_risk",
  "severity": "high",
  "state": "open", "change": "opened",
  "mmsi": 710000123, "other_mmsi": 710000456, "zone_id": null,
  "data": { "cpa_nm": 0.18, "tcpa_min": 4.2 },
  "opened_at": "...", "updated_at": "..."
}
```
`type`: `zone_entry` | `zone_exit` | `speed_limit` | `collision_risk` | `ais_lost`

`state`: `open` | `closed`. `change`: `opened` | `updated` | `closed` (o que aconteceu neste evento). A chave Kafka é a `dedup_key`, então todas as mudanças de um alerta ficam na mesma partição, em ordem. O `acknowledged` não vai no evento: é estado do operador, só existe no banco.
`state`: `open` | `acknowledged` | `closed`

## Idempotência
1. **Positions**: `INSERT ... ON CONFLICT (mmsi, ts) DO NOTHING`. A mesma posição nunca entra duas vezes.
2. **Última posição**: upsert condicional, que só sobrescreve se a mensagem for mais nova (protege contra mensagem fora de ordem):
   ```sql
   INSERT INTO vessel_last_position (...) VALUES (...)
   ON CONFLICT (mmsi) DO UPDATE SET ...
   WHERE vessel_last_position.ts < EXCLUDED.ts;
   ```
3. **Alertas**: índice único parcial em `dedup_key WHERE state <> 'closed'`. A mesma detecção vira update, não um alerta novo.
4. **Commit de offset manual**: `enable_auto_commit=False`. O offset só é confirmado **depois** de gravar no banco. Se o serviço cair no meio, a mensagem é reprocessada, e a idempotência garante que nada duplica (semântica *at-least-once + idempotência ≈ exactly-once efetivo*).

## Retentativas e DLQ
Três classes de erro (decisão e motivo em [ADR 0006](adr/0006-retentativa-queda-vs-transitorio.md)):
- **Queda** (banco ou Kafka inacessível): backoff exponencial 0,5 s → 8 s com jitter, **sem limite de tentativas** e sem avançar o offset. Quando a dependência volta, o consumo segue. Não vai para a DLQ.
- **Erro transitório** (deadlock, falha de serialização): até 5 tentativas com o mesmo backoff (`tenacity`). Se esgotar, a mensagem vai para a DLQ e o consumo continua.
- **Erro permanente** (payload inválido, falha de schema, dado rejeitado pelo banco): sem retentativa, vai direto para `ais.raw.v1.dlq`, com headers `error_type`, `error_message`, `failed_at`, `original_topic`, `original_partition` e `original_offset`.
- Um erro permanente do banco dentro de um lote não bloqueia o resto: o lote é regravado mensagem a mensagem e só as rejeitadas vão para a DLQ.

## Reprocessamento
- **DLQ → tópico original**: `make reprocess-dlq` roda `services/processor/scripts/reprocess_dlq.py`, que lê a DLQ, opcionalmente filtra por `error_type` e republica em `ais.raw.v1`. Como tudo é idempotente, é seguro rodar mais de uma vez.
- **Replay completo**: resetar o offset do grupo `processor` para um horário (`kafka-consumer-groups --reset-offsets --to-datetime`). Documentar o passo a passo no README.

## Criação dos tópicos
Container `kafka-init` no compose roda `kafka-topics.sh --create --if-not-exists` com as configurações da tabela acima.
