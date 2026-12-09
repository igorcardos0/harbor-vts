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

Hoje (fim do M2) existe até o banco: fonte → ingestor → Kafka → processor → PostgreSQL/PostGIS. A API (M3) e o mapa (M4) ainda não existem.

## Como ver funcionando hoje

```bash
make up                         # sobe Kafka, PostGIS e kafka-ui
make sim                        # tráfego simulado de Santos
make live                       # ou: tráfego REAL do Golfo da Finlândia
make migrate                    # cria as tabelas no banco
make processor                  # lê o Kafka e grava no banco (em outro terminal)
```

Para ver:
- http://localhost:8080 → Topics → `ais.raw.v1` (o que entra), `vessel.position.v1` (o que o processor limpou) e `ais.raw.v1.dlq` (o que foi rejeitado);
- o banco, com `docker exec -it harbor-postgres psql -U harbor -d harbor`, por exemplo `SELECT name, sog_kn, ts FROM vessels JOIN vessel_last_position USING (mmsi) LIMIT 10;`.

O mapa só chega no M4.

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
