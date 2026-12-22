# Busca rápida: leituras em paralelo e parada quando a fonte já responde

Plano de 10/12/2026. Caso de origem: `session-b8a91f73`, interação 2.

## 1. O caso

Pergunta: *"não tá exatamente chovendo agora, você acha que tem chance de chover mais tarde?"* (Bela Cruz, CE).
O turno levou **78,3s**, 75,1s deles no LLM, em **8 rodadas** de `ag/gemini-4-hydrogen-medium` (9router).
O mesmo assunto, uma pergunta antes, levou 12,6s em 2 rodadas.

| Rodada | Fim (UTC) | ≈ duração | O que pediu | Avaliação |
|---|---|---:|---|---|
| 1 | 19:11:25 | 6s | `get_weather` → só o tempo de agora | certo |
| 2 | 19:11:29 | 4s | `web_search` | justificado: a tool não tem previsão |
| 3 | 19:11:34 | 5s | `web_search` quase igual + `web_fetch` com URL montada (barrado) | já tinha o snippet da FUNCEME com a previsão da tarde |
| 4 | 19:11:40 | 6s | 3º `web_search` quase igual | repetição |
| 5 | 19:11:46 | 6s | `web_fetch` Agrolink + 4º `web_search` ("sem resultado novo") | metade útil |
| 6 | 19:12:04 | 18s | render da Agrolink 7,1s + LLM ~11s; pede a página "agora" do Climatempo | página errada para "mais tarde" |
| 7 | 19:12:18 | 14s | `web_fetch` da previsão do Climatempo | a leitura certa, tarde |
| 8 | 19:12:35 | 15s | resposta final (816 caracteres) | — |

Os horários vêm do header `date` das respostas do 9router no `app.log`. **O diário da sessão não registra a hora de cada rodada nem a duração de cada tool**, e isso entra na F0.

A resposta final ainda trouxe fato sem fonte ("dezembro aí tem bastante nebulosidade"; a Open-Meteo chamada de "sensor") e uma conclusão ("chance baixa") que contradiz a própria tabela (50% numa das fontes).

## 2. O mecanismo (a classe, não o caso)

1. **Tool de domínio que só cobre parte do domínio.** `get_weather` pede só `current` à Open-Meteo ([executor.py:79](../modules/weather/executor.py)). Pergunta sobre "mais tarde" ou "amanhã" cai na web. Onde mais morde: qualquer tool de leitura seguida de `web_search` sobre o mesmo assunto no mesmo turno. A F0 mede isso.
2. **Uma leitura por rodada, e as tools da rodada rodam em fila.** O laço do cérebro ([ai_service.py](../modules/desktop/ai_service.py), `for _pos_tc, tc in enumerate(tool_calls)` → `await tool_executor.execute_tool_call(tc)`) executa as chamadas do mesmo lote uma depois da outra. E o modelo raramente manda mais de uma. Cada leitura custa uma rodada inteira, com o prompt fixo (~15 mil tokens) reenviado.
3. **Ninguém decide que já basta.** Não existe, no código, a noção de "a pergunta já tem resposta nas fontes lidas". O modelo continua juntando fonte até se sentir seguro.
4. **O detector de repetição só pega o conjunto idêntico.** `_assinatura_dos_resultados` compara o conjunto exato de resultados. Buscas com consulta parecida e resultados quase iguais (rodadas 2, 3 e 4) passam como novas. E uma rodada com uma chamada nova e uma repetida (rodada 5) zera a contagem de `repeticoes_seguidas_max`.

### Quanto isso aparece (diários dos últimos 30 dias, só leitura, só agregados)

- 146 turnos usaram `web_search`/`web_fetch`. Tempo total: mediana **18,6s**, p75 **39,8s**, p90 **89,7s**.
- 32 turnos com ≥3 `web_search`, 25 com ≥4, 16 com ≥6.
- 24 turnos com aviso de repetição ("Busca sem resultado novo" ou chamada repetida).
- Os mais longos (100–800s) misturam tarefas compostas legítimas. A F0 separa pergunta pontual de tarefa antes de fechar a linha de base.

## 3. Desenho

Regra que guia: **o código decide quando parar; o modelo pequeno só interpreta o sentido; o código confere o que ele disse.** Mesmo padrão do bot conversacional (`mem_20261209_ap4e`) e de "decisão em código" (`mem_20261119_whfw`).

- **Previsão na tool de clima (F1).** Elimina a causa deste caso. A pergunta "vai chover mais tarde" se resolve em uma chamada.
- **Lote em paralelo (F2).** As chamadas de leitura do mesmo lote rodam juntas.
- **Busca que já lê (F3).** `web_search` aceita até 3 variações de consulta e lê as melhores páginas sozinha, em paralelo e com prazo. O que hoje são 6 rodadas (busca, busca, busca, leitura, leitura, leitura) vira 1.
- **Parada por suficiência (F4).** Depois de cada rodada que trouxe material novo, um juiz pequeno diz se as fontes já respondem e cita o trecho. O código confere o trecho literal no resultado e, se bater, a próxima rodada vai **sem tools**, com a ordem de responder só com aquelas fontes.
- **Rede de segurança determinística (F5).** Repetição por semelhança (sobreposição de URLs), contagem por chamada e não por rodada, e teto de buscas e leituras em turno de pergunta.

Fora deste plano: a pesquisa longa (`web_pesquisa`, `deep_research`), que tem orçamento próprio, e as buscas do Mac (`buscar_arquivos*`), que seguem o plano da busca local.

## 4. Constantes (`neo.toml`, lidas via `shared/ajustes.py`)

