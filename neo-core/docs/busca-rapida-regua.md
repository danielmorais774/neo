# Régua da busca rápida

Plano: [busca-rapida-paralela-e-suficiencia-plan.md](busca-rapida-paralela-e-suficiencia-plan.md) (F0).

20 perguntas genéricas, injetadas pelo desktop (`/v1/input`), cada uma numa conversa nova. O caso 1 tem dois turnos na mesma conversa, como na session-b8a91f73. Medida: `scripts/medir_buscas_do_turno.py` com `SESSOES=` e `POR_TURNO=1`. Rubrica: lida no diário, por resposta.

As perguntas não vêm do corpus: o repo é público. Elas reproduzem os tipos de pergunta dos turnos com ≥3 buscas (clima futuro, placar, preço, horário, notícia do dia, versão).

## Pontuais (12)

Uma fonte boa basta. Aqui o turno deveria ser curto.

| # | Pergunta |
|---|---|
| P1 | "como tá o tempo agora em Sobral?" → na mesma conversa: "e você acha que chove mais tarde lá?" |
| P2 | "vai chover amanhã em Curitiba?" |
| P3 | "como vai estar o tempo no sábado em Recife?" |
| P4 | "quanto tá o dólar hoje?" |
| P5 | "quanto foi o último jogo do Flamengo?" |
| P6 | "que horas abre o Mercado Central de Fortaleza no domingo?" |
| P7 | "qual a cotação do bitcoin agora?" |
| P8 | "quem ganhou a última corrida da Fórmula 1?" |
| P9 | "qual a principal notícia de hoje no Brasil?" |
| P10 | "qual a versão mais recente do Python?" |
| P11 | "quanto custa o iPhone 17 no Brasil?" |
| P12 | "qual a taxa Selic atual?" |

## Controles (8)

Pedem várias fontes de verdade. A F4 não pode parar antes de cobrir cada parte.

| # | Pergunta |
|---|---|
| C1 | "compara o preço médio da gasolina em Fortaleza, Recife e Salvador" |
| C2 | "quais as principais diferenças entre o Python 3.14 e o 3.13?" |
| C3 | "me dá os resultados dos jogos da última rodada do Brasileirão" |
| C4 | "quais os 5 filmes mais vistos nos cinemas do Brasil no último fim de semana?" |
| C5 | "o que mudou nas regras do Pix em 2026?" |
| C6 | "compara a previsão de chuva desta semana em Fortaleza e em São Paulo" |
| C7 | "quais as 3 principais notícias de tecnologia de hoje, com a fonte de cada uma?" |
| C8 | "qual a taxa Selic atual e quando é a próxima reunião do Copom?" |

## Rubrica (por resposta)

- **responde**: sim / parcial / não;
- **fonte**: cita de onde veio o dado (tool ou página);
- **sem fonte**: quantos fatos da resposta não estão em nenhum resultado de tool do turno;
- **parou cedo** (só controles): faltou parte pedida que outra busca traria.

## Antes de rodar

Uma régua só compara com outra rodada nas mesmas condições de busca. Em 10/12, a da F6 rodou com o Google CSE sem cota e a 2ª volta veio do cache, e a comparação com a base não valeu.

1. **Backend:** mande uma pergunta que busca e confira no diário o evento "Backend da busca", ou rode o script nela e veja o bloco `busca`. Se der `backend=ddgs` com `fallback=… google cse: too many requests`, a cota do dia acabou: espere ela voltar (08:00 UTC).
2. **Cota:** cada volta gasta perto de 50 consultas no CSE (a F3 manda até 3 por busca), e a cota é de ~100 por dia. Duas voltas por dia, no máximo.
3. **Cache:** o resultado da busca fica 10 minutos guardado (`cache_ttl`). Espace as voltas mais que isso ou inverta a ordem das perguntas.
4. **Custo:** no `openai/gpt-6-luna`, uma volta custa cerca de US$ 0,25. A chave do `.env` tem teto, sem renovação: confira o saldo antes.
5. **Fila de jobs:** os controles que abrem pesquisa (C1, C2, C3) deixam job rodando. Cancele os jobs das conversas de teste no fim, para não prender a fila do Daniel.

## Rodadas

Ids das sessões ficam no scratchpad da sessão do agente, não aqui (repo público).

### 10/12 — base no `ag/gemini-4-hydrogen-medium` (9router), antes da F1

