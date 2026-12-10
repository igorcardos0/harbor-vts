# Guia do projeto — o que cada peça faz e por que existe

Este guia explica o **porquê** de cada peça, em linguagem simples. Ele cresce a cada marco. Para o checklist do que falta, veja o [ROADMAP](ROADMAP.md); para as decisões formais, os [ADRs](adr/); para os termos do mar (AIS, MMSI, CPA...), o [DOMINIO](DOMINIO.md).

## O sistema em um minuto

Navios transmitem sua posição por rádio (AIS). O Harbor VTS recebe essas mensagens, passa por uma fila (Kafka), grava num banco geoespacial e mostra num mapa, com alertas de risco de colisão.

```
fonte AIS ──► ingestor ──► Kafka (ais.raw.v1) ──► processor ──► PostgreSQL/PostGIS ──► API ──► mapa
(simulador,                                         (M2)                              (M3)     (M4)
 AISStream,
 Digitraffic)
```

O caminho inteiro existe: fonte → ingestor → Kafka → processor → PostgreSQL/PostGIS → API (REST e WebSocket) → mapa no navegador, com o motor de alertas, o playback, os testes de carga e o deploy em produção (ver o [DEPLOY](DEPLOY.md)).

## Como ver funcionando

```bash
make up                         # sobe Kafka, PostGIS e kafka-ui
make sim                        # tráfego simulado de Santos
make live                       # ou: tráfego REAL do Golfo da Finlândia
make migrate                    # cria as tabelas no banco
make processor                  # lê o Kafka e grava no banco (em outro terminal)
make seed && make api           # usuários de teste, zonas de Santos e a API em http://localhost:8000
make web                        # o mapa em http://localhost:5173 (outro terminal)
```

Para ver:
- http://localhost:8080 → Topics → `ais.raw.v1` (o que entra), `vessel.position.v1` (o que o processor limpou) e `ais.raw.v1.dlq` (o que foi rejeitado);
- o banco, com `docker exec -it harbor-postgres psql -U harbor -d harbor`, por exemplo `SELECT name, sog_kn, ts FROM vessels JOIN vessel_last_position USING (mmsi) LIMIT 10;`.

Para a API, a tela é a documentação interativa em http://localhost:8000/docs (faça login com `operator@harbor.local` / `harbor-dev`, clique em Authorize e teste as rotas). 

---

## M0 — Fundação

**Monorepo (um repositório, várias pastas).** Os contratos entre serviços mudam junto com quem produz e quem consome; num repositório só, a mudança vai num commit e passa por um CI. Em entrevista: "evita versionar pacotes entre repositórios para um time pequeno" (ADR 0001).

**Docker Compose (Kafka, PostGIS, kafka-ui).** Qualquer pessoa sobe a infraestrutura inteira com um comando, sem instalar nada na máquina. O Kafka roda em modo KRaft (sem ZooKeeper): um container a menos. O `kafka-init` cria os tópicos com um script versionado, para a infraestrutura ser reproduzível e idempotente (rodar duas vezes não quebra).

**Volume do Kafka.** Guarda as mensagens entre um `make down` e um `make up`. Foi preciso apontar `KAFKA_LOG_DIRS` para o volume, senão a imagem gravava em `/tmp` e o volume ficava vazio.

**Makefile.** Um só vocabulário (`up`, `lint`, `test`, `sim`) para quem entra no projeto e para o CI.

**CI (GitHub Actions).** Roda lint, tipos e testes a cada push. É o que impede código quebrado de chegar na `main`.

**`uv` e `pnpm`, Python 3.12 fixo.** Cada linguagem com seu gerenciador de dependências e versão travada, para rodar igual na sua máquina e no CI.

---

## M1 — Ingestão

### Envelope e `event_id` (`py-common/envelope.py`)

Todo evento do sistema vai dentro de um "envelope" com campos fixos (quem enviou, quando aconteceu, quando chegou, de qual navio).

**Por quê:** o consumidor precisa saber tratar qualquer mensagem do mesmo jeito.