| Seção | Chave | Valor inicial | Para quê |
|---|---|---|---|
| `[clima]` | `previsao_horas` | 24 | horas de previsão por hora devolvidas |
| `[clima]` | `previsao_dias` | 3 | dias de previsão diária |
| `[cerebro]` | `paralelo_max` | 4 | chamadas do mesmo lote rodando juntas |
| `[cerebro]` | `paralelo_tools` | `["web_search","web_fetch","get_weather","search_pks","conversation_recall","get_user_location"]` | quem pode rodar em paralelo |
| `[web]` | `busca_consultas_max` | 3 | variações de consulta numa chamada |
| `[web]` | `busca_le_paginas` | 2 | páginas lidas por busca (geral e notícia; 0 desliga) |
| `[web]` | `busca_leitura_chars` | 2500 | texto por página lida |
| `[web]` | `busca_leitura_prazo_s` | 8 | prazo das leituras; o que não chegou volta só com o snippet |
| `[cerebro]` | `suficiencia` | `"sombra"` | `desligado` / `sombra` / `ligado` |
| `[cerebro]` | `suficiencia_provedor`, `suficiencia_modelo` | vazios = os do classificador | juiz pequeno |
| `[cerebro]` | `suficiencia_prazo_ms` | 2500 | estourou = segue sem parar |
| `[cerebro]` | `suficiencia_evidencia_chars` | 8000 (F4: era 6000) | fontes do pedido que vão ao juiz |
| `[cerebro]` | `suficiencia_fonte_chars` | 2500 | corte por fonte de texto da web |
| `[cerebro]` | `suficiencia_trecho_min_chars` | 6 | trecho mais curto não confere |
| `[cerebro]` | `suficiencia_saida_tokens` | 800 | teto da resposta do juiz |
| `[cerebro]` | `repeticao_sobreposicao` | 0.6 | fração de URLs já vistas para contar como repetida |
| `[cerebro]` | `repeticao_novos_min` | 2 | URLs novas para a busca contar como nova |
| `[cerebro]` | `pergunta_rodadas_web_max` | 4 | teto de rodadas com leitura da web em pergunta (F5: virou rodadas, ver §7) |

## F0 — Linha de base, régua e relógio por rodada

1. **Relógio no diário.** O `session-*.md` passa a registrar início, fim e ms de cada rodada do LLM e de cada tool (inclusive render e leituras internas da F3). Sem isso, toda medida depende do header HTTP no `app.log`.
2. **Script de medida** `scripts/medir_buscas_do_turno.py`. Roda por `docker exec` com leitura dos diários e devolve **só agregados** (nada de conversa copiado para a VPS nem para o Mac). Por turno: rodadas, buscas, leituras, repetidas, tempo total, tempo por rodada. Separa:
   - **pergunta pontual**: `speech_act=question`, `pede_arquivo=false`, `conjunto="nao"`, sem job;
   - **tarefa**: o resto.
   E lista as tools de leitura seguidas de `web_search` sobre o mesmo assunto no mesmo turno (a classe 1 da §2).
3. **Régua.** 20 perguntas. 12 pontuais tiradas do corpus dos turnos com ≥3 buscas (clima futuro, placar, preço, horário, notícia do dia) e 8 de controle, que precisam de várias fontes de verdade (comparativo, lista, "o que mudou entre X e Y"). Rubrica por resposta: responde a pergunta, cita fonte, zero fato sem fonte, não para cedo nos controles.
4. **Linha de base.** Régua rodada 2× pelo desktop (`/v1/input`), com a mediana e o p90 de tempo e rodadas guardados no plano.

Pronto quando: relógio no diário em prod, script versionado, régua e linha de base registradas aqui.

## F1 — Previsão no `get_weather`

1. A chamada à Open-Meteo passa a pedir, na mesma requisição:
   - `hourly=precipitation_probability,precipitation,weather_code,temperature_2m`;
   - `daily=precipitation_probability_max,precipitation_sum,temperature_2m_max,temperature_2m_min,weather_code`;
   - `forecast_hours` e `forecast_days` vindos do `neo.toml`.
2. O resultado ganha `proximas_horas`, resumido em blocos de 3 horas (máxima de chance de chuva, mm, condição), e `dias` (hoje, amanhã, depois), além de `fonte: "Open-Meteo (modelo de previsão)"`. O texto fica curto: o modelo não precisa da série hora a hora.
3. A descrição da tool diz que ela responde "vai chover mais tarde / amanhã / no fim de semana" e que é previsão de modelo numérico, não medição.
4. Testes com resposta da Open-Meteo gravada (sem rede).

Pronto quando: a pergunta deste caso, reenviada pelo desktop, responde em ≤2 rodadas e sem `web_search`.

## F2 — Chamadas de leitura do mesmo lote em paralelo

1. O laço de tools do cérebro é dividido em 3 passadas sobre o lote:
   - **checagem** (em fila, como hoje): repetida, atuação, liberação, upload já feito;
   - **execução**: as chamadas aprovadas cujo nome está em `paralelo_tools` e cujas classes de risco não incluem atuação (`risk.py`) rodam com `asyncio.gather` sob `Semaphore(paralelo_max)`. Atuação e tool do cliente continuam em fila e mantêm o comportamento de hoje (o que vem depois de uma atuação não roda);
   - **pós-processamento** na ordem original: `seen`, assinaturas, `validation_guard`, recibos e `result_lines` saem idênticos aos de hoje.
2. O `lote_de_chamadas()` já trata o lote como decidido antes de qualquer resultado. Rodar em paralelo não muda o que o portão vê. Teste específico: `web_fetch` barrado no meio de um lote paralelo continua barrado e não derruba os outros.
3. Seguranças que já existem e precisam continuar valendo: o lock do lxml em `fetch.py`, o semáforo do render e a degradação do backend. Rajada de busca já derrubou o ddgs (`fai_20261201_rggb`), então `web_search` em paralelo fica limitado pelo mesmo `buscas_em_paralelo` da pesquisa.
4. A bolha de progresso mostra o lote ("lendo 3 fontes") em vez de uma etiqueta por chamada.
5. O mesmo vale para o `AgentExecutor` do SERVER_TOOL e das skills, se a F0 mostrar lote com mais de uma leitura nesse caminho.

