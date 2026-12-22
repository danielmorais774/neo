# Plano — O modelo acha a ferramenta sozinho (sem palavra-chave)

> Status: **F0 feita (27/11); F1, F1b e F3 aplicadas em 07/12** ([descoberta-de-skills-em-escala-plan.md](descoberta-de-skills-em-escala-plan.md)); F2 (leitura direta) e F4 (E2E) pendentes · fases revistas na §8.2 · Autor: Claude + Daniel · Zion: `fai_20261127_k35j`
>
> Pedido do Daniel: "não queria envolver termos-chave; o que eu queria é que o
> próprio modelo consiga chamar as ferramentas necessárias". Nada aqui casa
> palavra da mensagem: o código garante que o modelo **vê** cada capacidade e
> **alcança** a ferramenta em poucos passos. A escolha fica com o modelo.

## 1. O caso (bloco `2042934b`, #geral, 26/11 19:21)

"como anda o meu fluxo de trabalho, quais software venho usando muito?"

- A resposta existe: `activity_summary(period="7d")`. É o mesmo resumo do cartão
  "Uso de apps" da tela Presença (V2): tempo por app e por categoria.
- O modelo rodou `ls /Applications` (o que está instalado), depois `ps aux` +
  `osascript` (o que está aberto agora). Nenhum dos dois responde "o que venho
  usando muito". O segundo pediu permissão, e o reload das 19:23:40 (outra sessão
  salvando `api/routes/channels.py`) matou o turno.

## 2. Por que ele não achou (medido no diário e no código)

1. **O catálogo não diz que a capacidade existe.** A linha que o modelo viu:
   `contato — Quando e como o Neo procura o usuário por conta própria: modo
   silencioso…, horários…, lembrete para quando ele v…`. Uso de apps não aparece
   em lugar nenhum. A descrição é texto livre sobre o *assunto* da skill, não
   sobre o que as ferramentas dela *respondem*.
2. **O catálogo corta calado em 200 caracteres** (`_MAX_DESCRIPTION_CHARS`). Hoje
   5 das 10 linhas visíveis saem cortadas: `contato` (528), `postgres-neo` (573),
   `compras` (421), `financas` (209) e `criar-cadastro` (208).
3. **5 skills ficam invisíveis sem palavra-chave** (`discovery: keyword`):
   `noticias`, `playlists`, `clientes`, `produtos`, `criar-cadastro`. Para o modelo
   elas não existem até a mensagem casar uma keyword. É o oposto do que se quer.
4. **Achar custa duas rodadas** (catálogo → `skill_read` → ferramenta → resposta),
   e cada rodada são 20–40 s. Com `run_command` à vista, improvisar é mais
   barato para o modelo do que abrir uma skill.

## 3. O que fica de fora, e por quê

- **Mais palavra-chave no SKILL.md.** É o remendo que ele recusou, e não
  generaliza: a próxima frase ("tô passando muito tempo no navegador?") falha igual.
- **Busca por embedding.** O embedder do core é o `all-MiniLM-L6-v2` (inglês), fraco
  em português. Um modelo multilíngue é mais RAM num container que já teve OOM. E
  ainda é o código escolhendo por similaridade, não o modelo.
- **`tool_find` como está** (`core/tools/aggregator.py`). A busca é por pedaço de
  palavra no nome e no resumo: o modelo teria que adivinhar "uso" ou "app" para
  achar. É o problema da palavra-chave, só que do lado do modelo.

## 4. Desenho

### 4.1 Catálogo por capacidade, gerado do código

Cada linha passa a ser **o nome da skill + o que as ferramentas dela respondem**,
montada a partir do schema de cada ferramenta (resumo curto da ferramenta no
índice do `aggregator`), e não da `description` escrita à mão. Exemplo:

```
- contato — quando o Neo te procura: silêncio com prazo · horários sem contato ·
  lembrete pra volta · o que ficou guardado · rotina com horário
- uso-de-apps — o que você usa no Mac: tempo por app e categoria (hoje, ontem, 7 dias)
```

- Toda ferramenta de skill precisa ter um resumo de no máximo
  `[skills].catalog_tool_summary_max_chars`. Um teste falha se faltar resumo, ou
  se uma linha for cortada. Acaba o corte calado.
