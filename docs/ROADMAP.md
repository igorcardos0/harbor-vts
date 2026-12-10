# Roadmap — Harbor VTS

Checklist dos marcos do projeto. Cada item vira um commit; ao fechar um marco o README é atualizado e a suíte completa roda.

---

## M0 — Fundação
- [x] Repo clonado em `projetos/harbor-vts`, git configurado como `igorcardos0`
- [x] Estrutura de pastas (ver `docs/ARQUITETURA.md`), `.gitignore`, `.editorconfig`, `.env.example`
- [x] Workspace `uv` (raiz + `packages/py-common`) e `pnpm` em `apps/web`
- [x] `infra/docker-compose.yml` com Kafka (KRaft), kafka-init (tópicos), PostGIS e kafka-ui
- [x] `Makefile` com `up`, `down`, `logs`, `lint`, `test`
- [x] CI com lint vazio passando — YAML validado e os mesmos comandos passam localmente; a primeira execução no GitHub acontece no push
- [x] ADRs 0001–0003 copiados para `docs/adr`

## M1 — Ingestão
- [x] `py-common`: envelope, settings (pydantic-settings), logging JSON, producer Kafka
- [x] Simulador determinístico (seed, N navios, rotas de Santos, mensagens tipo 1/5, cenários forçados de colisão, velocidade e perda de sinal)
- [x] Cliente AISStream com reconexão e backoff (ativado por `AIS_SOURCE=aisstream`) — implementado e testado contra servidor WebSocket falso; **não validado com dados reais** (serviço encerra em 31/12/2026 e não cria mais chaves, ver `docs/adr/0004-fonte-ais.md`). O simulador segue como fonte padrão.
- [x] (extra) Fonte ao vivo Digitraffic (Finlândia) via MQTT sobre WebSocket, validada com dado real: 367 eventos de 96 navios, 0 violações de contrato — ver `docs/adr/0005-digitraffic.md`
- [x] Publicação em `ais.raw.v1` com chave = MMSI e `event_id` determinístico
- [x] Testes: event_id estável, simulador reproduzível com a mesma seed
- [x] `make sim` funcionando e mensagens visíveis no kafka-ui

## M2 — Processamento e persistência
- [x] Alembic + migração inicial (vessels, vessel_last_position, positions particionada, zones, alerts, users)
- [x] Job de partições (criar as futuras e dropar as com mais de 7 dias)
- [x] Consumer `processor` com commit manual de offset
- [x] Normalização (valores indisponíveis → null, unidades)
- [x] Insert idempotente + upsert condicional da última posição
- [x] Publicação de `vessel.position.v1` e `vessel.static.v1`
- [x] Retentativa com tenacity + DLQ com headers
- [x] Script `reprocess_dlq.py` + `make reprocess-dlq`
- [x] Testes de integração (testcontainers) de todos os casos do `docs/TESTES.md` › Processor
- [x] `EXPLAIN ANALYZE` das consultas principais em `docs/perf/consultas.md` (achou um índice redundante e um BRIN que não funcionava logo após a carga; corrigidos na migração `0002`)

## M3 — API
- [x] FastAPI base, `/health`, `/ready`, problem+json, logging com correlation id
- [x] Auth JWT + perfis + seeds de usuários
- [x] Rotas de vessels, search, track, zones (GeoJSON), alerts, stats
- [x] Consumer de broadcast + `/ws/live` com subscribe por bbox, flush de 1 s e descarte para cliente lento (alertas pelo WebSocket entram com o motor de alertas, no M5)
- [x] Exportar OpenAPI para `packages/contracts` + checagem no CI
- [x] Testes de rotas, perfis e WebSocket