Pronto quando: os testes do laço passam sem mudança de saída, e um lote de 3 leituras leva o tempo da mais lenta, não a soma.

## F3 — `web_search` que já lê as páginas

1. Parâmetro novo `consultas` (lista, até `busca_consultas_max`), aceito junto do `query` atual. As consultas rodam em paralelo, e os resultados são fundidos por URL (fusão por posição recíproca) e devolvidos numa lista só.
2. Parâmetro `ler` (0 a 3, padrão `busca_le_paginas` em `general`/`news`, 0 em mídia). O executor lê as N primeiras URLs da lista fundida em paralelo, pelo mesmo caminho do `web_fetch` (render quando a página é casca de JS), cortando cada uma em `busca_leitura_chars`. O que não terminou em `busca_leitura_prazo_s` volta só com o snippet e a marca "não lida a tempo". O modelo pode pedir `web_fetch` dela depois, se precisar.
3. Quem escolhe as URLs lidas é o código, a partir do resultado da busca. Isso é procedência no portão, e não há risco de revelação: o modelo não montou a URL. As URLs entram como vistas no turno, como hoje.
4. A descrição da tool passa a dizer: mande as variações juntas em `consultas` e use o texto já lido antes de pedir `web_fetch`.
5. Custo a medir na régua: tokens por rodada sobem (2×2500 caracteres), e o número de rodadas cai. Conta que interessa: tokens do turno inteiro e tempo total.

Pronto quando: na régua, as perguntas pontuais caem para mediana ≤3 rodadas sem piorar a rubrica.

## F4 — Parar quando a fonte já responde

1. **Quando roda:** em turno de pergunta pontual (critério da F0), depois de cada rodada que trouxe resultado novo de tool de leitura (`paralelo_tools`), e só se ainda houver rodada pela frente.
2. **Juiz:** chamada curta ao `suficiencia_modelo`, com JSON por schema. Recebe a pergunta, a última resposta do Neo (para "mais tarde" saber de onde) e o material novo, com id por resultado e cortado em `suficiencia_evidencia_chars`. Devolve:
   `{"responde": "sim|parcial|nao", "evidencias": [{"fonte": "<id>", "trecho": "<literal>"}], "falta": "<o que ainda falta>"}`.
3. **Conferência em código:** `sim` só vale se cada `trecho` aparece literalmente (espaço normalizado) no resultado da `fonte` citada. Trecho que não bate vira `parcial`. Prazo estourado ou JSON inválido também: o turno segue como hoje.
4. **Efeito (modo `ligado`):** a próxima rodada vai **sem tools**, com uma nota de sistema: "As fontes X e Y já respondem: «trechos». Responda agora só com elas. Não acrescente fato que não esteja nelas; se divergirem, mostre a divergência sem escolher um lado sem motivo."
5. **Sombra primeiro:** em `sombra`, o diário registra "pararia na rodada N, com a fonte X". Na régua e em uma semana de uso, conta-se:
   - rodadas que teriam sido poupadas;
   - **paradas cedo demais**: a resposta real usou fato de uma fonte lida depois da parada;
   - custo e latência do juiz.
6. O juiz é o modelo pequeno interpretando sentido. Quem decide tirar as tools é o código, depois de conferir o trecho.

Pronto para ligar quando, na régua: ≥30% das rodadas das perguntas pontuais poupadas, 0 paradas cedo demais nos 8 controles, juiz com p95 ≤ `suficiencia_prazo_ms`.

## F5 — Rede de segurança: repetição por semelhança e teto da pergunta

1. **Repetição por semelhança** (`core/agent/repeticao.py`): uma busca cujo conjunto de URLs tem ≥ `repeticao_sobreposicao` de URLs já vistas no turno **e** traz menos de `repeticao_novos_min` URLs novas conta como "sem resultado novo". Hoje só o conjunto idêntico conta.
2. **Contagem por chamada:** rodada em que nada trouxe informação nova (repetidas, quase repetidas, erros, barradas) soma na sequência, mesmo que tenha mais de uma chamada. Hoje uma chamada nova no meio zera a conta.
3. **Teto da pergunta:** em turno de pergunta pontual, ao atingir `pergunta_buscas_max` buscas ou `pergunta_leituras_max` páginas lidas, a rodada seguinte vai sem tools, com a nota de responder com o que tem e dizer o que não achou. A troca de fonte (`trocas_de_fonte_max`) não reabre a web depois do teto.
4. O mesmo detector vale para o `AgentExecutor`, que tem detector de laço próprio (`AVISO_FIM_DO_LACO`).

Pronto quando: as rodadas 3, 4 e 5 deste caso, reproduzidas em teste com os resultados gravados, contam como repetidas.

## F6 — Ligar, E2E e comparação com a linha de base

1. F1, F2, F3 e F5 ligadas. F4 passa de `sombra` para `ligado` se cumpriu o critério.
2. Régua de novo 2× pelo desktop. Critérios de aceite:
   - esta pergunta do caso: ≤15s e ≤3 rodadas;
   - perguntas pontuais: mediana de tempo −40% e p90 −50% contra a F0;
   - rubrica igual ou melhor, 0 fato sem fonte a mais, 0 parada cedo nos controles.
3. Script da F0 rodado de novo depois de 7 dias de uso real: % de turnos com ≥4 buscas e p90 do tempo, contra os números da §2.

## 5. Ordem e dependências

- **F0** primeiro: sem o relógio por rodada, nenhuma fase prova ganho.
- **F1** e **F5** são independentes e baratas. Podem ir logo depois da F0.
- **F2** antes da **F3**: a F3 não depende dela (o paralelismo é interno da tool), mas a F2 deixa o laço pronto para os lotes que a F3 incentiva.
- **F4** por último, em sombra, porque é a única que pode piorar resposta (parar cedo).

## 6. Riscos

