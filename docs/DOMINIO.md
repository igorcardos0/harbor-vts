# Domínio marítimo — glossário e regras

## Glossário
| Termo | Significado |
|---|---|
| **VTS** | Vessel Traffic Service: serviço/centro que monitora e orienta o tráfego de navios em portos e canais. Regulado pela IMO e pelas recomendações da IALA. |
| **AIS** | Automatic Identification System: transponder VHF obrigatório em navios maiores, que transmite identificação, posição, velocidade e rumo. |
| **MMSI** | Maritime Mobile Service Identity: número de 9 dígitos que identifica o rádio do navio. É a **chave** do navio no AIS. Os 3 primeiros dígitos (MID) indicam o país (Brasil = 710). |
| **IMO number** | Número fixo do casco (7 dígitos). Não muda quando o navio troca de nome ou bandeira. |
| **Call sign** | Indicativo de chamada de rádio. |
| **SOG** | Speed Over Ground: velocidade sobre o fundo, em **nós** (1 nó = 1 NM/h = 0,514444 m/s). |
| **COG** | Course Over Ground: direção em que o navio está se movendo (0–359,9°). |
| **Heading** | Para onde a proa aponta. Pode diferir do COG por causa de corrente e vento. 511 = não disponível. |
| **NM** | Milha náutica = 1.852 m. |
| **Nav status** | Status de navegação: 0 = em movimento com máquina, 1 = fundeado, 5 = atracado, 15 = não definido, etc. |
| **Fundeadouro** | Área onde navios ficam ancorados esperando vaga no berço. |
| **Berço** | Local do cais onde o navio atraca. |
| **Canal de acesso** | Rota dragada até o porto, geralmente com limite de velocidade. |
| **CPA** | Closest Point of Approach: a **menor distância** que dois navios vão ter se mantiverem rumo e velocidade. |
| **TCPA** | Time to CPA: **quanto tempo falta** até essa menor distância. |
| **COLREGs** | Regulamento internacional para evitar colisões no mar. |
| **IALA / IHO** | IALA: sinalização náutica e VTS. IHO: cartas náuticas (padrões S-57, S-100). |
| **NORMAM** | Normas da Autoridade Marítima (Marinha do Brasil). |

## AIS na prática
Mensagens que importam (padrão ITU-R M.1371):
| Tipo | Nome | Conteúdo | Frequência típica |
|---|---|---|---|
| 1, 2, 3 | Position Report Classe A | posição, SOG, COG, heading, nav status | 2–10 s em movimento; 3 min fundeado |
| 5 | Static and Voyage Data | nome, IMO, call sign, tipo, dimensões, calado, destino, ETA | a cada 6 min |
| 18 | Position Report Classe B | posição de embarcações menores | 30 s |
| 24 | Static Data Classe B | nome e tipo de embarcações menores | 6 min |

Cuidados ao tratar os dados:
- **Lat 91 / lon 181** = posição indisponível → descarte.
- **SOG 102,3** = indisponível; **COG 360** = indisponível; **heading 511** = indisponível.
- Mensagens podem chegar **fora de ordem** e **duplicadas** (várias estações recebem o mesmo sinal). Por isso o consumidor precisa ser idempotente e respeitar o timestamp.
- Posições estáticas (tipo 5) e dinâmicas (1/2/3) chegam separadas. O navio é a junção das duas pelo MMSI.

### Fonte gratuita: AISStream.io
- WebSocket `wss://stream.aisstream.io/v0/stream`.
- Depois de conectar, envie uma assinatura (até 3 s depois) com `APIKey`, `BoundingBoxes` e, opcionalmente, `FilterMessageTypes` (`PositionReport`, `ShipStaticData`, `StandardClassBPositionReport`).
- Confira o formato exato na documentação oficial antes de implementar.

### Simulador (modo padrão)
Gera N navios (padrão 300, configurável até 5.000) com rotas entre pontos do porto (fundeadouro → canal → berço), velocidades realistas por tipo, ruído de GPS, mensagens tipo 5 a cada 6 min e **alguns cenários forçados**: dois navios em rota de colisão, um navio acima do limite no canal, um navio que perde o sinal. Precisa ser **determinístico com seed**, para os testes E2E.

## Regras de alerta
### Zona restrita
Dispara quando a posição atual está dentro do polígono (`ST_Contains`) e a anterior estava fora. A saída também gera evento (severidade info).

### Velocidade
Dispara quando SOG > `speed_limit_kn` da zona em que o navio está, por **2 leituras seguidas** (evita falso positivo por ruído).

### Risco de colisão (CPA/TCPA)
Para cada par de navios em movimento (SOG > 0,5 nó) a menos de 6 NM um do outro:

1. Projete as posições num plano local em metros (ENU centrado no porto, ou EPSG:31983, SIRGAS 2000 / UTM 23S, para Santos).
2. Converta SOG/COG em vetor de velocidade (m/s): `vx = sog·0,514444·sin(cog)`, `vy = sog·0,514444·cos(cog)`.
3. Posição relativa `dp = pB − pA` e velocidade relativa `dv = vB − vA`.
4. `tcpa = −(dp · dv) / |dv|²` (se `|dv| ≈ 0`, os navios estão paralelos: TCPA indefinido, sem alerta).
5. `cpa = |dp + dv · tcpa|`.
6. **Alerta** se `0 < tcpa ≤ 20 min` **e** `cpa ≤ 0,5 NM` (limiares configuráveis).
   - Severidade **alta** se `cpa ≤ 0,2 NM` e `tcpa ≤ 6 min`.

Para não comparar todo mundo com todo mundo (O(n²)), filtre os pares candidatos por proximidade com um índice espacial (grid de células ou consulta PostGIS `ST_DWithin`).

**Exceção — águas confinadas.** Dentro de canal, fundeadouro ou berço dois navios passam perto por obrigação (manobra, fila de atracação). Se os dois estão em zonas desses tipos, o CPA não gera alerta; velocidade e perda de sinal continuam valendo. Sem isso, um porto movimentado vira ruído constante.

### Perda de sinal
Navio com SOG > 1 nó cuja última posição tem mais de 3 min (Classe A) → alerta "AIS lost".

### Deduplicação de alertas
Um alerta aberto por `dedup_key` (ex.: `cpa:{mmsiA}:{mmsiB}` com os MMSIs em ordem crescente). Enquanto o alerta estiver aberto, as novas detecções só atualizam os dados dele; o alerta fecha sozinho quando a condição some por 2 min.