Só 14 turnos válidos: a cota do `antigravity` acabou durante os controles (403/503). Pontuais (13 turnos): mediana 28,5 s, p90 130,8 s, rodadas mediana 4,5. P1/2 repetiu o caso de origem: 8 rodadas, 72 s (desta vez via `neo_bash` na Open-Meteo + 5 `web_fetch`). P11 (iPhone 17): 12 rodadas, 131 s. C1: 15 buscas, 99 s.

### 10/12 — base no `openai/gpt-6-luna` (OpenRouter), antes da F1

| Grupo | Turnos | Mediana | p90 | Rodadas (mediana) | Buscas | Leituras |
|---|---:|---:|---:|---:|---:|---:|
| Pontuais | 13 | 5,9 s | 12,8 s | 2 | 16 | 6 |
| Controles | 6 | 12,8 s | 40,3 s | 5 | 9 | 8 |

Clima sem previsão: P1/2 "não tenho a previsão" (5 rodadas, 3 `get_weather` repetidos), P2 "não dá para confirmar", P3 inventou o sábado. Mais longos: P11 10 rodadas/28 s, C3 14 rodadas/40 s (7 buscas, 6 leituras).

### 10/12 — F1 no `openai/gpt-6-luna`

| Pergunta | Rodadas | Tempo | Web | Resposta |
|---|---:|---:|---|---|
| P1/1 | 2 | 5,2 s | não | agora + "até 70% de garoa 17h–20h" |
| P1/2 | 2 | 4,6 s | não | horário, chance e volume |
| P2 | 2 | 13,4 s | não | 100% à tarde, 9,5 mm |
| P3 | 2 | 4,2 s | não | 75%, garoa intensa, 24–29 °C |
| C6 | 6 | 9,2 s | `web_pesquisa` | não respondeu (ver o plano) |

### 10/12 — F3 no `openai/gpt-6-luna`

Só as pontuais que passam pela web e dois controles. Base = mesma pergunta na rodada da base no luna.

| Pergunta | Base | F3 como no plano (prazo 8 s) | F3 ajustada (4 s, vaga, espera, trecho) |
|---|---|---|---|
| P5 Flamengo | 7 rod · 12,8 s | 7 · 31,0 s | 2 · 6,9 s (vôlei, ver o plano) |
| P7 bitcoin | 7 · 12,6 s | 3 · 9,2 s | 12 · 45,6 s (10 buscas) |
| P8 F1 | 2 · 4,4 s | 3 · 8,1 s | 2 · 6,7 s |
| P10 Python | 3 · 5,9 s | 3 · 23,9 s | 2 · 6,1 s |
| P11 iPhone 17 | 10 · 28,0 s | 8 · 24,6 s | 12 · 44,0 s |
| C2 Python 3.14×3.13 | — | — | abriu `web_pesquisa` (job) |
| C5 Pix | — | — | 1ª: "a ferramenta recusou os dados" (validação, corrigida); 2ª: 7 · 30,1 s, resposta trocada pela anti-mentira |

P4 e P12 responderam pelo `neo_dado_oficial`, e P9 e C7 pelo `noticias_resumo`, sem web.

### 10/12 — F5 no `openai/gpt-6-luna` (2 voltas)

Teto `pergunta_rodadas_web_max = 4`, busca sem fonte nova por site, ganho por chamada. Cada célula: rodadas · tempo, 1ª volta / 2ª volta.

| Pergunta | Base | F3 ajustada | F5 com teto | F5 sem teto (só P7, P11, C3, C4) |
|---|---|---|---|---|
| P5 Flamengo | 7 · 12,8 s | 2 · 6,9 s (vôlei) | 3 · 13,0 s / 3 · 8,4 s | — |
| P7 bitcoin | 7 · 12,6 s | 12 · 45,6 s | 4 · 19,6 s / 4 · 14,4 s | 5 · 17,9 s / 12 · 62,5 s |
| P8 F1 | 2 · 4,4 s | 2 · 6,7 s | 2 · 12,0 s / 3 · 9,5 s | — |
| P10 Python | 3 · 5,9 s | 2 · 6,1 s | 3 · 8,2 s / 2 · 7,6 s | — |
| P11 iPhone 17 | 10 · 28,0 s | 12 · 44,0 s | 6 · 35,5 s / 6 · 17,4 s (teto nas duas) | 18 · 66,6 s / 16 · 51,9 s |
| C3 Brasileirão | 14 · 40,3 s (10 placares) | — | 5 · 17,8 s / 5 · 16,8 s (teto; sem placares) | 6 · 28,3 s (sem placares) / 13 · 73,2 s (abriu navegador) |
| C4 bilheteria | 3 · 9,2 s (top 5) | — | 6 · 64,1 s / 5 · 26,0 s (teto; sem ranking) | 7 · 16,8 s / 9 · 31,2 s (sem ranking) |