- **Parar cedo demais (F4).** Mitigado com trecho literal conferido em código, sombra e controles na régua.
- **Contexto maior por rodada (F3).** Medir tokens do turno inteiro, não por rodada.
- **Rajada de busca (F2/F3).** Teto `buscas_em_paralelo` e degradação por backend. A cota do Google CSE é finita: a régua usa poucas consultas.
- **Ordem dos efeitos no laço (F2).** O pós-processamento em ordem original existe para isso. Testes comparam a saída do laço antes e depois.

## 7. Andamento

### F0 (10/12, em prod, sem commit)

- **Relógio no diário:** `SessionFileLogger.log_relogio` e `log_relogio_da_rodada` escrevem `- ⏱ **rodada N** · início → fim · ms` depois de cada rodada do laço do cérebro (e da retentativa por resposta vazia) e `- ⏱ **tool X** …` depois de cada `execute_tool_call`. Rodada que levanta exceção não escreve linha. Fora do relógio por ora: o `AgentExecutor` do SERVER_TOOL/skills e a ida ao Mac.
- **Script:** `scripts/medir_buscas_do_turno.py` (só agregados; `SESSOES=` mede também turno sem web). Turno com "Erro LLM" ou sem resposta final fica fora das contas (`fora_por_erro_llm`).
- **Separação pergunta × tarefa é fraca:** o classificador marcou os 8 controles como `speech_act=question`, `conjunto="nao"`. No corpus, usar os números de "todos"; na régua, o rótulo P/C. A F5 (teto da pergunta) precisa de critério melhor antes de ligar.
- **Régua:** `docs/busca-rapida-regua.md`. Testes: `tests/test_relogio_do_diario.py`.
- **Linha de base:** ver a régua. O modelo do compositor mudou no meio (cota do `antigravity` acabou), então a base válida para comparar é a do `openai/gpt-6-luna`.

### F1 (10/12, em prod, sem commit)

- `get_weather` pede `hourly` (24 h, `forecast_hours`) e `daily` (7 dias) na mesma requisição. Devolve `proximas_horas` (blocos de 3 h com a pior condição e a chance máxima), `resto_de_hoje` (da série por hora: a chance diária de hoje inclui a manhã), `dias` com dia da semana, `horario_local` e `fonte_da_previsao`. Os campos de agora ficaram iguais. ~2,6 mil caracteres.
- `[clima]` no `neo.toml` (`previsao_horas`, `previsao_dias`, `bloco_horas`, `chance_alta`; 0 desliga). Testes: `tests/test_weather_previsao.py`.
- **E2E (gpt-6-luna):** P1/2 "e você acha que chove mais tarde lá?" 2 rodadas, 4,6 s, sem web, com horário e chance (base: 5 rodadas, 9,3 s, "não tenho a previsão"; no Gemini, 8 rodadas e 72 s). P2 "amanhã" e P3 "sábado" responderam com a previsão (base: P2 "não dá para confirmar", P3 **inventou** "tempo limpo no sábado" a partir do tempo de agora). Caso original (Bela Cruz, sem o 1º turno): 3 rodadas, 6 s, sem web.
- **Não resolvido pela F1:** C6 ("compara a previsão desta semana em Fortaleza e São Paulo") abriu `web_pesquisa` em vez de 2× `get_weather`, repetiu `job_status` 3× e disse que a pesquisa "parou" um segundo depois de abrir.
- Não medido no Gemini (sem cota no momento).

### F2 (10/12, em prod, sem commit)

- **Desenho:** em vez de reescrever o laço em 3 passadas, `core/agent/lote_paralelo.py` (`LeiturasAdiantadas`) adianta as leituras. Quando o laço chega numa chamada elegível que passou pelas checagens, as chamadas elegíveis **consecutivas** do lote começam juntas (`asyncio`, `Semaphore(paralelo_max)`; `web_search` também sob `min(paralelo_max, [pesquisa] buscas_em_paralelo)`). O laço segue chamada a chamada e só troca o `await execute_tool_call` pelo resultado adiantado, então checagens, `seen`, assinaturas, `validation_guard`, recibos e `result_lines` rodam na ordem de antes. A janela para na primeira chamada não elegível: o que vem depois de uma atuação continua sem rodar. Chamada que o laço daria como repetida não é adiantada. Sobra não consumida é cancelada ao sair do lote (`contextlib.closing`, no mesmo `with` do `lote_de_chamadas`).
- **Elegível:** nome em `paralelo_tools` e sem classe `atuacao` em `risk.py`. Além das 6 do plano, entraram `neo_dado_oficial`, `wm_read`, `output_query` e `zion_search`, as leituras puras que mais aparecem em lote no corpus.
- **Corpus (30 dias, só agregados):** das 3.472 rodadas com tool, 88% trazem uma chamada só e 138 (4%) trazem 2+ leituras. Sem pedir lote, a F2 quase não dispara. Por isso as descrições de `get_weather`, `web_fetch` e `web_search` passaram a dizer: chamadas independentes vão todas na mesma resposta, porque rodam ao mesmo tempo.
- **Diário:** evento "Leituras em paralelo" e a linha `⏱ lote de N leituras` (tempo de parede do lote), lida pelo `scripts/medir_buscas_do_turno.py` (`lotes_paralelos`). A bolha mostra "lendo N fontes".
- **Portão:** o lote chama o mesmo `tool_executor` do laço, que já passa pelo portão: dispensa registrada em `tests/authority/test_portao_em_todo_executor.py`. Uma diferença possível: com o lote paralelo, um `web_fetch` cuja URL só aparecesse no resultado de um `web_search` do mesmo lote agora é barrado (o modelo não podia ter visto a URL, então isso é o certo).
- **Testes:** `tests/test_lote_paralelo.py` (o lote de 3 leva o tempo da mais lenta; saída do laço idêntica à da fila com barrada e repetida no meio; janela para em não-leitura; atuação listada fica em fila; fila de buscas; sobra cancelada).
- **E2E (gpt-6-luna):** "vai chover amanhã em Fortaleza ou em São Paulo? compara as duas". Antes da linha nas descrições: 2 `get_weather` em rodadas separadas, 3 rodadas, 7,6 s. Depois: os dois no mesmo lote (início com 1 ms de diferença, lote 175 ms), 2 rodadas, 6,5 s.
- **Fora da F2:** o `AgentExecutor` (SERVER_TOOL/skills) continua em fila. O corpus não separa os dois caminhos, então isso fica para quando a régua mostrar lote nesse caminho.