O `event_id` é um hash (`sha256`) de fonte, MMSI, horário, posição e tipo. **Não é um UUID aleatório de propósito:** a mesma mensagem AIS pode chegar duas vezes (duas estações recebem o mesmo sinal, reconexão, replay). Com hash, a repetição gera o **mesmo** id e o banco consegue ignorá-la. Com UUID, cada cópia pareceria nova. Para o hash ser estável, o horário é normalizado (UTC, milissegundos) e as coordenadas têm 6 casas fixas.

### Contratos JSON Schema (`packages/contracts`)

**Por quê:** é a fonte da verdade do formato dos eventos. O produtor valida antes de publicar e os testes validam o que sai. Se o formato mudar, muda a versão do tópico (`.v2`), e ninguém é pego de surpresa.

Acrescentar a fonte `digitraffic` foi uma mudança **aditiva** dentro do `v1`: todos os consumidores estão neste repositório e mudam no mesmo commit.

### Configuração (`py-common/settings.py`)

**Por quê:** tudo que muda entre ambientes (endereço do Kafka, fonte de dados, área, quantidade de navios) vem de variáveis de ambiente, nunca de código. A chave de API é um `SecretStr`, que não aparece em log nem em `repr`.

A área (`AIS_BBOX`) tem um padrão **por fonte**: Santos para o simulador, Golfo da Finlândia para a Digitraffic. Sem isso, a Digitraffic filtraria tudo, porque só cobre águas finlandesas.

### Log JSON com `correlation_id` (`py-common/log.py`)

**Por quê:** em produção ninguém lê log com os olhos: ferramentas filtram por campo. Cada linha é um JSON com serviço, nível, horário e um `correlation_id` que amarra todas as linhas de uma execução. Os logs de bibliotecas de terceiros (aiokafka) saem no mesmo formato.

### Producer Kafka (`py-common/kafka.py`)

**Chave = MMSI.** O Kafka só garante ordem *dentro de uma partição*, e a mesma chave sempre cai na mesma partição. Assim as posições de um navio chegam em ordem. Confirmado no tópico real: nenhum navio em duas partições.

**`acks=all` + produtor idempotente.** Uma retentativa do broker não duplica registro.

**`publish()` só espera enfileirar.** Deixa o produtor agrupar mensagens em lotes e chegar a milhares por segundo. A falha de entrega é contada e logada, nunca engolida.

### Simulador (`ingestor/simulator.py`)

**Por quê existe:** teste, E2E e demonstração nunca podem depender de um serviço externo estar no ar. Ele gera 300 navios em Santos (fundeadouro → canal → berço) no mesmo formato do feed real.

**Determinístico:** com a mesma seed, sempre as mesmas mensagens. Isso permite que o teste E2E procure "SIM-COLLISION-A" e espere o alerta sempre no mesmo momento. Três decisões tornam isso possível:
- usa **tempo virtual** (a mensagem traz o instante simulado, nunca o relógio da máquina);
- eventos ficam num **heap** ordenado por tempo, então o resultado não depende de como o chamador fatia o tempo;
- cada navio tem seu **gerador aleatório próprio** (seed + índice), então adicionar navios não muda os existentes.

**Quatro cenários forçados**, para o motor de alertas do M5 ter o que detectar:
- `SIM-COLLISION-A/B`: rumos que se cruzam, CPA de ~0,1 milha náutica e TCPA de 15 minutos;
- `SIM-SPEEDER`: 18 nós dentro do canal;
- `SIM-LOSTSIGNAL`: para de transmitir do minuto 5 ao 20, mas continua navegando.

### Pipeline (`ingestor/pipeline.py`)

**Por quê:** é a cola entre "uma fonte de mensagens" e "o Kafka". Qualquer fonte (simulador, AISStream, Digitraffic) entrega o mesmo tipo `AisMessage`, e daí em diante tudo é igual. **Trocar de fonte é mudar uma variável (`AIS_SOURCE`), sem mexer no resto.**

### Fontes de dados reais

Todas convertem para o mesmo formato JSON (o da AISStream), para o `processor` do M2 tratar todas igual.