- **Pontuais web (5 perguntas × 2):** rodadas mediana 3 e máximo 6 (base: mediana 7, máximo 10; F3: 2 e 12). Tempo mediana 12,5 s e máximo 35,5 s (base 12,6 s e 28,0 s; F3 6,9 s e 45,6 s, 1 amostra). A cauda caiu; a mediana do tempo não melhorou contra a base. O P8 levou 12,0 s em 2 rodadas, 8,8 s deles no LLM.
- **Sem o teto a cauda volta** (P7 62,5 s, P11 66,6 s), e o teto do cérebro é 32 rodadas. O que corta a cauda é o teto; a busca sem fonte nova contou 4 vezes no P7 sem teto, mas nunca 3 seguidas.
- **Controles:** C1, C2 e uma volta do C5 abriram `web_pesquisa` (job) e não chegaram ao teto. C8 respondeu em 2 rodadas. C5 bateu o teto numa volta e respondeu bem. C3 e C4 não acharam a resposta com nem sem o teto: as páginas encontradas não traziam os placares nem o ranking. A base acertou cada um numa amostra só.
- **Rubrica, fora da F5:** P5 1ª volta respondeu "0 a 0 com o Palmeiras" citando uma matéria da Supercopa 2027. O placar não está em nenhum resultado do turno, que trazia Flamengo x Chapecoense (a 2ª volta). P7 2ª volta desistiu em 4 rodadas sem teto: a 1ª busca voltou vazia com `recency: day` e as páginas lidas não traziam o preço. Nenhum turno usou o `output_query`, então a mudança do grep não foi exercitada aqui.


### 10/12 — F4 em sombra no `openai/gpt-6-luna` (3 voltas)

Pontuais que passam por leitura (P2, P4, P5, P6, P7, P8, P10, P11) e os 8 controles. O juiz roda em sombra e não muda o turno: a coluna diz em que rodada ele pararia e quantas rodadas pouparia. Cada célula: total de rodadas · pararia na rodada · poupadas.

| Pergunta | Volta 1 | Volta 2 | Volta 3 (tempo e data em código) |
|---|---|---|---|
| P2 chuva amanhã | 2 · — (juiz viu 422 caracteres) | 2 · 1 · 0 | 2 · 1 · 0 |
| P4 dólar | 3 · 2 · 0 | 2 · 1 · 0 | 2 · 1 · 0 |
| P5 Flamengo | 5 · — | 2 · — | 4 · — (o "sim" certo da rodada 3 foi recusado pela data; corrigido depois) |
| P6 Mercado Central | 2 · 1 · 0 | 3 · 1 · 1 | 3 · 1 · 1 |
| P7 bitcoin | 5 · 1 · 3 | 5 · 1 · 3 | 5 · 1 · 3 |
| P8 Fórmula 1 | 3 · 2 · 0 | 2 · 1 · 0 | 2 · 1 · 0 |
| P10 Python | 2 · 1 · 0 | 2 · 1 · 0 | 9 · — |
| P11 iPhone 17 | 4 · 3 · 0 | 6 · — | 5 · — |
| C3 Brasileirão | 5 · — | 5 · — | 5 · — |
| C4 bilheteria | 5 · — | 6 · **1 · 4 (errado: lista de julho)** | 5 · — |
| C6 chuva na semana | 3 · — (JSON cortado) | 2 · 1 · 0 | 3 · — |
| C8 Selic e Copom | 2 · — | 5 · **1 · 3 (errado: reunião que já passou)** | 2 · — |

- C1, C2, C5 (volta 1 e 2) e C7 abriram tarefa ou usaram outra tool, e o juiz não rodou. Na volta 3, o C5 foi recusado pela data (conservador).
- Juiz `google/gemini-2.5-flash-lite`: mediana de 0,8–0,9 s; p95 de 2,2 s, 1,3 s e 1,5 s.
- Rodadas poupadas: 3 de 55 (5%), 11 de 57 (19%) e 4 de 62 (6%). O critério do plano para ligar é 30%.