### F3 (10/12, em prod, sem commit)

- **O que ficou:** `modules/web_search/leitura_na_busca.py`. `web_search` aceita `consultas` (até `busca_consultas_max`, junto da `query`), que rodam juntas e são fundidas por URL (posição recíproca, k=60). Em mídia vale uma consulta só, porque a conferência de formato e o "onde procurou" são de uma busca. `ler` (0–3; padrão `busca_le_paginas` em `general`/`news`, 0 no resto) lê as primeiras páginas pelo caminho do `web_fetch`, com o render. `search()`, que a pesquisa longa usa, não mudou.
- **Três ajustes depois da 1ª régua** (a versão do plano piorou o tempo):
  1. **prazo de 4 s** (era 8), saindo assim que as páginas pedidas chegam. Medida de 57 `web_fetch`: p50 1,3 s, p75 2,7 s, p90 4,1 s;
  2. **a leitura que falha rápido** (403 de anti-bot, página sem texto) **passa a vaga** ao próximo candidato (2 de reserva);
  3. **a leitura que estoura o prazo continua**, e o `web_fetch` na mesma URL espera essa leitura (`em_leitura`) em vez de ler de novo. No P10 da 1ª régua, o python.org levou 9 s duas vezes;
  4. **trecho pela consulta:** em página longa vai o começo (até 1/6 do limite) e os parágrafos com mais termos da consulta, com `[…]` no que foi pulado. No P7 os 2.500 primeiros caracteres eram apresentação, e a cotação vinha depois.
- **Teto inline:** o texto lido é cortado para o resultado inteiro ficar abaixo de `[tool_output] inline_max_chars` (12 mil). Acima disso, o modelo receberia só uma prévia guardada. O teto da tool passou de 20 s para 30 s (`WEB_SEARCH_TIMEOUT_S`), e o prazo da leitura é cortado para caber nele.
- **Procedência:** quem escolhe as URLs é o código, a partir do resultado, e cada uma é anotada como lida no turno (`note_page_read`).
- **Diário:** evento "Páginas lidas na busca" (lidas e não lidas, com o motivo), contado pelo script (`lidas_na_busca`, `nao_lidas_na_busca`).
- **Testes:** `tests/test_web_search_le_paginas.py` (16).
- **Régua (gpt-6-luna, 1 amostra por pergunta):** ver `busca-rapida-regua.md`. Nas 5 pontuais que passam pela web, a mediana do tempo caiu de 12,6 s para 6,9 s (P5, P8 e P10 em 2 rodadas). A cauda piorou: P7 e P11 com 12 rodadas e ~45 s. São os laços de reformulação que já existiam na base (7 e 10 rodadas), agora com cada busca também lendo páginas. **Critério da F3 não fechado:** a amostra é pequena e a cauda subiu. A F5 (repetição por semelhança de URLs) corta exatamente esses laços; a régua roda 2× depois dela.
- **Parada cedo (o risco da F4 aparecendo já aqui):** no P5 da 2ª régua as páginas lidas eram do jogo de **vôlei** do Sesc Flamengo, e o turno respondeu com elas em 2 rodadas. A base e a 1ª régua acharam o jogo de futebol. A resposta avisou que não achou o de futebol.

### Achados de passagem (10/12)

- Com 503 do provedor ("reset after 1m 43s"), o turno ficou ~4 min retentando antes do "Erro LLM" (régua C3/C4, 263 s e 233 s).
- Um turno sem resposta (C6 da 1ª rodada) não registrou "Erro LLM" no diário.
- "quanto tá o dólar e o euro hoje em reais?": 6 rodadas, 12,4 s. Achou o dólar no `neo_dado_oficial`, fez 1 `web_search` do euro e depois repetiu o `neo_dado_oficial` do dólar 3× (barrado como repetido). Respondeu "não tenho a cotação do euro". É a classe da F4/F5: a busca trouxe resultado e o modelo nem o usou nem parou.
- Na comparação Fortaleza × São Paulo, a primeira frase disse que São Paulo tinha "chance maior" e a tabela logo abaixo mostrava 92% contra 99%. É conclusão que contradiz a própria tabela, como no caso de origem (§1).
- C5 ("o que mudou nas regras do Pix em 2026?"), 1ª régua da F3: o modelo mandou `recency: "year"` e o erro devolvido dizia só "Erros de validação na tool 'web_search'". Ele repetiu e a guarda encerrou o turno com "a ferramenta recusou os dados". **Corrigido na origem** (`core/tools/validator.py`): a mensagem leva os erros, e o reteste se corrigiu na rodada seguinte. Teste: `tests/test_validador_mensagem.py`.
- No reteste do C5, "Pix" carregou sozinho a skill `financas` (palavra-chave), e a guarda anti-mentira leu "o MED 2.0 passou a rastrear o dinheiro" como ação financeira sem tool. Forçou uma rodada e a resposta final virou "não havia ação financeira a executar". Registrado no Zion.

### F5 (10/12, em prod, sem commit)