| Fonte | Situação | Detalhe |
|---|---|---|
| Simulador | padrão, sempre disponível | Santos |
| AISStream | adaptador pronto, **só testado contra servidor falso** | o serviço encerra em 31/12/2026 e não emite chaves novas (ADR 0004) |
| Digitraffic | **funcionando com dado real** | Golfo da Finlândia, MQTT sobre WebSocket (ADR 0005) |

**Reconexão com backoff exponencial e jitter.** Redes caem. O cliente espera 1 s, 2 s, 4 s... até um teto, com uma parte aleatória. **Por quê:** não martelar um servidor que está fora e não fazer todos os clientes voltarem no mesmo instante. O expoente é limitado, porque senão, após ~17 h de queda, o cálculo estoura e derruba o processo.

**Desligamento rápido.** `Ctrl+C` interrompe até uma conexão ainda em handshake (antes demorava ~6 s). **Por quê:** o `docker stop` só espera 10 s antes de matar o processo no meio de um envio.

### Testes que merecem ser lembrados

- **`event_id` com valor fixo**, recalculado por fora com `hashlib`: se a receita mudar sem querer, a idempotência de todos os consumidores quebraria.
- **Reprodutibilidade entre processos** com `PYTHONHASHSEED` diferentes: o `hash()` do Python é aleatório por processo e quebraria a seed sem aviso.
- **Os cenários fazem o que dizem:** o teste calcula CPA/TCPA com a fórmula do `DOMINIO.md` a partir das mensagens do par de colisão.
- **Fixtures reais:** os testes da Digitraffic usam mensagens capturadas do feed de verdade, não dados inventados.
- **Servidor WebSocket falso** (AISStream) e **cliente MQTT falso** (Digitraffic): permitem testar reconexão, silêncio e parada sem rede.
- **Bug achado pelos testes:** COG de 359,96° arredondava para `360.0`, que no AIS significa "não disponível".

---

## M2 — Processamento e persistência

### Migrações com Alembic (`apps/api/migrations`)

**Por quê:** o banco muda ao longo do projeto, e mudar tabela "na mão" faz cada máquina ficar diferente. Cada alteração é um arquivo versionado que sobe (`upgrade`) e desce (`downgrade`), e `make migrate` leva qualquer banco ao estado atual. As migrações são SQL escrito à mão porque o Alembic não sabe gerar colunas `geography` do PostGIS nem tabelas particionadas.

### As tabelas

- **`vessels`**: um registro por navio (nome, tipo, tamanho, destino). Vem das mensagens "estáticas", que chegam raramente.
- **`vessel_last_position`**: só a posição *mais recente* de cada navio. **Por quê:** o mapa pergunta "onde estão todos agora?" o tempo todo; ler uma tabela pequena é muito mais rápido do que procurar a última linha de milhões.
- **`positions`**: o histórico completo, base do rastro e do playback.
- **`zones`, `alerts`, `users`**: criadas já, usadas a partir do M3 e do M5.

### Particionamento por dia (`partitions.py`)

`positions` é dividida em uma tabela física por dia. **Por quê:** (1) apagar dados antigos vira `DROP` de uma tabela inteira, instantâneo, em vez de um `DELETE` de milhões de linhas; (2) uma consulta por horário só abre as tabelas dos dias envolvidos (o banco "poda" as outras). Um job cria as partições dos próximos dias e remove as com mais de 7 dias, ao iniciar e a cada hora.

### Normalização (`normalize.py`)

**Por quê:** o padrão AIS não tem "campo vazio". Ele usa números mágicos: latitude 91, velocidade 102,3, rumo 360, proa 511 significam "não sei". Se um desses entrar no banco, um navio aparece "a 102 nós" e o alerta de velocidade dispara à toa. Aqui todos viram `null`, e uma mensagem sem posição é descartada. O ETA, que o AIS manda sem ano, tem o ano deduzido ("janeiro" visto em dezembro é janeiro do ano que vem). É função pura, sem banco, por isso tem muitos testes baratos.

### Gravação idempotente (`store.py`)

