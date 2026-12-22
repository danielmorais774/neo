# Diário da F0 do bot conversacional

9 de dezembro de 2026. A bancada mediu fechamento e STT, comparou dois modelos em sombra, reproduziu PCM no player nativo e mediu a prévia do `#geral`. O aceite acústico, a escolha do modelo e os limites do piloto seguem pendentes. [Plano](bot-conversacional-neo-plan.md)

## Fechamento e transcrição

Replay em tempo real no Mac arm64, com Voice temporário em loopback, Silero, Smart Turn v3.2 CPU quando indicado e Parakeet em lote via OpenRouter. Correção contextual desligada. Cada perfil recebeu silêncio digital, uma ocorrência de “Não confirme o pedido” e duas ocorrências separadas por dois segundos. O fim de referência foi o fim do recorte do WAV sintético, aproximado do último fonema.

| Perfil | STTs úteis / falas | Recorte → fechamento p50 / p95 | STT útil p50 / p95 | Recorte → final útil p50 / p95 |
|---|---:|---:|---:|---:|
| Configuração local corrente | 2/3 | 658 / 677 ms | 894 / 953 ms | 1.556 / 1.633 ms |
| Silêncio 800 ms | 2/3 | 657 / 680 ms | 872 / 914 ms | 1.558 / 1.576 ms |
| Smart Turn 350 ms | 3/3 | 270 / 283 ms | 887 / 1.818 ms | 1.177 / 2.096 ms |
| Smart Turn 400 ms | 3/3 | 320 / 342 ms | 1.000 / 1.196 ms | 1.349 / 1.516 ms |
| Smart Turn 500 ms | 3/3 | 422 / 436 ms | 995 / 1.028 ms | 1.425 / 1.441 ms |

O silêncio digital gerou zero turnos nos cinco perfis. Os 13 finais úteis preservaram “não” e a última palavra. Houve dois timeouts de STT de aproximadamente 30 s, um na configuração corrente e um no perfil de silêncio fixo. As durações de fechamento incluem esses turnos. Os 13 recibos úteis somaram cerca de US$ 0,00063 em STT. Com duas ou três observações por célula, o p95 representa o maior valor observado e os tempos servem à comparação em bancada.

Uma segunda amostra separou “Eu queria saber” e “se o prazo inclui o frete” por 450 ms de silêncio inserido entre os segmentos sintéticos. As duas variantes de 800 ms preservaram a frase como um turno. Os três perfis Smart Turn fecharam antes do fim e geraram dois finais de STT. O perfil de 800 ms segue como referência para o teste com voz humana. O SHA-256 do WAV com a pausa é `bcaddb89e310fe53b11e84005ac934019844343238f18ecc7eab99f5029b0dd1`.

O Parakeet do celular respondeu ao replay direto. As primeiras três execuções de cada par mediram o mesmo WAV em lote e em quadros de 20 ms. O lote abre a conexão depois de reunir o WAV. O incremental abre a conexão antes do envio, recebe parciais e fecha quando chega o mesmo marcador `end`. Os tempos de final começam quando o WAV em lote está pronto ou quando o cliente incremental envia `end`. O motor recebeu a fala inteira nos dois modos, com o fechamento acústico fora desse teste.

| WAV | Lote, final p50 / p95 | Incremental, final p50 / p95 | Incremental, primeira parcial p50 / p95 desde o início do envio |
|---|---:|---:|---:|
| Negação | 573 / 1.399 ms | 341 / 343 ms | 1.276 / 1.283 ms |
| Pausa interna de 450 ms | 576 / 597 ms | 959 / 1.010 ms | 1.256 / 1.270 ms |

A frase com pausa saiu inteira nos dois modos. Uma repetição com texto visível confirmou a mesma inserção de “o” na frase de negação nos dois modos e preservou “não” e “pedido”. O ganho no trecho curto e a perda no trecho longo sustentam manter o lote como referência enquanto se amplia a amostra.

### Qwen3-ASR no PC gamer

Após ligar o PC, a bancada encontrou o Windows na LAN atual. O launcher instalado iniciou o Qwen3-ASR 1.7B em `192.168.0.185:5014`. O health confirmou a RTX 5070 Ti e a primeira transcrição autenticada respondeu em HTTP 200 com 437 ms de inferência. O Voice de ensaio ficou em loopback no Mac, usou STT local com o motor autenticado e ficou com a reserva de nuvem desligada. O Voice da VPS continuava apontando para o endereço ZeroTier na porta `5005`, que retornou timeout no início da rodada. O apontamento do Desktop e o da VPS permaneceram fora do ensaio.

