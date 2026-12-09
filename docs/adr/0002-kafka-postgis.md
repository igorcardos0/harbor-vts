# ADR 0002 — Kafka particionado por MMSI + PostgreSQL/PostGIS

- **Status:** aceito
- **Data:** 2026-12

## Contexto
O AIS chega em rajadas, duplicado (várias estações recebem o mesmo sinal) e às vezes fora de ordem. Precisamos: (1) não perder mensagem se um serviço cair, (2) processar em ordem por navio, (3) conseguir reprocessar, (4) fazer consultas espaciais rápidas.

## Decisão
- **Kafka** como barramento entre ingestão, processamento, alertas e API, com tópicos versionados (`*.v1`) e **chave = MMSI**, o que dá ordem por navio dentro da partição.
- Consumidores **at-least-once** (commit manual do offset depois de gravar) + **idempotência no banco** (`event_id` determinístico, PK `(mmsi, ts)`, upsert condicional).
- Retentativa com backoff para erros transitórios; **DLQ** para erros permanentes; script de reprocessamento.
- **PostgreSQL + PostGIS** com `positions` particionada por dia (retenção por `DROP PARTITION`) e índices GiST/BRIN.

## Consequências
- ✅ Serviços independentes; reiniciar qualquer um não perde nem duplica dados.
- ✅ Replay por offset e DLQ reprocessável.
- ✅ Consultas de área, distância e ponto-em-polígono no banco, com índice.
- ❌ Kafka pesa (~1 GB de RAM) para uma VPS pequena. Mitigação: Redpanda em produção (compatível com a API do Kafka), com novo ADR se adotado.
- ❌ Exactly-once nativo do Kafka (transações) não é usado: a idempotência no destino é mais simples e suficiente aqui.

## Alternativas consideradas
- **RabbitMQ:** ótimo para filas de tarefas, mas sem replay por offset nem log retido para reprocessar.
- **Redis Streams:** mais leve, mas com replay e particionamento mais limitados que os do Kafka.
- **TimescaleDB:** excelente para séries temporais; fica como evolução possível. O particionamento nativo foi escolhido para mostrar o mecanismo.