**Idempotente** quer dizer: fazer duas vezes dá o mesmo resultado que fazer uma. **Por quê:** o Kafka entrega "pelo menos uma vez", então a mesma mensagem pode chegar repetida (queda no meio do lote, reprocessamento). Se a gravação não fosse idempotente, haveria navios duplicados no histórico. As duas regras que fazem isso:
- histórico: `ON CONFLICT (mmsi, ts) DO NOTHING` (a mesma posição nunca entra duas vezes);
- última posição: só substitui se a nova for mais recente (uma mensagem atrasada não "volta" o navio).

Um lote inteiro é gravado numa **transação**: ou entra tudo ou nada.

### Commit manual do offset (`service.py`)

O consumidor só avisa o Kafka "li até aqui" **depois** de gravar no banco e publicar os eventos derivados. **Por quê:** se o processo morrer no meio, o Kafka reenvia o lote; combinado com a gravação idempotente, nada se perde e nada duplica.

### Eventos derivados (`vessel.position.v1`, `vessel.static.v1`)

O processor republica o dado já limpo em tópicos novos. **Por quê:** quem vem depois (o motor de alertas, o broadcast para o mapa) não precisa repetir a limpeza nem entender o formato cru da AIS.

### Retentativa e DLQ (`errors.py`, `retry.py`, ADR 0006)

Nem todo erro é igual:
- **banco fora do ar**: a mensagem está certa, então espera e tenta de novo, sem limite, e retoma sozinho;
- **erro pontual** (deadlock): 5 tentativas, depois DLQ;
- **mensagem inválida**: vai direto para a **DLQ** (*dead-letter queue*, "fila de cartas mortas"), um tópico onde ficam as mensagens rejeitadas com os motivos nos headers. **Por quê:** uma mensagem ruim nunca pode travar as boas, e também não pode ser jogada fora, porque pode ser corrigida e reprocessada.

`make reprocess-dlq` republica as mensagens da DLQ (opcionalmente só de um tipo de erro) no tópico original. Como tudo é idempotente, rodar duas vezes é seguro.

### Análise de desempenho (`docs/perf/consultas.md`)

Rodei `EXPLAIN ANALYZE` com 2,6 milhões de posições, com e sem cada índice. **Por quê:** "tem índice" não prova nada; o plano de execução prova. A medição achou um índice que a especificação pedia mas que não servia (redundante, 45 MB por dia) e um índice BRIN que lia a partição inteira logo após a carga. Os dois foram corrigidos (migração `0002`).

### Testes do M2

- **Unitários** (sem Docker): normalização, e o laço do processor com consumidor, banco e produtor falsos.
- **Integração** (com Docker): o SQL real contra um PostGIS de verdade, com as migrações reais.
- **Ponta a ponta** (Kafka e PostGIS reais): tráfego do simulador até o banco; **processo morto no meio** do fluxo; mensagem venenosa → DLQ → correção → reprocessamento; **banco derrubado** de verdade (um proxy TCP é desligado e religado).
- **Bugs que os testes acharam:** o `tenacity` não aguarda um `lambda` que devolve corrotina (a gravação nunca executaria, sem erro algum); `any()` não consome gerador assíncrono; e o `consumer.partitions_for_topic()` devolve vazio para um tópico não assinado, o que faria o `reprocess-dlq` responder "nada a reprocessar" sem avisar.

---

## M3 — API

### O que é a API e por que existe

O navegador não fala com o Kafka nem com o banco. A API é o **único ponto de entrada**: confere quem você é, decide o que você pode fazer e entrega os dados já no formato que o mapa precisa. Isso também protege o banco: ninguém consegue pedir "todas as posições de todos os navios dos últimos 10 anos".

### Login e perfis (`security.py`, ADR 0007)

- **Senha**: guardada com *argon2* (um hash lento de propósito, para dificultar adivinhar senhas se o banco vazar).
- **Token JWT**: depois do login, a API entrega um token assinado que vale 8 h (um turno). Cada requisição manda o token e a API só confere a assinatura, sem consultar o banco.
- **Perfis**: `viewer` só vê; `operator` também reconhece alertas; `admin` também edita zonas. **Quem garante é a API**: se alguém burlar a tela e chamar a rota direto, recebe 403. Há um teste que tenta cada rota com cada perfil.
- **Limite de tentativas**: 10 por minuto por IP, contra quem tenta adivinhar senha.