- **O que os diários mostraram antes de codar** (régua F3, gpt-6-luna):
  - **P7 (bitcoin), 10 buscas:** só a 9ª repetiu as URLs. As outras traziam o mesmo site em outra versão de idioma (`br.investing.com` e `www.investing.com`; `coingecko.com/pt-br/moedas/bitcoin` e `/en/coins/bitcoin`). A regra do plano, por URL, pegaria 1 de 10. Por **site**, pega 5 de 10 (buscas 2, 4, 5, 8 e 9), mas nunca 3 seguidas: sozinha, ela não corta este laço. Os preços estavam nos trechos desde a rodada 4 e divergiam entre si (60,9 mil, 61,1 mil, 47,2 mil dólares; R$ 360 mil). O modelo seguiu buscando para conciliar e respondeu com o valor destoante;
  - **P11 (iPhone 17):** o laço não era de busca. Foram 6 rodadas no mesmo anúncio da Amazon: dois `web_fetch` e quatro `output_query`, três delas vazias. Causa: o `grep` do `output_query` é regex na saída do sandbox e **literal** na saída do servidor (onde cai o `web_fetch` grande), e o modelo mandou `R\$|preço|parcel`;
  - **o classificador não separa pergunta de tarefa:** as 20 perguntas da régua, pontuais e de controle, vêm com `speech_act=question`, e quase todas com `onde=sandbox`.
- **O que ficou** (`core/agent/repeticao.py`, usado pelos dois laços):
  1. **Busca sem fonte nova, por site** (`site_da_url`: domínio registrado, sem `www.`, idioma ou região; `busca_sem_fonte_nova`): ≥ `repeticao_sobreposicao` dos sites já vistos no turno e menos de `repeticao_novos_min` novos. Vale para a tool cuja `assinatura` identifica o acerto por `url`, sem nome de tool. O resultado ainda chega ao modelo, com um aviso; a chamada conta como sem ganho. Os sites vistos são do pedido (`_EstadoDoLaco.sites_vistos`), e a página aberta com `web_fetch` também anota o site;
  2. **Ganho por chamada** (`ganho_da_chamada`): entre as leituras (`[cerebro] paralelo_tools`), a chamada que rodou com erro, `ok: false`, vazia (lista da assinatura vazia, ou `vazio: true` do executor) ou sem fonte nova não traz ganho. A rodada em que nenhuma chamada trouxe ganho soma na sequência sem avanço (`repeticoes_seguidas_max`), mesmo com várias chamadas. Fora das leituras nada muda: o erro de um comando no sandbox é o passo de quem depura;
  3. **Teto de rodadas com web na pergunta** (`pergunta_rodadas_web_max = 4`): no pedido que é pergunta (`_pedido_e_pergunta`: `question`, sem arquivo, sem conjunto, o critério da F0), depois de 4 rodadas que leram a web (busca ou página), a próxima vai sem tools, com `AVISO_FIM_POR_TETO_WEB`: responder com as fontes lidas, mostrar divergência, dizer o que faltou e oferecer aprofundar. Conta **rodada, não chamada**, para não punir o lote em paralelo que a F2/F3 pedem. A troca de fonte não reabre a web depois do teto. Como o critério de pergunta é fraco, os controles também ficam sob o teto: a régua mede se ele corta cedo demais;
  4. **`AgentExecutor`:** mesmo ganho por chamada e mesmo aviso; sem o teto da pergunta (lá não há ato de fala).
- **Grep das saídas do servidor** (`core/workbench/saidas_servidor.py`): termos literais separados por `|`, com a barra invertida escapando o caractere seguinte. É como o modelo escreve no sandbox. Regex de verdade não, porque o corpo pode ser grande e a busca roda no laço de eventos. O vazio volta com `vazio: true` e diz quais termos procurou; o do sandbox também marca `vazio`.
- **Diário:** eventos "Busca sem fonte nova", "Leitura sem ganho" e "Teto de web da pergunta", contados pelo `scripts/medir_buscas_do_turno.py` (`sem_fonte_nova`, `leitura_sem_ganho`, `teto_web`).
- **Testes:** `tests/test_repeticao_por_semelhanca.py` (30), com as URLs gravadas do caso de origem e do P7. No caso de origem, a 2ª busca (rodada 3) conta como sem fonte nova; a 3ª (rodada 4) **não**, porque trouxe a Agrolink e a Meteored, e a Agrolink foi lida depois. O "pronto quando" do plano (rodadas 3, 4 e 5 repetidas) não bate com os próprios limiares do plano: a rodada 4 trouxe 2 sites novos, e a 5 abriu a Agrolink.
- **Régua (2 voltas, ver `busca-rapida-regua.md`):** com o teto, P7 caiu de 12 rodadas e 45,6 s para 4 rodadas (19,6 s e 14,4 s), e P11 de 12 e 44,0 s para 6 (35,5 s e 17,4 s). Desligado, os dois voltaram a 12–18 rodadas e 50–67 s: quem corta a cauda é o teto. As pontuais ficaram com mediana de 3 rodadas (base 7), mas a mediana do tempo (12,5 s) não melhorou contra a base (12,6 s). C3 e C4 não acharam a resposta com nem sem teto. **Teto ligado** (4). **Critério do plano:** a régua não reproduz as rodadas 3–5 do caso de origem (a 4ª trouxe fonte nova, ver acima). A F5 fica implementada, não verificada.
- **Fora da F5, achado na régua:** placar sem fonte no P5 (registrado no Zion).


### F4 (10/12, em prod em `sombra`, sem commit)

