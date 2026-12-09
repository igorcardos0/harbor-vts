# ADR 0001 — Monorepo com apps, serviços e contratos separados

- **Status:** aceito
- **Data:** 2026-12

## Contexto
O sistema tem front (React/TS), API (Python) e 3 workers (Python), que compartilham contratos de eventos e de API. É mantido por uma pessoa e precisa subir com um comando.

## Decisão
Um único repositório com `apps/` (web, api), `services/` (ingestor, processor, alert-engine), `packages/` (contracts, py-common) e `infra/`. Python como workspace `uv`; front com `pnpm`. Um `Makefile` na raiz orquestra tudo.

## Consequências
- ✅ Um clone e `make up` sobem tudo; um PR muda contrato e consumidores juntos; um CI só.
- ✅ Os contratos versionados em `packages/contracts` geram os tipos do front, e o CI detecta divergência.
- ❌ O CI precisa ser bem dividido (jobs paralelos) para não ficar lento.
- ❌ Em um time grande, cada serviço poderia ter repositório e ciclo de release próprios. Fora do escopo aqui.

## Alternativas consideradas
- **Polyrepo (um repo por serviço):** mais isolamento, mas triplica setup e CI e dificulta versionar contratos.
- **Nx/Turborepo:** bom para monorepo só de JS/TS; com Python no meio, acrescenta complexidade sem ganho real.