## M4 — Front: mapa ao vivo
- [x] Vite + React + TS strict, Tailwind, Jotai, TanStack Query, React Router
- [x] Tipos gerados do OpenAPI (`pnpm run types`)
- [x] Tela de login e rota protegida
- [x] MapLibre + estilo escuro + camada OpenSeaMap
- [x] `vesselStore` fora do React + WebSocket + laço por `requestAnimationFrame`
- [x] `IconLayer` com rotação e cor por tipo, `TextLayer` por zoom, seleção por clique
- [x] Dead reckoning entre frames
- [x] Painel do navio + busca + filtros
- [x] Cabeçalho com estatísticas
- [x] Testes Vitest (store, format, deadReckoning, VesselPanel)
- [x] Medir FPS com 300 / 2.000 navios e anotar em `docs/perf/frontend.md`
- [x] GIF do mapa ao vivo no README (`docs/img/harbor-vts-demo.gif`)

## M5 — Alertas e zonas
- [x] Serviço `alert-engine` (estado em memória por navio + grid espacial para pares candidatos)
- [x] Regras: entrada/saída de zona, velocidade (2 leituras), CPA/TCPA, perda de sinal
- [x] Deduplicação, atualização e fechamento automático
- [x] Publicação em `alert.v1` + gravação em `alerts`
- [x] Front: lista de alertas, toast, linha de CPA no mapa, botão de reconhecer (operator+)
- [x] Front admin: desenhar e editar zonas com terra-draw
- [x] Seeds das zonas de Santos
- [x] Testes do `docs/TESTES.md` › Alert engine

## M6 — Playback
- [x] Endpoint `/playback` com `date_bin` + `DISTINCT ON` (feito no M3, com testes de limite)
- [x] Front: timeline, play/pause, velocidades (1x/10x/60x), arrastar, interpolação entre quadros
- [x] Teste E2E do playback (`apps/web/e2e/playback.spec.ts`)

## M7 — Qualidade e desempenho
- [x] Suíte Playwright completa (`docs/TESTES.md` › E2E) rodando no CI (job `e2e` escrito; a primeira execução no GitHub ainda não foi conferida)
- [x] Storybook com os componentes de `shared/ui` (temas claro e escuro)
- [x] k6: 500 clientes WS (feito, achou e corrigiu o excesso de alertas); a ingestão de 5.000 msg/s não foi atingida (~2.400 msg/s): `docs/perf/carga.md`
- [x] Métricas Prometheus em todos os serviços (`make obs` sobe o Prometheus; Grafana ficou de fora: o Prometheus já mostra os gráficos que importam)
- [x] (Opcional) WebSocket + parse num Web Worker: medido e descartado, o parse custa 0,18 ms por quadro de 300 navios ([ADR 0008](adr/0008-sem-web-worker.md))
- [x] Seção "Performance" do README preenchida com números reais

## M8 — Deploy e acabamento
- [x] Dockerfiles de produção (multi-stage, usuário não-root) e `make prod-up` (`infra/docker-compose.prod.yml`, testado localmente)
- [x] Deploy numa VPS (Hetzner) com Compose + Caddy (HTTPS via sslip.io) em modo simulador; o Caddy repassa `/api` e `/ws`
- [x] Deploy do web na Vercel (`VITE_API_URL` aponta para a API; CORS por `CORS_ORIGINS`; o WebSocket vai direto ao VPS, não pelas reescritas da Vercel); a raiz do VPS redireciona para a Vercel (`FRONT_URL`)
- [x] Acesso de visitante: `POST /auth/guest` emite um token `viewer` de 2 h, sem conta nem senha (`GUEST_LOGIN=true`, 30 req/min por IP)
- [x] README final: GIF, diagrama, como rodar, stack, números, link da demo com acesso de visitante, licença e créditos
- [x] Documentação de deploy (`docs/DEPLOY.md`), lista de tecnologias (`docs/STACK.md`), `SECURITY.md`, `CONTRIBUTING.md` e índice em `docs/README.md`
- [ ] Projeto fixado no perfil do GitHub

## M9 — Extras (opcional)
- [ ] Citus: `positions` distribuída por mmsi + ADR com os trade-offs
- [ ] Câmeras: player HLS de uma câmera pública de porto, aberto pelo painel da zona
- [ ] Extrair `shared/ui` para o projeto **Operator UI Kit**
