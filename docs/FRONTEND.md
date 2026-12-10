# Front-end — Harbor VTS

`apps/web`: React 19 + TypeScript (strict) + Vite, `pnpm`.

## Bibliotecas
| Função | Escolha |
|---|---|
| Mapa base | MapLibre GL JS |
| Camadas de alto volume | deck.gl (`MapboxOverlay`, modo `interleaved`) |
| Mapa base (tiles) | OpenFreeMap (sem chave) ou estilo próprio escuro; camada náutica raster do **OpenSeaMap** (`tiles.openseamap.org/seamark/{z}/{x}/{y}.png`) por cima |
| Desenho de zonas | `terra-draw` + adapter MapLibre |
| Dados REST | TanStack Query |
| Estado de UI | Jotai |
| Estilo | Tailwind CSS + tokens de tema em CSS variables |
| Componentes | componentes próprios acessíveis (foco, aria, teclado), documentados no Storybook |
| Design system | Storybook |
| Rotas | React Router |
| Tipos da API | `openapi-typescript` a partir de `packages/contracts/openapi.json` |

## Telas
1. **Login**
2. **Console (tela principal)**
   - Cabeçalho: relógio UTC/local, navios ativos, msgs/s, alertas abertos (com badge de severidade), usuário e tema.
   - Mapa em tela cheia.
   - Barra lateral esquerda recolhível: busca, filtros (tipo, status, sem sinal), camadas (zonas, rastros, rótulos, OpenSeaMap).
   - Painel direito: detalhes do navio selecionado ou a lista de alertas.
   - Toast + som (opcional e desligável) para alerta de severidade alta.
3. **Playback**: o mesmo mapa com linha do tempo embaixo (play/pause, 1x/10x/60x, arrastar). O WebSocket ao vivo é desligado nesse modo.
4. **Zonas (admin)**: lista + desenho/edição no mapa + formulário (nome, tipo, limite de velocidade).

## Camadas do mapa (deck.gl)
| Camada | Tipo | Detalhe |
|---|---|---|
| `zones` | `GeoJsonLayer` | preenchimento translúcido por tipo, borda tracejada nas restritas |
| `trails` | `PathLayer` | últimos 15 min do navio selecionado (ou de todos, se ativado) |
| `vessels` | `IconLayer` | ícone de seta/casco rotacionado por `heading ?? cog`; cor por grupo de tipo; navio parado vira círculo |
| `cpa-lines` | `LineLayer` | linha entre os dois navios de um alerta de colisão aberto |
| `labels` | `TextLayer` | nome do navio só com zoom ≥ 13 |
| `selection` | `ScatterplotLayer` | anel no navio selecionado |

Clique/hover com `pickable: true` + `getTooltip`.

## Desempenho em tempo real
O mapa recebe milhares de atualizações por segundo e não pode re-renderizar a árvore React a cada uma. Como é feito:

1. **Posições fora do React.** Um *store* simples (`vesselStore.ts`) guarda `Map<number, Vessel>` mutável, num módulo, **não** em `useState` nem em atom.
2. **O WS só escreve no store.** O handler do WebSocket faz `store.upsert(items)` e marca `dirty = true`. Ele não chama nenhum setState.
3. **Um laço por frame.** Um `requestAnimationFrame` checa `dirty`; se estiver sujo, monta **um array novo** (`Array.from(map.values())`) e chama `overlay.setProps({ layers })`. O deck.gl recalcula só os atributos que mudaram (use `updateTriggers` e `dataComparator` quando fizer sentido).
4. **Interpolação.** Entre um frame do servidor (1 s) e o próximo, cada navio é desenhado na posição projetada por `sog`/`cog` (*dead reckoning*), limitado a 30 s, para o movimento ficar suave sem mais tráfego de rede.
5. **React só para UI.** Painel, listas e cabeçalho leem um *snapshot* do store numa frequência baixa (ex.: `useSyncExternalStore` com throttle de 1 s) ou só o navio selecionado.
6. **Lista de navios virtualizada** (`@tanstack/react-virtual`) se mostrar todos.
7. **Parse fora da main thread** (opcional, no marco M7): mover WebSocket + parse para um **Web Worker** e transferir `Float32Array` com lon/lat/ângulo via `postMessage` com *transferables*.
8. **Medir sempre**: React Profiler + aba Performance do Chrome + um overlay de FPS (`stats.js`) só em modo dev. Registre os números (300 / 2.000 / 5.000 navios) em `docs/perf/frontend.md`.

## Design (console de operador)
- **Tema escuro por padrão**: fundo do mapa escuro e pouco saturado, para os navios e alertas aparecerem.
- Paleta semântica: severidade (info, warning, high) separada das cores de tipo de navio. Nunca depender só da cor: use ícone e texto também.
- Tipografia: Inter (ou similar) com **números tabulares** para coordenadas, velocidade e horário.
- Formato dos dados: coordenadas em `23°58.874'S 046°18.007'W` (graus e minutos decimais, padrão náutico), velocidade `11.2 kn`, distância `0.18 NM`, horários em UTC com o local ao lado.
- Densidade alta, mas com hierarquia clara: o operador olha de relance.
- Atalhos de teclado: `/` busca, `Esc` limpa a seleção, `A` abre os alertas, `Espaço` dá play/pause no playback.
- Acessibilidade: foco visível, navegação por teclado nos painéis, `aria-live="assertive"` para alerta alto, contraste AA.

## Organização (feature-based + Atomic no `shared/ui`)
```
src/
├── app/            (router, providers, theme)
├── features/
│   ├── live-map/   (MapView, layers/, vesselStore.ts, useLiveSocket.ts, deadReckoning.ts)
│   ├── vessel-panel/
│   ├── alerts/
│   ├── playback/
│   ├── zones/
│   └── auth/
└── shared/
    ├── ui/         (atoms: Button, Badge, Kbd... / molecules: SearchBox, AlertCard...)
    ├── lib/        (apiClient.ts, wsClient.ts, geo.ts, format.ts)
    └── types/      (api.d.ts gerado)
```

## Testes do front
- **Vitest + Testing Library**: `format.ts` (graus/minutos, nós, NM), `deadReckoning.ts`, `vesselStore` (upsert, ignora mensagem mais antiga), componentes (AlertCard, VesselPanel, permissões escondendo botões).
- **Storybook**: todos os átomos e moléculas, nos temas claro e escuro.
- **Playwright** (com simulador de seed fixa): login, navio aparece no mapa, clicar abre o painel, alerta de colisão aparece e o operador reconhece, viewer não vê o botão de ack, playback anda.