O replay alterna a ordem dos perfis entre casos e repetições. A opção `--without-partials` desativa a legenda parcial na conexão de bancada para medir se os pedidos de transcrição dos prefixos competem com a transcrição final.

Na rodada sintética, o Qwen produziu quatro finais nos quatro turnos esperados com 800 ms. O silêncio digital ficou sem turnos nos cinco perfis. As três variantes Smart Turn dividiram a frase com pausa interna de 450 ms também com o Qwen. O tempo de fim do áudio até final útil caiu nas variantes curtas, mas a divisão mantém 800 ms como referência para a bancada.

| Perfil, STT Qwen na LAN | Finais com texto / esperados | Falas divididas | Áudio → final útil p50 / p95 |
|---|---:|---:|---:|
| Silêncio 800 ms | 4/4 | 0 | 1.050 / 1.311 ms |
| Smart Turn 350 ms | 5/4 | 1 | 578 / 689 ms |
| Smart Turn 400 ms | 5/4 | 1 | 620 / 712 ms |
| Smart Turn 500 ms | 5/4 | 1 | 697 / 940 ms |

Os tempos incluem finais após o ponto marcado. O fragmento que fechou antes do fim da fala conta na divisão e tem sua latência fora dos percentis de final útil.

O lote de voz humana usou as gravações de leitura `pt_br_0002`, `pt_br_0003`, `pt_br_0018` e `pt_br_0034` do conjunto de teste FLEURS, na variante distribuída pela Fluid Inference. Os WAVs foram convertidos para PCM mono a 16 kHz. O início e o fim são aproximações por energia em janelas de 20 ms, com uma janela de folga. A gravação `pt_br_0003` gerou um único final com 800 ms e três ou quatro finais com os perfis Smart Turn. Cada perfil descartou um segmento curto de 0,06 s em `pt_br_0002` antes de transcrever a fala. [FLEURS original, CC BY 4.0](https://huggingface.co/datasets/google/fleurs) · [Arquivos usados, revisão 3f2d499](https://huggingface.co/datasets/FluidInference/fleurs-full/tree/3f2d499/pt_br)

| Perfil, voz humana e Qwen | Finais com texto / esperados | Leituras divididas | Áudio → final útil p50 / p95 |
|---|---:|---:|---:|
| Silêncio 800 ms | 4/4 | 0 | 1.657 / 1.741 ms |
| Smart Turn 350 ms | 7/4 | 1 | 1.083 / 1.243 ms |
| Smart Turn 400 ms | 7/4 | 1 | 1.565 / 2.000 ms |
| Smart Turn 500 ms | 6/4 | 1 | 1.190 / 1.548 ms |

A referência de fim em `pt_br_0003` ficou depois dos fechamentos dos cinco perfis, inclusive nos dois finais únicos de 800 ms que preservaram a última palavra. A tabela de latência usa as outras três gravações por perfil. As quatro gravações testam leitura humana em replay digital. A bateria acústica do Mac e diálogos espontâneos continuam pendentes.

Na transcrição bruta dos quatro WAVs inteiros, o JiWER contou quatro substituições e uma inserção em 54 palavras, com WER de 9,3%. Esse ensaio enviou os arquivos diretamente ao Qwen sem VAD nem corretor. [JiWER](https://github.com/jitsi/jiwer)

Com o perfil de 800 ms, a fala sintética com negação levou 1.015 ms até o final com três parciais. As duas repetições sem parciais deram 925 e 934 ms. A fala com pausa levou 1.311 ms com seis parciais e 1.085 e 1.091 ms nas duas repetições sem parciais. Os pares preservaram a última palavra. A amostra mede o custo da legenda no Qwen local e mantém a escolha do perfil de legenda em aberto.

## Player nativo

O benchmark compilou o mesmo `VoiceController` da notch e fez oito reproduções a frio pelo alto-falante padrão do Mac. Cada conexão local recebeu a mesma faixa PCM com 100 ms de silêncio prefixado. O ponto de chegada foi o primeiro frame acima do limiar digital no mixer do AVAudioEngine, com timestamp do relógio de áudio do Mac.

| Percurso até o player | n | Pedido → PCM p50 / p95 | PCM → renderização p50 / p95 | Pedido → renderização p50 / p95 |
|---|---:|---:|---:|---:|
| PCM de fixture em loopback | 8 | 126 / 179 ms | 143 / 144 ms | 270 / 323 ms |
| Voice na VPS por túnel SSH, fallback Kokoro | 6 | 2.591 / 10.563 ms | 128 / 130 ms | 2.721 / 10.690 ms |

O Coqui estava indisponível e os seis envios pela VPS registraram `source=kokoro`. Entre o início da síntese e o primeiro bloco, o Voice informou 1.678 / 9.612 ms p50 / p95 nessa rota. O p95 inclui a primeira chamada. O ensaio mede o transporte e a fila da síntese disponível até a renderização digital. A saída física, o eco e a interrupção precisam de captura acústica. A comparação com ElevenLabs depende da configuração do provedor no Voice de teste.

## Intenção em texto

Oito casos sintéticos, uma chamada para cada caso por modelo e condição. A primeira linha precisava terminar em quebra de linha e passar pela validação dos quatro campos. Acerto exige a decisão inteira esperada para o caso. As chamadas fixaram o provedor e pediram raciocínio desligado. Custos vieram dos recibos de uso. [Endpoints Gemini](https://openrouter.ai/api/v1/models/google/gemini-3.1-flash-lite/endpoints) · [Endpoint Qwen](https://openrouter.ai/api/v1/models/qwen/qwen3.5-flash-02-23/endpoints)

| Modelo | Entrada | Válidos | Acertos | Cabeçalho válido p50 / p95 | Custo reportado |
|---|---|---:|---:|---:|---:|
| Gemini 3.1 Flash-Lite | Contexto | 3/8 | 3/8 | 1.061 / 1.859 ms | US$ 0,00094 em 8 chamadas |
| Gemini 3.1 Flash-Lite | Fala isolada | 2/8 | 1/8 | 914 / 1.623 ms | US$ 0,00086 em 8 chamadas |
| Qwen3.5 Flash | Contexto | 4/8 | 1/8 | 1.293 / 1.324 ms | US$ 0,00019 em 7 chamadas |
| Qwen3.5 Flash | Fala isolada | 4/8 | 1/8 | 1.181 / 1.460 ms | US$ 0,00017 em 7 chamadas |

A segunda rodada reproduziu as contagens de acerto e cabeçalho válido. Faltou a quebra de linha em 11 das 16 chamadas do Gemini e em 6 das 16 do Qwen. O Qwen teve mais duas rejeições de formato ou alvo. A escolha do modelo segue em aberto. Para o aceite, acrescente diálogos reservados e meça citações, negações, correções, alvos concorrentes e resultados vencidos conforme a seção 4.1.

Uma rodada experimental pediu um ponto descartável na segunda linha das rotas `silent` e `delegate`, mantendo a quebra de linha obrigatória. Com contexto, o Gemini passou a 8/8 cabeçalhos válidos e 6/8 decisões corretas, com 1.023 / 2.240 ms p50 / p95 até o cabeçalho. O Qwen chegou a 6/8 válidos e 3/8 corretos, com 1.251 / 2.662 ms. O marcador está disponível na bancada para repetição. A escolha do formato e do modelo ainda depende de diálogos inéditos e da medição ponta a ponta.

A bateria seguinte usou 16 falas sintéticas inéditas, incluindo pares com a mesma fala, tarefa em foco ou ambígua, autocorreção, citação e pergunta lateral. Cada variante usou o marcador. Na coluna estruturada, áudio, pergunta e tarefas entram como campos explícitos e as instruções orientam seu uso.

| Modelo e contexto | Cabeçalhos válidos | Acertos integrais | Alterações indevidas | Alterações esperadas omitidas | Cabeçalho p50 / p95 |
|---|---:|---:|---:|---:|---:|
| Gemini, prosa | 15/16 | 11/16 | 0 | 2 | 1.054 / 1.350 ms |
| Gemini, estruturado | 15/16 | 12/16 | 0 | 1 | 1.036 / 4.114 ms |
| Qwen, prosa | 15/16 | 8/16 | 0 | 3 | 1.385 / 2.037 ms |
| Qwen, estruturado | 15/16 | 9/16 | 1 | 2 | 1.488 / 1.736 ms |

O Qwen estruturado escolheu sozinho uma de duas tarefas sem foco. O Gemini estruturado omitiu a revisão solicitada por uma mudança de critério sem verbo de comando. As decisões ficaram em sombra. Os recibos disponíveis cobriram 60 das 64 chamadas e somaram US$ 0,00554.

## Decisões e evidência pendente

| Decisão | Estado da F0 | Medição necessária |
|---|---|---|
| D1 · Notch | Renderização digital medida pelo player Swift com a saída padrão do Mac. | Repetir com fone e Bluetooth e capturar a saída física. Trocar o foco durante TTS e medir interrupção. |
| D2 · LAN / VPS | O Voice de bancada no Mac alcançou o Qwen no PC gamer pela LAN atual. Dez GETs de saúde do Voice na VPS por túnel SSH deram 692 / 763 ms p50 / p95 e o primeiro acesso ao Voice LAN padrão ficou em timeout. | Comparar as topologias de implantação usando conversa, memória e trabalho com a frequência observada de cada rota. |
| D3 · WebSocket / LiveKit | WebSocket usado no replay. | Usar o mesmo corpus com LiveKit e comparar reação local, interrupções e custo. O modo adaptativo usa inferência do LiveKit Cloud e requer credenciais do projeto. [Documentação do LiveKit](https://docs.livekit.io/agents/logic/turns/adaptive-interruption-handling/) |
| D4 · Fim de turno | A referência de 800 ms preservou um final por fala no replay sintético e nas leituras públicas. Lote e incremental medidos no motor do celular. | Rodar diálogo espontâneo com voz natural. Comparar cauda, retomada de fala e eco acústico. |
| D5 · Voz pessoal | Entrega e aceite próprios, coordenados com o plano de locutor. | Medir a atribuição antes de expor o modo pessoal. [Plano de locutor](speaker-recognition-plan.md) |
| D6 · Origem no Core | O Mac mediu 180 / 189 ms p50 / p95 no health e 264 / 326 ms na prévia autenticada do `#geral`, com dez chamadas por rota e juiz desligado. | Aferir o vínculo do turno e o caminho com memória quando o contrato do bot existir. A prévia do roteador mede uma chamada autenticada sem gravação da mensagem. |
| D7 · Trabalho no Mac | A referência para execução é o stream do desktop. | Medir despacho e recibo persistido quando o contrato do piloto existir e repetir com a superfície fechada. |

### Orçamento parcial

| Trecho | Evidência disponível | Responsável pela medição restante |
|---|---|---|
| Último fonema → fechamento | 657 / 680 ms no silêncio de 800 ms, três fechamentos no replay. O fim do WAV recortado aproxima o último fonema. | Voice, com frases naturais marcadas no Mac. |
| Fechamento → transcrição | 872 / 914 ms nos dois finais úteis do perfil de silêncio de 800 ms. O comparador incremental mediu a latência após `end` no motor do celular. | Voice, com correção ligada e desligada. |
| Final → contexto | 264 / 326 ms em dez prévias autenticadas do `#geral`. | Core, para vincular a origem e consultar as fontes no contrato do bot. |
| Contexto → decisão | 1.036 / 4.114 ms no Gemini com contexto estruturado, em 15 cabeçalhos válidos. | Bot, com a bateria reservada e o contexto do Core. |
| Frase → primeiro som | 2.721 / 10.690 ms do pedido ao primeiro frame digital via VPS/Kokoro em seis chamadas. | Voice e Desktop, com ElevenLabs e captura da saída física. |
| Delegação → recibo | O recibo persistido entra na F2a. | Core e Desktop, com execução local, desconexão e reconexão. |
| Sobreposição → silêncio efetivo | A referência experimental segue em 200 ms p95. | Desktop, com captura acústica e a comparação de transporte. |

Use traces correlacionados de turnos completos para calcular a soma dos tetos, a folga e o p95 ponta a ponta. Os números parciais vieram de ensaios independentes. O teto por hora e dia depende da tarifa efetiva e da carga observada no percurso eleito.

## Reprodução

Inicie uma instância de teste do Voice com `NEO_VOICE_BENCH=1` e o modelo ONNX da imagem do Voice ou o mesmo arquivo local. A bancada aceita loopback sem chave em uma instância sem `NEO_STT_APIKEY`. Com a chave configurada, o script a lê do ambiente e a envia no cabeçalho `X-API-Key`. Use o motor de STT desejado na instância e confirme a rota e o hash no primeiro evento. Os valores comparados vêm de `bot_conversacional.f0`. [Configuração](../config/neo.toml) · [Instalação do Smart Turn](../../neo-voice/README.md#smart-turn-local)

O manifesto referencia WAVs PCM mono de 16 bits a 16 kHz. Marque início e fim de cada fala esperada em milissegundos a partir do WAV. Deixe `turns` vazio para silêncio, ruído ou eco puro. Use `required` para negações, nomes e demais termos que precisam sobreviver.

```json
[
  {"id":"silencio","scenario":"silencio-digital","wav":"silencio.wav","turns":[]},
  {"id":"negacao","scenario":"fala-sintetica","wav":"negacao.wav","turns":[
    {"start_ms":250,"end_ms":1987.7,"text":"Não confirme o pedido.","required":["não"]}
  ]}
]
```

```sh
python neo-voice/scripts/bench_live_turns.py /caminho/manifest.json \
  --url ws://127.0.0.1:5002/ws/panel --site mac-loopback --repeat 3 > replay.jsonl
python neo-voice/scripts/bench_live_turns.py /caminho/manifest.json \
  --url ws://127.0.0.1:5002/ws/panel --site mac-lan-qwen-asr --baseline-only --without-partials > qwen-final-only.jsonl
python neo-voice/scripts/bench_live_turns.py /caminho/manifest-falas-individuais.json \
  --phone-compare --site mac-parakeet-celular --repeat 3 > asr-compare.jsonl
python neo-core/scripts/bench_live_intent.py --env-file neo-core/.env > intent.jsonl
python neo-core/scripts/bench_live_intent.py --env-file neo-core/.env --terminal-marker > intent-marker.jsonl
python neo-core/scripts/bench_live_intent.py --env-file neo-core/.env --context-comparison > intent-context.jsonl
```

Na amostra inicial, `say -v Luciana` gerou a fala “Não confirme o pedido”. O FFmpeg converteu para PCM 16 kHz e aparou as bordas com `silenceremove=start_periods=1:start_duration=0.02:start_threshold=-45dB:stop_periods=1:stop_duration=0.20:stop_threshold=-45dB`. O arquivo de negação tem 250 ms de silêncio antes da fala. O arquivo de duas falas repete esse trecho após mais 2 s de silêncio. Os hashes SHA-256 da amostra foram `643f8a8dc8bd9c19225afffad2becfec5426180b3749cb208abdf1a6c8354efc` (silêncio), `a88b147cbf93ae79b8e06576c69420ded172f437bd9cdcfbc0a4698079507d6f` (negação) e `622494907e1cb04712448773579d6ca5d3619514d30cb6e3ceb16d6dacd6fec7` (duas falas). O hash do modelo ONNX carregado foi `2bb026316b14a660486a75b1733cd3fbab8c2fd0314dc9af7be49f8cca967e4f`.

Para medir o player isolado, compile o binário de bancada. A opção `--wav` usa um servidor de teste em loopback. A opção `--url` usa a rota TTS de uma instância do Voice, por exemplo através de um túnel local já aberto. O ganho padrão é 0,075 e a bancada usa o dispositivo de saída atual do Mac.

```sh
swiftc -D NEO_NOTCH_PLAYBACK_BENCH \
  neo-desktop-tauri/src-tauri/macos/NeoNotchHost.swift -o /tmp/NeoNotchPlaybackBench
python neo-voice/scripts/bench_live_playback.py /tmp/NeoNotchPlaybackBench \
  --wav /caminho/fala.wav --repeat 8 > native-playback.jsonl
python neo-voice/scripts/bench_live_playback.py /tmp/NeoNotchPlaybackBench \
  --url ws://127.0.0.1:5002 --backend coqui --repeat 6 > voice-playback.jsonl
```

Para medir o Live em uso normal, inicie o Desktop de desenvolvimento com `NEO_NOTCH_BENCH_TIMING=1`. Agrupe `notch_live_bench` pelo ID da transcrição e acompanhe `stt_final`, `tts_requested`, `tts_first_chunk_metadata`, `tts_first_pcm_queued`, `tts_first_render` e `tts_first_buffer_completed`. Use `render_uptime_ms` para o instante de renderização do primeiro frame e `mac_uptime_ms` para as etapas marcadas pelo código. Subtraia timestamps do mesmo Mac. Para medir o primeiro som útil e o silêncio efetivo após uma interrupção, alinhe entrada e saída de uma captura acústica no mesmo relógio.