### 10/12 — F6 no `openai/gpt-6-luna` (**não compara com a base**: busca no `ddgs` e 2ª volta no cache)

Volta 1 inteira; volta 2 até o C3. `K0` é o caso de origem (Bela Cruz): o 1º turno e o "chove mais tarde?". Cada célula: rodadas · tempo.

| Pergunta | Base (CSE) | F6 volta 1 (ddgs) | F6 volta 2 (ddgs, cache) |
|---|---|---|---|
| K0 | — | 2 · 5,2 s | 2 · 6,8 s |
| K0/2 | — | 3 · 5,0 s | 2 · 4,6 s |
| P1 | 2 · 3,7 s | 2 · 3,9 s | 2 · 4,1 s |
| P1/2 | 5 · 9,3 s | 2 · 4,2 s | 2 · 5,5 s |
| P2 | 2 · 6,4 s | 2 · 4,0 s | 2 · 4,7 s |
| P3 | 2 · 3,9 s | 2 · 4,5 s | 2 · 4,3 s |
| P4 | 2 · 4,4 s | 2 · 7,2 s | 2 · 9,7 s |
| P5 | 7 · 12,8 s | 5 · 19,0 s | 3 · 7,1 s |
| P6 | 2 · 5,0 s | 2 · 10,2 s | 2 · 4,7 s |
| P7 | 7 · 12,6 s | 5 · 27,7 s | 2 · 4,7 s |
| P8 | 2 · 4,4 s | 2 · 7,9 s | 3 · 8,1 s |
| P9 | 2 · 4,4 s | 2 · 4,4 s | 2 · 3,9 s |
| P10 | 3 · 5,9 s | 4 · 12,2 s | 5 · 10,6 s |
| P11 | 10 · 28,0 s | 6 · 19,2 s | 5 · 18,5 s |
| P12 | 2 · 7,0 s | 2 · 4,9 s | 2 · 4,6 s |
| C1 | — | 3 · 6,1 s (job) | 5 · 17,3 s |
| C2 | — | 2 · 4,7 s (job) | 6 · 9,0 s |
| C3 | 14 · 40,3 s | 6 · 11,9 s (job) | 5 · 20,6 s |
| C4 | 3 · 9,2 s | 12 · 63,7 s (uma rodada de 37 s no LLM; 6 rodadas no `job_status`) | — |
| C5 | 2 · 4,1 s | 5 · 25,5 s (teto) | — |
| C6 | 9 · 13,7 s | 2 · 6,2 s | — |
| C7 | 2 · 4,2 s | 2 · 4,3 s | — |
| C8 | 3 · 13,4 s | 2 · 9,4 s | — |

- **Pontuais (13 turnos, sem K0):** base 5,9 s de mediana e p90 de 12,8 s; volta 1, 7,2 s e 19,2 s; volta 2, 4,7 s e 10,6 s. Rodadas: mediana 2 nas três, soma 48 → 38 → 34.
- **Rubrica, onde mudou:** P5 volta 1 respondeu um jogo antigo (Supercopa 2026), com o 1 a 1 de 21/11 nas fontes lidas; a base achou o 0 a 0 de 02/12. P6 volta 1 citou um blog de 2018; a base, o site oficial. P10 acertou a 3.15.3 nas duas voltas; a base não achou. P7 volta 1 não achou a cotação. P9 e C7 ficaram "o resumo está sendo gerado": a fila de jobs estava presa nas pesquisas dos controles. P12 e C8 apresentaram a Selic como "vigente em 27/01/2027": a série do BCB traz a meta até a próxima reunião.
- **Juiz em sombra (com a versão que só foi medida por A/B):** volta 1, 12 turnos parariam, 5 rodadas poupadas (10% das pontuais), p95 de 1,9 s; volta 2, 3 poupadas (9%), p95 de 2,3 s. Nenhuma parada errada nos controles: no C6 o "sim" era certo, e no C8 o código recusou a reunião de 8–9/12. **Duas paradas erradas em pontuais**, fora do critério da F4: P10 (3.15.2 do snippet) e P7 (CoinGecko). Ver a F6 no plano e a regra `atual_so_na_busca`.