- A `description` continua servindo ao painel e ao `skill_read`. O catálogo para
  de depender dela.

### 4.2 Toda skill habilitada aparece

- O catálogo ignora `discovery: keyword`: as 5 skills escondidas voltam a ser
  vistas.
- O custo de 20 cadastros instalados continua sob controle pelos grupos que já
  existem (`group: cadastros` vira uma linha só, com os nomes).
- `discovery: oculta` continua oculta, porque é escolha explícita.

### 4.3 Um passo só para ferramenta de leitura

Hoje a ferramenta só entra no turno depois do `skill_read`. Proposta:

- **Leitura privada** (classes ⊆ {`leitura_privada`} em `core/authority/risk.py`,
  caso do `activity_summary`): o modelo chama direto da lista. Dois braços para
  medir na F0:
  - **(C1)** os schemas dessas ferramentas entram no turno desde a 1ª rodada;
  - **(C2)** `tool_run(nome, args)` ligado só para elas, com a assinatura curta no
    catálogo.
  O executor já valida contra o schema e devolve a assinatura no erro.
- **Atuação, revelação e fonte externa** continuam pelo `skill_read`: o
  procedimento da skill e o portão de autoridade valem como hoje.

O que decide quem é "leitura" é a tabela de risco, em código. O modelo não decide
isso.

### 4.4 `uso-de-apps` separada do `contato`

- `activity_summary` sai do `contato` (que é política de contato) para uma skill
  própria, genérica, sobre o uso do Mac.
- É o lugar natural das próximas ferramentas de "fluxo de trabalho": rotina
  observada (V4, `/presence/observed`) e sessões de agente (V3, `trabalho.retomada`).
- O corpo da skill diz como responder com o que veio: os tempos, sem inventar o
  que foi feito dentro do app.

### 4.5 Palavras-chave que já existem

- **Congeladas:** nenhuma keyword nova. O `autoload_for` (finanças etc.) fica até a
  F4 mostrar que o modelo acha sozinho.
- Aí a remoção vira decisão sua, com os números na mão.

## 5. Fases (as de depois da F0 foram revistas na §8.2)

| fase | o quê | pronto quando |
|---|---|---|
| **F0 Medir** | Corpus de ~45 mensagens reais do Postgres: ~30 que pedem uma ferramenta de skill (uso de apps, finanças, notícias, playlist, fila, cupom, CSV…) e ~15 controles (papo, web, pedido sem skill). Replay do request gravado (`scripts/payload_do_log.py`) no mesmo modelo (`deepseek-v4.1-flash`), 3 amostras por braço: **A** prod, **B** catálogo novo + `skill_read`, **C1/C2** catálogo novo + leitura direta. Mede: acerto da ferramenta, rodadas até ela, argumento errado, ferramenta à toa nos controles, tokens do catálogo. Conferir a folga da chave do OpenRouter antes (é a de prod; custo estimado ≈ US$ 1–2). | tabela A×B×C1×C2 na §8, e a escolha entre C1 e C2 feita com ela |
| **F1 Catálogo** | 4.1 + 4.2: linha gerada das ferramentas, resumo obrigatório, sem corte, keyword fora do catálogo. Constantes no `neo.toml`. | testes do catálogo; no replay, B ≥ meta da §6 |
| **F2 Leitura direta** | 4.3 com o braço vencedor da F0, só para `leitura_privada`. | replay: ferramenta na 1ª rodada; argumento errado ≤ meta |
| **F3 `uso-de-apps`** | 4.4: nova skill, `activity_summary` muda de casa, corpo curto. | "quais software venho usando muito?" → `activity_summary(7d)` no replay |
| **F4 E2E** | Prompts dele no chat e no #geral (prompt de teste < 240 caracteres); diário conferido. Com os números, decide o destino do `autoload_for` e do `discovery: keyword`. | 3 E2E ok + nenhuma regressão em finanças/notícias |

## 6. Metas (a confirmar com o A da F0)