### Erros no formato `problem+json`

Todo erro tem o mesmo formato (RFC 9457): `title`, `status`, `detail` e um `correlation_id`. **Por quê:** o front trata todos os erros do mesmo jeito, e o `correlation_id` (também no cabeçalho `X-Correlation-ID`) liga a mensagem que o usuário viu à linha do log do servidor. Erros inesperados nunca vazam detalhe interno.

### Rotas

- `/vessels?bbox=`: o **primeiro carregamento do mapa** (última posição de cada navio na área visível, vinda da tabela pequena `vessel_last_position`).
- `/vessels/search`, `/vessels/{mmsi}`: busca por nome, MMSI ou IMO e o painel do navio.
- `/vessels/{mmsi}/track` e `/playback`: rastro e "voltar a fita", com limites (24 h e 2 h) e teto de linhas.
- `/zones` (GeoJSON): as áreas desenhadas no mapa; só `admin` altera. Polígono que se cruza é recusado pelo PostGIS.
- `/alerts`: lista com paginação por cursor (estável mesmo com alertas novos chegando) e reconhecimento. O motor que **cria** alertas é o M5, então por enquanto a lista vem vazia.
- `/stats`: os números do cabeçalho do console.
- `/health` (o processo está vivo) e `/ready` (o banco responde): separados de propósito, para uma queda do banco não fazer o orquestrador reiniciar uma API saudável.

### WebSocket ao vivo (`live.py`, `kafka_feed.py`)

É a peça mais importante para o desempenho. O AIS pode mandar 10 mensagens por segundo de um navio; o navegador só precisa de 1 quadro por segundo. Então:

1. a API consome `vessel.position.v1` e guarda **só a última posição de cada navio**;
2. a cada segundo, monta **um quadro por cliente**, só com os navios da área que aquele cliente está olhando (ele avisa a área com `subscribe`);
3. cada cliente tem uma "caixa de correio" de um lugar só: se ele está lento, o quadro novo **substitui** o que ele não leu. Um cliente lento pula quadros e não atrasa os outros nem enche a memória.

Nomes e tamanhos (`vessel.static.v1`) são enviados uma vez por navio, antes das posições. Se o Kafka cair, a API continua respondendo o REST e reconecta sozinha.

### Seeds (`make seed`)

Cria os três usuários de teste (senha `harbor-dev`, só para desenvolvimento) e as zonas de Santos. As zonas foram desenhadas sobre as rotas reais do simulador: o canal de acesso (limite de 10 nós), o fundeadouro, uma área restrita e os limites do porto. No M5, o navio `SIM-SPEEDER` vai passar de 10 nós dentro do canal para disparar o alerta.

### Contrato OpenAPI (`packages/contracts/openapi.json`)

`make openapi` gera o contrato da API a partir do código. O front vai gerar os tipos TypeScript dele, e um teste falha se o arquivo commitado ficar diferente do código. **Por quê:** o formato do que a API devolve nunca fica fora de sincronia com o que o front espera.

### Testes do M3

- Integração com **PostGIS real**: login, cada rota, a matriz perfil × rota, limites, paginação por cursor, zonas inválidas, CORS, `ready` com banco fora.
- WebSocket com o cliente de teste do Starlette: token inválido, `subscribe`, uma mensagem ruim não derruba a conexão, dois clientes independentes.
- Hub (sem I/O): só a posição mais nova por navio, filtro por área, cliente lento, estático enviado uma vez e que sobrevive a um quadro descartado.
- Feed com **Kafka real**, e a API subindo com o Kafka fora do ar.
- Segurança: o ataque `alg: none`, token expirado, adulterado, de outro segredo e com perfil desconhecido.

---

## M4 — O mapa (front-end)

### O que você vê e de onde vem cada coisa