- **O que ficou** (`core/agent/suficiencia.py`, chamado no fim de cada rodada do laço cognitivo):
  1. **Fontes do pedido** (`Fontes`, guardadas em `_EstadoDoLaco.suficiencia`): cada leitura de `paralelo_tools` que rodou sem erro e não voltou vazia vira fonte com id (`F1`, `F2`…). Na busca, cada acerto é uma fonte e cada página lida (F3) também; a mesma URL fica no mesmo id. Dado de tool (clima, dado oficial) vira linhas `chave: valor` indentadas, que dão para citar letra por letra.
  2. **Quando o juiz roda:** o pedido é pergunta (`_pedido_e_pergunta`, o critério da F0 e da F5); uma leitura com ganho (F5) trouxe fonte nova na rodada; ainda há rodada pela frente; e nenhum fim foi decidido antes (repetição, liberação, teto da web). Depois do primeiro "sim" conferido, não roda mais no pedido.
  3. **Juiz:** o modelo do classificador (`suficiencia_provedor`/`suficiencia_modelo` vazios; hoje `google/gemini-2.5-flash-lite`), temperatura 0, JSON por schema, prazo de 2,5 s. Recebe o dia de hoje (com a data ISO), a pergunta, a última resposta do Neo e as fontes. O teto é de 8 mil caracteres, e a rodada mais recente tem a vez. Texto da web vai recortado pelos termos da pergunta; dado de tool vai inteiro. Devolve `responde` e as evidências. Cada evidência traz a fonte, o trecho literal, o **tempo** da parte da pergunta que ela responde (`recente`, `atual`, `futuro` ou `livre`) e a data do fato.
  4. **Conferência em código** (`conferir`): `sim` só vale com evidência, e cada trecho precisa estar na fonte citada (espaço, caixa e aspas normalizados; reticências separam pedaços). As datas são conferidas contra o tempo (`conferir_datas`):
     - parte `futuro` não aceita data que já passou;
     - parte `recente` exige data, e a mais nova precisa estar entre hoje − `suficiencia_recente_dias` (14) e amanhã;
     - `atual` e `livre` não conferem data.
     O que não passa vira `parcial`. Prazo estourado, erro, saída cortada e JSON inválido viram `falhou`. Nos dois casos o turno segue como antes.
  5. **Efeito:** em `sombra` (o padrão), o juiz roda junto com a rodada seguinte e só escreve no diário: o turno não fica mais lento. Em `ligado`, o laço espera o juiz; com "sim" conferido, a rodada seguinte vai sem tools e com `AVISO_FIM_POR_SUFICIENCIA`: as citações conferidas e a ordem de responder só com elas, mostrando a divergência se houver.
- **Diário:** evento "Juiz de suficiência". A primeira linha é `rodada=… modo=… quando=… responde=… conferido=… ms=… fontes=… chars=… modelo=… motivo=…`. Depois vêm as evidências, com tempo e data, e um bloco recolhido com o que o juiz recebeu: dá para reenviar e comparar instruções sem rerodar o turno (A/B com o request do log). O script (`suficiencia`) soma chamadas, turnos que parariam, rodadas poupadas (as que vieram depois da rodada do "sim", menos a da resposta), a fração das rodadas, o p95 do juiz e os vereditos no formato `disse>conferido`.
- **Testes:** `tests/test_suficiencia.py` (49).
- **Régua em sombra** (`openai/gpt-6-luna`, 8 pontuais e 8 controles por volta, ver `busca-rapida-regua.md`):

  | Volta | Juiz | Parariam | Rodadas poupadas | p95 do juiz | Paradas erradas nos controles |
  |---|---|---:|---:|---:|---|
  | 1 | 1ª versão | 6 | 3 de 55 (5%) | 2,2 s | 0 |
  | 2 | dado de tool inteiro | 9 | 11 de 57 (19%) | 1,3 s | 2 (C4, C8) |
  | 3 | tempo e data conferidos em código | 5 | 4 de 62 (6%) | 1,5 s | 0 |

- **O que a régua mudou no desenho:**
  1. **Volta 1, P2:** o recorte pelos termos da pergunta deixou o `get_weather` com 422 caracteres, sem o bloco dos dias, e o juiz disse que faltava a previsão de amanhã. Agora o dado de tool vai inteiro, e o texto da web, sobrando espaço, recebe o que vem depois do começo.
  2. **Volta 1, P7:** "sim" com três preços muito diferentes (US$ 46 mil, US$ 77 mil e um trecho sem número). A instrução agora diz que divergência grande sem nada que desempate é `parcial` e que o trecho precisa conter o próprio dado.
  3. **Volta 2, C4 e C8:** o juiz aceitou um top 10 de 23–26 de julho para "o último fim de semana" e "próxima reunião do Copom: 8 e 9 de dezembro" no dia 10, com a instrução proibindo fonte de outra data. O juiz passou a só **ler** o tempo e a data; o código compara com hoje. O tempo é por evidência, porque o C8 junta "a Selic atual" e "a próxima reunião". O `atual` não confere data: uma versão de outubro pode ser a mais recente. (A régua da F6 mostrou que a 3.15.2, tida aqui como a mais recente no P10, já tinha sido substituída pela 3.15.3 em 08/12. O trecho vinha do snippet da busca: ver a F6.)
  4. **Volta 3, P5:** com o último jogo (02/12), o juiz citou de contexto dois jogos anteriores, um de 21/11, e a regra "toda data na janela" recusou. Agora vale a data mais nova.
  5. Uma frase que mandava tratar período nomeado ("em 2026") como `livre` fez o juiz ler "o último fim de semana" como período e o C4 voltou a parar errado. A frase foi retirada.
  - Os ajustes 4 e 5 foram medidos por A/B: as entradas gravadas das voltas 2 e 3, reenviadas 3× ao mesmo modelo. C4, C8 e C5 ficam `parcial`; P5 (rodada 3), P8, P2, P4 e P10 ficam `sim`. Não houve volta de régua com essa versão.
- **Critério para ligar: não cumprido.** O p95 do juiz cabe no prazo (1,5 s contra 2,5 s), e a volta 3 não teve parada errada nos controles. A economia, porém, fica em 6% das rodadas, longe dos 30%. Com F1, F3 e F5 o `gpt-6-luna` já para logo depois de achar a fonte. O "sim" do juiz cai quase sempre na rodada em que o próprio modelo responderia (P2, P4, P8, P10, P11). Os únicos ganhos são P6 (1 rodada) e P7 (3), e os dois são paradas discutíveis: no P7 a CoinGecko sem data (US$ 46.260) contra os preços lidos depois; no P6, o horário de fechamento divergia, e a pergunta era só a abertura.
- **Fica em `sombra`.** A F6 decide com uma semana de uso real (`DIAS=7`), em especial com modelo de compositor que vaga mais (o caso de origem foi no Gemini, com 8 rodadas). Ideia para o `ligado`, se o número justificar: rodar o juiz junto com a rodada seguinte e descartar a rodada quando vier "sim", para não pagar a latência do juiz.
- **Limites conhecidos:** ~~snippet sem data passa como `atual` (o caso do P7)~~ (corrigido na F6: o valor `atual` só vale do que foi lido no turno). Uma página maliciosa pode escrever o próprio "trecho" e forçar a parada: o efeito máximo é responder sem buscar mais, sem nenhuma ação. Quando o juiz copia uma evidência por linha (C6, a semana de duas cidades), estoura a saída ou o prazo, e o turno só segue.

