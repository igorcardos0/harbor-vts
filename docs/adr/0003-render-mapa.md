# ADR 0003 — Renderização do mapa: MapLibre + deck.gl, posições fora do React

- **Status:** aceito
- **Data:** 2026-12

## Contexto
O mapa precisa mostrar de centenas a milhares de navios atualizando a cada segundo, por um turno inteiro, sem travar nem vazar memória. Abordagens ingênuas (um `<Marker>` React por navio, `setState` a cada mensagem do WebSocket) degradam rápido a partir de algumas centenas de pontos.

## Decisão
1. **MapLibre GL** como mapa base (open source, sem chave, compatível com o ecossistema Mapbox GL).
2. **deck.gl** (`MapboxOverlay` interleaved) para navios, rastros, zonas e rótulos: tudo em WebGL, numa camada só por tipo de dado.
3. **Posições num store mutável fora do React.** O WebSocket só escreve no store; um laço de `requestAnimationFrame` gera um array novo e atualiza as camadas quando há mudança. React cuida só da UI (painéis, listas), lendo snapshots com throttle.
4. **O servidor agrupa e reduz**: 1 frame por segundo, última posição por navio, filtrada pela bbox do cliente.
5. **Dead reckoning** no cliente para suavizar o movimento entre frames.

## Consequências
- ✅ Meta de ≥ 50 FPS com 2.000 navios em notebook comum (medir e documentar).
- ✅ Custo de render independente da frequência de mensagens AIS.
- ❌ O estado das posições fica fora das devtools do React; é preciso um painel de debug próprio (contagem, idade das mensagens).
- ❌ deck.gl tem curva de aprendizado (accessors, `updateTriggers`, picking).

## Alternativas consideradas
- **Leaflet + marcadores DOM:** simples, mas trava com volume.
- **Camada GeoJSON nativa do MapLibre (`setData`):** boa opção e mais leve; o deck.gl foi escolhido pela flexibilidade (ícones rotacionados, paths e linhas de CPA).
- **Canvas 2D próprio:** controle total, mas reinventa picking, projeção e zoom.