- **Tela de login** → `POST /auth/login`. As três contas de demonstração aparecem na própria tela (um clique preenche e-mail e senha), para quem abrir o projeto no portfólio entrar sem procurar documentação.
- **Mapa escuro** (MapLibre) com o estilo CARTO *dark matter*, mais a camada de **marcas náuticas** do OpenSeaMap (boias, faróis, canais) por cima. Nenhum dos dois pede chave de acesso.
- **Navios** (deck.gl): setas coloridas por tipo e giradas pelo rumo; navio parado vira um ponto. Zoom 13 ou mais mostra os nomes.
- **Zonas**: o canal de acesso, o fundeadouro, a área restrita e os limites do porto, desenhados de `GET /zones`.
- **Cabeçalho**: navios ativos, mensagens por segundo e alertas abertos (de `GET /stats`, a cada 5 s), relógio em UTC e o estado da conexão ao vivo.
- **Barra lateral**: busca por nome/MMSI/IMO (tecla `/`), filtro por tipo de navio e liga/desliga das camadas.
- **Painel do navio** (clique no navio): posição em graus e minutos decimais (`23°58.874'S 046°18.007'W`, o padrão da navegação), velocidade em nós, rumo, e os dados do cadastro. O rastro da última hora aparece no mapa.

### Por que o mapa não trava (a regra mais importante)

Se cada mensagem do WebSocket virasse um `setState`, o React tentaria re-renderizar tudo centenas de vezes por segundo. Por isso:

1. As posições ficam num `Map` comum **fora do React** (`vesselStore.ts`). O WebSocket só escreve nele.
2. **Um laço** (`requestAnimationFrame`) lê o `Map`, monta a lista de navios a desenhar e entrega ao deck.gl, que desenha na placa de vídeo.
3. O React só cuida de painéis e botões, e relê o navio selecionado no máximo 1 vez por segundo.

Resultado medido: 105 a 113 FPS na página com 300, 2.000 ou 5.000 navios (`docs/perf/frontend.md`).

### Movimento suave (dead reckoning)

O servidor manda uma posição por segundo. Entre duas, o navio é desenhado onde **deveria estar** pela velocidade e pelo rumo (`deadReckoning.ts`). Para não enganar o operador: no máximo 30 s de extrapolação (navio que parou de transmitir fica parado) e navio com menos de 0,5 nó não se mexe (o AIS oscila um pouco mesmo no cais).

### Login e sessão

O token vem do login, fica em memória e numa cópia no `localStorage`. Se a API responder 401 ou o WebSocket fechar com o código 4401 (token vencido), o app limpa a sessão e volta ao login. Os botões por perfil (por exemplo "reconhecer alerta", no M5) só aparecem para quem pode, mas **quem barra de verdade é a API**.

### Como o front fala com a API em desenvolvimento

O Vite encaminha `/api/*` e `/ws/*` para `localhost:8000`. O navegador só conhece uma origem, então não há CORS em desenvolvimento e o WebSocket usa o mesmo endereço da página.

### Tipos gerados do contrato

`pnpm --dir apps/web run types` gera `src/shared/types/api.d.ts` a partir de `packages/contracts/openapi.json`. Mudou a API → `make openapi` → o TypeScript acusa o que quebrou no front.

### Testes do M4 (44)

- `format`: coordenadas em graus/minutos (inclusive o caso de 60 minutos que não pode aparecer), nós, milhas náuticas, UTC.
- `deadReckoning`: norte/leste/sul/oeste, limite de 30 s, navio parado, cruzamento da linha de data.
- `vesselStore`: mensagem antiga não sobrescreve a nova, reenvio igual é inofensivo, nome do cadastro sobrevive às posições, rajada de 5.000 navios em menos de 200 ms.
- Camadas: seta vs. ponto, rotação, filtros de tipo e de parados.
- Painel do navio e login: mensagens de erro claras (senha errada, limite de tentativas, servidor fora do ar), sessão gravada.

### O que ainda falta no front

O GIF do mapa (entra com os alertas, no M5), o painel de alertas, o playback, o desenho de zonas pelo admin, Storybook e Playwright.