### F6 (10/12, régua parcial: **não vale como comparação**)

- **O que rodou:** régua inteira 1× e a 2ª volta até o C3, no `openai/gpt-6-luna`, com F1, F2, F3 e F5 ligadas e a F4 em `sombra` (o critério para ligar não foi cumprido). Mais o caso de origem (Bela Cruz, dois turnos) como `K0`. Tabela em `busca-rapida-regua.md`.
- **Caso de origem:** 2 rodadas e 4,6–6,8 s nas 4 amostras, sem web (o `get_weather` com previsão responde). Critério "≤15 s e ≤3 rodadas" cumprido **no luna**. No Gemini do caso, sem cota no 9router (403), não deu para medir.
- **Por que o resto não compara com a base:**
  1. **A busca não era a mesma.** O Google CSE (o motor do SearXNG) ficou sem cota às 20:30 UTC, logo depois da linha de base do luna (20:18–20:31). A régua do dia fez 276 buscas; num dia normal são 4 a 7. Depois disso, o SearXNG voltava vazio e a busca caía no `ddgs`, mais lento e com outras fontes. Na base, 19 respostas da busca vieram do SearXNG; na F6, nenhuma (12 do `ddgs`). **As réguas da F3, da F5 e da F4 depois das 20:30 também rodaram com a busca degradada:** os tempos delas têm a mesma ressalva.
  2. **A 2ª volta veio do cache.** O resultado da busca fica guardado 10 minutos (`cache_ttl`), e a volta 2 repetiu as consultas da 1ª dentro disso (o `web_search` do P6 levou 12 ms).
  - Números só para registro (pontuais, 13 turnos): base 5,9 s de mediana e p90 de 12,8 s; volta 1, 7,2 s e 19,2 s; volta 2 (cache), 4,7 s e 10,6 s. Rodadas: mediana 2 nas três; soma 48 → 38 → 34.
- **O que dá para ler mesmo assim:** nas pontuais que passam pela web, o tempo do LLM caiu (P5 8,2 → 6,2 s, P7 8,7 → 5,4 s, P11 12,4 → 9,9 s), e o das tools subiu (P6: busca de 0,6 s para 5,7 s). Nos diários do dia, o `web_search` que lê as páginas leva p50 de 4,1 s, contra 2,3 s sem leitura. No luna, que já respondia em 2 ou 3 rodadas, a leitura dentro da busca pode não se pagar. **Isso só se decide com a busca no CSE.**
- **Parada errada da F4 que as voltas não contavam:** o critério da F4 conta parada cedo só nos controles. No P10 (volta 1), o juiz parou com "Latest: Python 3.15.2", o snippet da home do python.org, página que não foi lida. Na mesma busca, a página de downloads foi lida e trazia a 3.15.3, de 08/12, que foi a resposta real. O P7 parou em todas as 4 voltas com a descrição da CoinGecko ("a cotação de Bitcoin hoje é $46.260,26"), e a página lida não tinha preço. **Classe:** o título e o snippet do acerto vêm do índice do buscador, que pode estar velho; usados como valor de agora, passam pela conferência literal.
  - **Correção (em código, `conferir`):** a fonte guarda à parte o que foi lido no turno (`Fonte.lido`): a página lida pela busca ou pelo `web_fetch`, ou o dado da tool. Evidência `atual` só vale se o trecho estiver nesse texto; se não, o veredito vira `parcial` com o motivo `atual_so_na_busca`. `livre`, `recente` e `futuro` seguem como antes. Testes em `tests/test_suficiencia.py` (P10, CoinGecko lida sem e com o preço, dado de tool). **E2E** (P10, sessão `72e858d5`): o juiz disse "sim" duas vezes com a 3.15.2 e as duas viraram `atual_so_na_busca`; a resposta foi a 3.15.3.
  - Paradas `sim` conferidas de hoje sem data, por pergunta: P6 (horário do Mercado Central, snippet e página), P7 (CoinGecko e Binance, só snippet), P10 (só snippet). Com a regra, sobram as do P6 que vêm de página lida.
- **Diário e medida:** evento "Backend da busca" por `web_search` (`backend=… consultas=N cache=sim|nao fallback=…`). O resultado no diário corta em 600 caracteres, antes desse campo. O `scripts/medir_buscas_do_turno.py` soma isso no bloco `busca` (`backends`, `consultas`, `do_cache`, `sem_cota`). Testes em `tests/test_relogio_do_diario.py`.
- **De passagem:** as pesquisas (`web_pesquisa`) que os controles abriram ficaram retentando 503 do 9router por mais de 10 minutos. Elas seguraram a fila, e o resumo de notícias do P9 e do C7 esperou atrás. Cancelei os 6 jobs da régua pela rota do desktop.
- **Falta para fechar a F6:**
  1. régua de novo com o CSE com cota (depois das 08:00 UTC). Antes, conferir numa pergunta que `busca.backends` mostra `searxng`. Espaçar as voltas mais de 10 minutos (ou inverter a ordem) e orçar cerca de 50 consultas no CSE e uns US$ 0,25 de OpenRouter por volta;
  2. 7 dias de uso real com a F4 em sombra e a regra nova: `DIAS=7`, blocos `suficiencia` e `busca`;
  3. decidir se a leitura dentro da busca (F3) fica ligada para o compositor rápido, com o número do item 1.
