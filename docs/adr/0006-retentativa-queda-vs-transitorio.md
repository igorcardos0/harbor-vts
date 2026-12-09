# ADR 0006 — Queda de dependência não vai para a DLQ

- Status: aceito (2026-12-09)

## Contexto
`docs/EVENTOS.md` mandava: erro transitório → até 5 tentativas (0,5 s → 8 s) → DLQ. Aplicado literalmente, uma queda do PostgreSQL ou do Kafka maior que ~15 s (soma dos esperas) mandaria **todo o fluxo** para a DLQ. Nada estaria errado com as mensagens, e o operador teria de reprocessar milhares delas depois.

## Decisão
Três classes de erro, em `services/processor/src/harbor_processor/errors.py`:

| Classe | Exemplos | Comportamento |
|---|---|---|
| **queda** | conexão recusada ou resetada, `PostgresConnectionError`, banco subindo (`57P03`), timeout de comando, `KafkaError` | espera com backoff limitado (teto de 8 s) e tenta **sem limite**, sem avançar o offset |
| **transitória** | deadlock (`40P01`), falha de serialização (`40001`), recursos esgotados (classe `53`) | 5 tentativas; se esgotar, DLQ, para não travar a partição |
| **permanente** | JSON inválido, violação de contrato, dado rejeitado pelo banco (ex.: sem partição para a data) | DLQ direto, sem retentativa |

Uma exceção que não cai em nenhuma classe (um bug nosso) **não** vai para a DLQ: ela derruba o processo. Mandar tudo para a DLQ esconderia o bug e a mensagem não estaria errada.

Desligar o serviço durante uma queda interrompe a espera e **não confirma** o lote, então o Kafka o reentrega no próximo início.

## Consequências
- Uma queda do banco pausa o consumo e o retoma sozinho, sem perda e sem DLQ. Há teste de ponta a ponta com o banco realmente fora do ar (proxy TCP desligado).
- O lag do consumidor cresce durante a queda; é o sinal certo para um alerta de monitoramento.
- Um erro **permanente** dentro de um lote não bloqueia as outras 499 mensagens: o lote é regravado mensagem a mensagem e só as ruins vão para a DLQ.
- Um erro transitório persistente que na verdade é uma queda não reconhecida pela classificação (código SQLSTATE que não previmos) acabaria na DLQ após 5 tentativas. É reprocessável (`make reprocess-dlq`), e a lista de códigos fica em um só lugar.
