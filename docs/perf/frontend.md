# Desempenho do front (mapa ao vivo)

## O que foi medido
Taxa de quadros do navegador (`requestAnimationFrame`) com o console aberto sobre Santos, durante 6 s por cenário, com o **feed ocupado**: a cada segundo todos os navios recebem uma posição nova no `vesselStore`, como se o WebSocket entregasse um quadro completo. Os navios são sintéticos, espalhados numa área de ~18 × 18 km, 4 tipos, com nome (rótulos ligados), zonas e camada OpenSeaMap ativas.

| Navios no mapa | FPS da página | Pior quadro |
|---|---|---|
| 300 | 112,8 | 27,8 ms |
| 2.000 | 104,5 | 20,8 ms |
| 5.000 | 110,4 | 20,9 ms |

Ambiente: Chrome numa máquina de desenvolvimento (WSL2 + Windows), tela que atualiza a ~120 Hz (por isso o FPS passa de 60). Modo de desenvolvimento do Vite (sem minificação). Os números variam por máquina: servem para comparar cenários, não para prometer um valor.

## Como ler
- O **FPS da página** mede se a thread principal continua livre (rolagem, cliques, digitação). Ele quase não cai de 300 para 5.000 navios, e o ponto é esse: a frequência das mensagens **não** está ligada ao render do React.
- O laço de desenho do mapa redesenha a **15 quadros por segundo** de propósito (`FRAME_MS = 66`). A posição entre dois quadros do servidor é estimada por *dead reckoning*, e 15 fps já parece fluido nas velocidades de navio. Isso deixa folga de CPU/GPU.
- O pior quadro (~21–28 ms) é o redesenho do deck.gl coincidindo com a atualização do feed; fica abaixo de dois quadros a 60 Hz.

## Por que é rápido
1. Posições ficam num `Map` mutável fora do React (`vesselStore`); o WebSocket só escreve nele.
2. O React renderiza apenas painéis e listas, e lê o navio selecionado no máximo 1 vez por segundo.
3. Um laço único (`requestAnimationFrame`) monta o array de navios e chama `overlay.setProps({ layers })`. O deck.gl desenha em WebGL, na GPU.
4. O servidor já entrega no máximo 1 item por navio por segundo (ver a seção "WebSocket ao vivo" do GUIA-DO-PROJETO, M3).

## Como repetir
Com `make up`, `make api` e `pnpm --dir apps/web dev`, abra o console, e no DevTools rode o script que injeta navios por `window.__vesselStore` (existe só em modo dev) e conte `requestAnimationFrame`. O código usado está descrito no GUIA-DO-PROJETO (seção M4).

## Não medido ainda
- Uso de CPU/memória ao longo de horas, e o custo do parse do JSON do WebSocket (Web Worker previsto para o M7).