- Positivos: ferramenta certa em **≥ 90%** das amostras (B: até a 2ª rodada; C: na 1ª).
- Controles: nenhuma skill ou ferramenta à toa em **≥ 95%**.
- Catálogo: no máximo **+400 tokens** por turno sobre o de hoje (~385 com 10 linhas).
  Passou disso, o resumo encolhe antes de qualquer outra coisa.

## 7. Constantes novas (`[skills]` no `neo.toml`)

- `catalog_tool_summary_max_chars` (resumo de ferramenta no catálogo);
- `catalog_ignore_keyword_discovery` (4.2; `true` depois da F1);
- `direct_read_tools` (`off` | `schemas` | `tool_run`, o braço da F2).

## 8. Resultado da F0

**Preparação (27/11, sem chamada paga):** a chave do OpenRouter tinha US$ 0,35 de
folga (limite US$ 24,50); a F0 espera o limite subir.

- Corpus em `scratchpad/f0/corpus.json` da sessão: 12 pedidos reais com skill, 4
  sintéticos (marcados à parte) e 12 controles reais. Base = rodada 1 do turno
  `2042934b` (`scripts/payload_do_log.py`), com a mensagem trocada.
- Braço A **sem** o `autoload_for`: mede o que o modelo acha quando a keyword não casa.
- O que já deu para medir sem chamar o modelo:

| braço | catálogo | ferramentas | request |
|---|---|---|---|
| A (hoje: 10 skills, 5 linhas cortadas) | 2.309 chars | 82 | ~147 mil chars |
| B (16 skills, sem corte) | **2.121 chars** | 82 | ~147 mil chars |
| C1 (+ leitura na lista) | 2.391 chars | 87 | ~150 mil chars |
| C2 (+ `tool_run`) | 2.519 chars | 83 | ~148 mil chars |

  O catálogo por capacidade sai **menor** que o de hoje: as descrições longas
  ocupavam mais do que as capacidades.
- O request da rodada tem ~40 mil tokens, e **62% são os schemas das 82
  ferramentas** que entram em todo turno. Isso dá custo por chamada maior que o
  estimado na §5: 336 replays ≈ US$ 1,5 (com cache de prefixo) a US$ 4 (sem).
- Lacuna achada: as ferramentas `fin_*` e `data_*` **não estão** na tabela de risco
  (`core/authority/risk.py`). Pela regra da §4.3, ficam fora da leitura direta até
  terem classe.

### 8.1 Resultado (27/11, 729 replays, US$ 0,26)

Limite da chave subido para US$ 25,50 pelo Daniel. 3 amostras por item e braço,
`deepseek-v4.1-flash`, raciocínio desligado, `provider.ignore` como em prod.
**P10 (notinha) fora da conta:** o replay não leva a imagem, e pedir a imagem (o que os
braços fizeram) é o certo. Ficam 11 reais (33 amostras) e 4 sintéticos (12).

| braço | o que muda | reais | sintéticos | controles limpos | 1 rodada³ | tokens/rodada |
|---|---|---|---|---|---|---|
| A | hoje (sem `autoload_for`) | 7/33 | 3/12 | 36/36 | 5 | 43.322 |
| B | catálogo por capacidade, 16 skills | 22/33 | 6/12 | 36/36 | 3 | 43.266 |
| C1 | B + leitura na lista | 22/33 | 6/12 | 36/36 | 16 | 44.365 |
| C2 | B + `tool_run` | 21/33 | 6/12 | 36/36 | 12 | 43.580 |
| B2 | B + regra geral¹ | 20/33 | 6/12 | 35/36 | 3 | 43.343 |
| B3 | B + "o que a solta não faz"² + regra geral | **32/33** | **10/12** | 34/36 | 1 | 43.494 |
| B4 | B + "o que a solta não faz" | 27/33 | 10/12 | 35/36 | 2 | 43.516 |
| B4C1 | B4 + leitura na lista | 24/33 | 10/12 | 36/36 | 14 | 44.615 |
| B4C2 | B4 + `tool_run` | 24/33 | 7/12 | 36/36 | 12 | 43.833 |

¹ "Se uma skill do catálogo faz o que foi pedido, ela vem ANTES das ferramentas soltas
e de responder direto." ² Uma frase por skill dizendo o que a ferramenta visível
concorrente NÃO faz, por exemplo `contato` → "responder 'fico quieto' ou
`pks_remember` não liga nada". ³ Acertos já na 1ª rodada, sem `skill_read`.

