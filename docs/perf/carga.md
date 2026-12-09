# Teste de carga

Máquina de desenvolvimento (WSL2, Docker Desktop, tudo no mesmo host): Kafka, PostGIS, processor,
alert engine, API e o próprio k6 competem pela mesma CPU. Os números abaixo são um piso, não um
teto. O objetivo é achar gargalos e ter uma linha de base.

## 500 clientes WebSocket (`make k6-ws`)

`infra/k6/ws-clients.js`: sobe 500 clientes em 20 s, mantém 60 s, todos inscritos na área
inteira do porto. Cenário: simulador com 300 navios (`make sim-busy`), que gera cerca de 17 mensagens
de posição por segundo e mais de mil alertas abertos (o pior caso de alertas).

| Métrica | Antes | Depois |
|---|---|---|
| Clientes conectados | 500 / 500 | 500 / 500 |
| Conexão (p95) | 117 ms | 31 ms |
| Intervalo entre quadros de posição (p95) | 1,51 s | 1,06 s |
| Mensagens recebidas, total (90 s) | 1,49 milhão | 231 mil |
| Dados recebidos | 511 MB (5,7 MB/s) | 142 MB (1,6 MB/s) |
| Quadros descartados por cliente lento | 0 | 0 |
| Checks (login, upgrade 101) | 100 % | 100 % |

**O que o teste achou.** 97 % das mensagens do "antes" eram alertas: o motor republica cada alerta
aberto a cada 15 s (`updated`) e a API repassava cada uma a todos os 500 clientes (~33 quadros por
segundo por cliente), enquanto o painel só precisa saber de `opened` e `closed`, já que a lista se
atualiza sozinha a cada 10 s. A API passou a empurrar só `opened` e `closed`: o tráfego caiu 6,4x
em mensagens e 3,6x em bytes, e o p95 de conexão e de intervalo entre quadros melhorou junto.

**Como ler "quadros de posição".** O servidor manda no máximo 1 quadro por segundo por cliente e só
com os navios que mudaram. Por isso o intervalo médio é de ~1 s e um quadro tem ~18 navios em média,
não os 300.

Para repetir: `make up migrate seed`, `make api`, `make processor`, `make alerts`, `make sim-busy`,
espere 1 min e rode `make k6-ws`. O contador `harbor_api_ws_frames_total{outcome="dropped"}` da API
(`localhost:8000/metrics`) mostra os quadros descartados.

## Ingestão de 5.000 mensagens/s: **meta não atingida**

O k6 sozinho não fala Kafka (precisaria da extensão xk6-kafka, não instalada). A vazão do
processor foi medida no M2 com 50 mil mensagens e 6 partições: **~2.400 msg/s** em uma instância
(3 execuções: 2.358 / 2.399 / 2.448), limitada pela gravação no PostgreSQL. A meta de 5.000 msg/s
exigiria mais de uma instância do processor (as 6 partições permitem) ou gravação em lotes
maiores. Não foi medido aqui.
