# Visão de produto — Harbor VTS

## Problema
Centros de controle de portos, terminais e instalações offshore precisam saber, em tempo real, **onde está cada embarcação, para onde vai e se há risco**: colisão, entrada em área proibida, excesso de velocidade no canal. O operador passa o turno inteiro olhando essa tela. Ela precisa ser rápida, clara e confiável.

## Usuários
| Perfil | O que faz | Permissão |
|---|---|---|
| **Viewer** | acompanha o tráfego (agente marítimo, gestor) | ver mapa, navios e histórico |
| **Operator** | operador do centro de controle | tudo do viewer + reconhecer alertas |
| **Admin** | configura o sistema | tudo + criar e editar zonas, limites e usuários |

## Área de referência
Porto de Santos (SP) e canal de acesso. Bounding box aproximada: lat −24.10 a −23.85, lon −46.45 a −46.20.
> A cobertura AIS gratuita no Brasil depende de estações voluntárias e pode ser baixa. Se Santos vier com poucos navios, use o **simulador** (padrão) ou uma área com muito tráfego, como Roterdã ou o Canal da Mancha, só para validar o volume.

## Funcionalidades (MVP)
1. **Mapa ao vivo**: navios com ícone orientado pelo rumo, cor por tipo, rótulo com nome em zoom alto, rastro dos últimos 15 min.
2. **Painel do navio**: nome, MMSI, IMO, indicativo, tipo, dimensões, destino, ETA, velocidade (SOG), rumo (COG), proa (heading), status de navegação e hora do último sinal.
3. **Busca e filtros**: por nome/MMSI, por tipo, por status (em movimento, fundeado, atracado), e ocultar navios sem sinal há mais de 10 min.
4. **Zonas**: polígonos de canal, fundeadouro, área restrita e limite do porto, com limite de velocidade opcional. O admin desenha no mapa.
5. **Alertas**:
   - entrada/saída de zona restrita;
   - velocidade acima do limite da zona;
   - risco de colisão (CPA < limiar e 0 < TCPA < limiar);
   - perda de sinal AIS (navio em movimento sem atualização há X min).
   O operador reconhece o alerta (ack), que fica registrado com usuário e horário.
6. **Playback**: escolher um intervalo nas últimas 24h e reproduzir a 1x/10x/60x, com uma linha do tempo.
7. **Login e perfis** (viewer/operator/admin).

## Requisitos não funcionais
- Latência ponta a ponta (mensagem AIS → navio na tela) **< 2 s** no p95.
- Mapa fluido (**≥ 50 FPS**) com **2.000 navios** em notebook comum.
- Nenhuma mensagem duplicada ou perdida no banco após reinício de serviço.
- Subir tudo localmente com **um comando** (`make up`).
- Tema escuro por padrão (uso noturno em centro de controle), com tema claro opcional.

## Fora de escopo (por enquanto)
- Radar real e fusão radar + AIS (o modelo de dados já prevê `source`).
- Cartas náuticas oficiais S-57 (usamos o mapa base + a camada OpenSeaMap).
- App mobile.
- Integração com sistemas portuários reais (line-up, praticagem); isso fica para o projeto Berth Planner.
