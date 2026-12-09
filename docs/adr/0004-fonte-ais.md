# ADR 0004 — Fonte de dados AIS: simulador por padrão, AISStream como adaptador

- Status: aceito (2026-12-09)

## Contexto
O projeto foi desenhado para ingerir AIS da AISStream.io. Em 2026-12-09 a documentação oficial (aisstream.io/documentation) e o README do GitHub deles confirmam:

- "aisstream.io will be deprecated and shut down on December 31, 2026 (UTC)" e "The API will be inaccessible".
- "New account sign-ups and API key creation are currently disabled" (página inicial, página de contas e documentação).

Ou seja: não dá para obter chave nova e o serviço some em 31/12/2026. Mesmo antes disso, em teste real o handshake do WebSocket levou ~30 s, e uma chave inválida fez o servidor fechar a conexão sem enviar frame de erro.

## Decisão
1. O **simulador continua sendo a fonte padrão** (`AIS_SOURCE=simulator`). Já era regra do projeto: testes, E2E e demo nunca dependem de serviço externo.
2. O **cliente AISStream fica no código como adaptador** (`AIS_SOURCE=aisstream`), testado contra um servidor WebSocket falso (assinatura, frames binários, reconexão, backoff, frame de erro, desligamento). Não foi validado com dados reais, pois não há chave.
3. Como todo evento entra por `ais.raw.v1` com o envelope padrão, trocar ou acrescentar uma fonte não exige mudar `processor`, `api` nem `web`.

## Alternativas avaliadas (fontes oficiais, 2026-12-09)
| Fonte | Acesso | Cobertura | Entrega | Observação |
|---|---|---|---|---|
| Digitraffic (Finlândia) | sem chave nos docs lidos; cabeçalho `Digitraffic-User` recomendado | águas finlandesas | MQTT sobre WebSocket (push), sem filtro por área (o cliente filtra) | a única gratuita com streaming; mapeável para o `raw` no formato AISStream |
| BarentsWatch (Noruega) | cadastro + `client_credentials` | ZEE da Noruega, sem barcos pequenos | protocolo de streaming não confirmado | licença NLOD, exige crédito |
| AISHub | só quem compartilha um receptor próprio | mundial (estações voluntárias) | polling HTTP, no máximo 1 requisição por minuto | proíbe repassar dado bruto |
| VesselFinder, MyShipTracking, Kpler, Spire | pagos ou trial | mundial | REST/stream | nenhum gratuito para Santos |

Nenhuma alternativa gratuita cobre o Brasil com streaming. Isso reforça a decisão 1.

## Consequências
- A demo pública roda com o simulador, como já previsto no M8.
- Para mostrar dado real, a Digitraffic foi adicionada como segunda fonte ao vivo (outra região, outro bbox), sem mexer no resto do pipeline: ver ADR 0005.
- Os valores "indisponível" e o formato de `MetaData` da AISStream não são documentados; o `processor` usa os do padrão ITU-R M.1371 e lê a posição só de `Message.<tipo>` (ver `docs/EVENTOS.md`).
