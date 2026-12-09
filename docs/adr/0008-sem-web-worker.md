# ADR 0008 — Sem Web Worker para o parse do WebSocket

- Status: aceito (2026-12-09)

## Contexto
O roadmap listava, como opcional, mover o `JSON.parse` dos quadros do WebSocket para um Web Worker, para tirar trabalho da thread principal. Um Worker custa complexidade: serialização na ida e na volta, ciclo de vida, mais um bundle e mais um ponto de falha nos testes.

## Medição
Custo, na thread principal, de um quadro de posições (parse + aplicação no `vesselStore`), média de 300 execuções, Node 26 sobre Vitest, na máquina de desenvolvimento:

| Navios no quadro | Tamanho | Parse | Aplicar no store |
|---|---|---|---|
| 300 | 32 KiB | 0,18 ms | 0,08 ms |
| 5.000 | 538 KiB | 2,14 ms | 0,29 ms |

O servidor envia no máximo **1 quadro por segundo** por cliente, e o render roda a 15 fps (66 ms por quadro). Mesmo com 5.000 navios mudando no mesmo segundo, o parse ocupa cerca de 0,2 % do tempo da thread.

## Decisão
Não usar Web Worker. O ganho medido é desprezível, e o gargalo real de um mapa com milhares de navios é o desenho (WebGL, já feito no deck.gl), não o JSON.

## Consequências
- ✅ Código mais simples e testável.
- ❌ Se a API passar a enviar quadros muito maiores ou mais frequentes (ex.: 20 quadros por segundo com 50 mil navios), vale medir de novo. Alternativas antes de um Worker: protocolo binário (MessagePack) ou quadros com só o que mudou.
- Os números são de Node, não de um navegador; o parse do V8 é o mesmo motor, mas um navegador com o mapa rodando tem mais concorrência. Não medi no navegador.
