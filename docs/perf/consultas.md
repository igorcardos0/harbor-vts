# Análise de planos de execução — consultas principais

Resultado de `make perf` (script em [`infra/perf`](../../infra/perf)). Reproduzível: o comando cria um banco descartável `harbor_perf`, aplica as migrações, gera os dados e roda `EXPLAIN (ANALYZE, BUFFERS)`.

## Condições (leia antes de comparar números)

- **Dados sintéticos**, em ordem de tempo como um feed real: `positions` com 2.592.000 linhas (300 navios × 3 dias × 1 posição a cada 30 s, 3 partições); `vessel_last_position` com 200.300 linhas (o simulador tem 300; 200 mil é o pior caso para o mapa); `zones` com 2.000 polígonos.
- PostgreSQL 16 + PostGIS 3.4 em Docker, WSL2, uma máquina de desenvolvimento, **cache aquecido**. Cada número vem de **uma** execução: serve para comparar planos e ordens de grandeza, não como benchmark.
- "Antes" = o mesmo comando com o índice removido dentro de uma transação que sofre `ROLLBACK`.

## Resultado

| # | Consulta | Antes | Depois | O que mudou no plano |
|---|---|---|---|---|
| Q1 | Navios na área visível (`vessel_last_position`, bbox + últimos 30 min) | 23,1 ms (lê 2.277 blocos) | **0,41 ms** (65 blocos) | índice GiST em `geom` no lugar de varrer o índice de `ts` e filtrar 50 mil linhas |
| Q2 | Rastro de um navio, 1 hora | 85,2 ms (sem índice por `mmsi`) | **0,69 ms** (121 blocos) | poda de partições (2 das 3 descartadas) + índice da chave primária `(mmsi, ts)` |
| Q3 | Playback: todos os navios da área, 10 min, 1 amostra por navio a cada 10 s | 150 ms (13.140 blocos) | **18 ms** (212 blocos) | BRIN em `ts` com os intervalos já resumidos (veja achado 2) |
| Q4 | Em quais zonas está um ponto | 0,50 ms (varredura sequencial) | **0,17 ms** | índice GiST em `zones.geom` |

Q4 tem só 2.000 polígonos, então a diferença absoluta é pequena. Ela cresce com o número de zonas, mas não medi isso aqui.

Sobre Q2: a poda de partições (`Subplans Removed: 2`) é o que impede a consulta de tocar nos outros dias. Foi também a primeira versão do teste de integração (`test_a_track_query_scans_one_partition`) que garante isso no CI.

## Achados que viraram mudança (migração `0002`)

**1. O índice `(mmsi, ts DESC)` da especificação era redundante.** A chave primária `(mmsi, ts)` atende `WHERE mmsi = ? AND ts BETWEEN ...` nos dois sentidos, porque um B-tree pode ser lido de trás para frente. Com os dois índices o planejador escolhia o extra; só com a PK, o plano e o tempo foram equivalentes. O extra ocupava **45 MB por dia** de dados (a PK, 34 MB) e custava uma segunda escrita em cada inserção. Foi removido. *Não medi o ganho de escrita*, só o espaço.

**2. O BRIN só ajuda depois de "resumido".** Um intervalo BRIN ainda não resumido conta como "pode conter" e é sempre lido. Logo após a carga, a consulta de playback leu a partição inteira (150 ms, 13.140 blocos); depois de um `VACUUM`, 212 blocos. Como a partição do dia corrente é justamente a que está sendo preenchida, o índice agora é criado com `autosummarize = on` (propaga para todas as partições). Teste feito: numa partição nova, o plano passou de varredura sequencial (44,5 ms) para BRIN (3,1 ms, 365 blocos) cerca de 100 s depois, **sem `VACUUM` manual**. Ressalva: nesse intervalo o autovacuum também recalculou estatísticas, então nem toda a mudança de plano é do BRIN.

**3. O BRIN depende da ordem física.** Na primeira versão do seed gravei os dados navio por navio, e o BRIN virou inútil (leu o dia todo). Num feed real as linhas entram em ordem de tempo, e foi assim que o seed foi corrigido. Se algum dia houver carga em lote fora de ordem (por exemplo reprocessar a DLQ de dias antigos), o BRIN dessa partição perde eficácia.
