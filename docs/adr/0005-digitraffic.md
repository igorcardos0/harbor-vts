# ADR 0005 — Digitraffic (Finlândia) como fonte AIS ao vivo

- Status: aceito (2026-12-09)

## Contexto
A AISStream encerra em 31/12/2026 e não emite chaves novas (ADR 0004). Nenhuma fonte gratuita cobre o Brasil com streaming. Para o projeto poder mostrar **dado real** e provar que o pipeline aceita mais de uma fonte, a única opção gratuita com entrega por push é a Digitraffic (Fintraffic), que cobre águas finlandesas.

## Decisão
Adicionar `AIS_SOURCE=digitraffic`, lendo MQTT sobre WebSocket em `wss://meri.digitraffic.fi:443/mqtt`, tópicos `vessels-v2/+/location`, `vessels-v2/+/metadata` e `vessels-v2/status`.

- **Mapeamento para o formato AISStream.** Localização vira `PositionReport` e metadados viram `ShipStaticData`, para o `processor` tratar todas as fontes igual.
- **Filtro de área no cliente.** O MQTT só filtra por navio, e o feed inteiro traz ~40 localizações por segundo para todo o Báltico. A área (`AIS_BBOX`, padrão Golfo da Finlândia) é aplicada no ingestor. Metadados só passam para navios já vistos dentro da área, porque não têm posição.
- **Padrão de área por fonte.** Santos para simulador e AISStream, Golfo da Finlândia para Digitraffic.
- **Contrato:** `digitraffic` entra como novo valor de `source`. Mudança aditiva no `v1`, aceitável porque todos os consumidores estão neste monorepo e são atualizados no mesmo commit (regra do projeto), sem criar `.v2`.
- **Reconexão mais lenta** (base 5 s, teto 120 s): a documentação limita conexões MQTT por IP. Uma conexão silenciosa por 120 s é derrubada e refeita.
- **Identificação:** `client_id` com o nome da aplicação e um sufixo aleatório (dois clientes com o mesmo id se derrubam). Nenhum dado pessoal.

## Verificado no feed real (2026-12-09)
- Handshake em ~1 s. Em 25 s chegaram ~1.000 localizações e ~66 metadados.
- `sog` 102,3 ("indisponível") aparece de verdade e é repassado sem alteração.
- `draught` vem em décimos de metro; `eta` vem empacotado em bits do padrão AIS (mês 4 bits, dia 5, hora 5, minuto 6). Decodificados e conferidos contra os destinos das embarcações.
- Rodando contra o Kafka: 367 eventos de 96 navios na área, 0 violações de contrato, 0 `event_id` repetidos.

## Consequências
- O projeto mostra dado real sem depender de chave nem de conta.
- O mapa do M4 precisa permitir outra região (Helsinki) além de Santos quando rodar com dado real.
- **Licença não localizada** nas páginas lidas da Digitraffic (a taxa de MQTT sem o cabeçalho de identificação é 5 conexões por minuto por IP). Até confirmar em digitraffic.fi, creditar a fonte (Fintraffic / digitraffic.fi) onde o dado aparecer.
- Sem SLA: avisos de descontinuação saem pelo serviço de status deles (status.digitraffic.fi).