**O que os números dizem:**

1. **O catálogo por capacidade é o ganho grande.** De 7 para 22 de 33 nos reais, sem
   sujar controle nenhum e com o mesmo custo em tokens. O que era invisível passa a
   ser achado: uso de apps (0 → 3/3), playlists, notícias, finanças.
2. **O que sobra é concorrência com ferramenta visível ou com responder direto.** São
   rotina → `pks_remember`, preço → `web_search`, imitação → texto, e "fica quieto" →
   "Fico quieto até as 15h" sem chamar nada (sucesso falso). A frase "o que a solta
   não faz" resolve a maior parte: de 22 para 27 de 33, e de 6 para 10 de 12 nos
   sintéticos. "Fica quieto" passa de 0/3 para 2/3.
3. **A regra geral ajuda os positivos (B3: 32/33) mas suja controle.** "Toca back in
   black no Spotify" vira `skill_read("music")`, uma skill que nem está no catálogo,
   em vez do handoff. Esse erro é de outro tipo (item 4).
4. **11% dos erros são mecanismo trocado** (16 de 146): `[[HANDOFF:contato]]` (7×),
   `[[HANDOFF:financas]]` (4×), `skill_read("music")` (4×). São dois jeitos de acionar
   uma skill (handoff para pipeline, `skill_read` para biblioteca), e o modelo
   mistura. Isso o código resolve sem perguntar nada ao modelo.
5. **A leitura direta não aumenta o acerto, só corta rodada.** B4C1 tem 24/33 contra
   27/33 do B4, dentro do ruído de 3 amostras. Mas 14 dos acertos saem na 1ª
   rodada, e cada rodada custa 20–40 s. Entre as duas, C1 > C2: mais acertos diretos,
   10/12 contra 7/12 nos sintéticos, argumentos 100% válidos nas duas. Custa +1.100
   tokens por rodada (2,5% do request).
6. Argumento inválido: zero em todos os braços.
7. Cada amostra é uma rodada de um request real com a mensagem trocada. Diferença de
   1–2 acertos por item é ruído; as conclusões 1, 2 e 4 aparecem em todos os
   lotes.

### 8.2 Fases revistas

| fase | o quê | pronto quando |
|---|---|---|
| **F1 Catálogo** | 4.1 + 4.2 + o campo novo do SKILL.md com o que a ferramenta solta concorrente não faz (`instead:`, uma frase), renderizado na linha da skill. Resumo das ferramentas obrigatório, sem corte, keyword fora do catálogo. | testes do catálogo; replay do corpus ≥ B4 (27/33, 10/12) sem controle sujo |
| **F1b Um jeito só de acionar** | Em código: `[[HANDOFF:<skill do catálogo>]]` vira a ativação da skill (corpo + ferramentas, segue o turno); `skill_read(<pipeline>)` responde com o bloco de handoff certo, ou ele é feito direto. Depois disso, medir de novo a regra geral (B3), cujo único custo era essa confusão. | replay: zero mecanismo trocado; decide se a regra geral entra |
| **F2 Leitura direta (C1)** | Schemas das ferramentas de leitura privada na lista desde a 1ª rodada. Hoje são `activity_summary`, `contact_policy_get`, `attention_list`, `voice_list`, `conferir_cupom` e `sql_query_ro`. O valor é latência. | replay: acerto ≥ F1 e ferramenta de leitura na 1ª rodada |
| **F3 `uso-de-apps`** | como na §4.4 (nome confirmado pelo Daniel em 27/11) | P01, S01, S02 → `activity_summary` |
| **F4 E2E** | como na §5 | como na §5 |

À parte, sem fase: dar classe de risco às `fin_*` e `data_*` em `core/authority/risk.py`.

## 9. Decisões abertas (suas)

1. ~~Nome da skill nova~~ → `uso-de-apps` (27/11).
2. F2 vale só pela latência (o acerto não sobe). Entra ou fica para depois?
3. Depois da F4: aposentar `autoload_for` e `discovery: keyword`, ou manter as
   keywords como rede?
