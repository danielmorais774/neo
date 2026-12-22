# Ler o que a página mostra: render no servidor e JSON sem armadilha — plano

> **Status (26/11, 13:30 UTC):** F0–F4 EM PRODUÇÃO, sem commit (o que foi feito e medido está
> no §10). Falta: o texto novo da tarefa `fa607a45` (o Daniel aprova) e o E2E (§9). Falha no
> Zion: `fai_20261126_ajje`.
> Caso que motivou: o monitor do PortWatch (`fa607a45`) errou 5 vezes. **Nada aqui tem nome de
> site.** O que é específico de uma análise mora só na tarefa (o texto e o estado); cancelar a
> tarefa apaga tudo, e o código não ganha nenhuma tool nem módulo por causa dela.

## 1. O que aconteceu (medido)

| Quando | Como leu | O que disse | Por que errou |
|---|---|---|---|
| 25/11 (#14 e E2E 4×) | `curl tracker.json && cat` | "Belobug lidera" | saída cortada em 60 KB |
| 26/11 08:20 (`fa607a45` #1) | `output_query` `.history[0]` | "Xbox Emulator 6,3, sem mudança" | a lista cresce no fim; `[0]` é de 21/11 |
| 26/11 09:01 (chat "olha de novo") | `.history[-1]`, `.changes[0:12]` | "NotNozy 87,8; 12 candidatos" | `history` é foto atrasada; recorte contado como total |
| **A página, renderizada** | Chromium headless | **"Leader: CGBJ", "CGBJ · 91.5%", "40 Efforts tracked"** | — |

Diário: `session-764c3932-706f-445d-9ddd-037b1bcc8c63.md`.

## 2. O que é geral nisso

**D1. O `web_fetch` devolve a casca de página que monta os dados por JS, sem avisar.** Medido
no container de prod em 26/11:

| Via | O que veio | Números |
|---|---|---|
| direto (`fetch_readable`) | 1.829 caracteres: títulos e textos de seção | nenhum |
| jina (`_via_jina`) | a página renderizada cedo demais | "0 %", "-" em tudo |
| Chromium headless (`--dump-dom`, 8 s de tempo virtual) | 33.182 caracteres, 3,5 s | líder, ranking, "What changed" |

O `js_required` só dispara com menos de 200 caracteres (`_MIN_EXTRACTED_CHARS`), e a casca do
PortWatch tem 1.829. O modelo recebe uma página "ok" sem os dados e fica sem motivo para tentar outra via.

**D2. O arquivo de dados não é o que a página mostra.** A porcentagem é calculada no navegador
(`scoring.js`) e não existe no JSON. O resumo pronto (`history`) atrasa. Quem lê o JSON tem que
refazer a conta do site, e o modelo não faz isso (nem deve fazer).

**D3. A prévia de JSON não mostra a ordem das listas.** `changes: [80 × {date, kind, text}]` não
diz que o mais novo é o último, e os exemplos de consulta sugerem `[0]`.

**D4. Um "olha de novo" na conversa da tarefa não vê nem atualiza o estado dela.** Está aberto
desde 25/11 (agenda-conversa-por-tarefa-plan.md §F5). O chat compara com o texto da resposta
anterior, e a execução seguinte compara com o estado velho.

Fora deste plano, só anotado: afirmar o que não consultou ("nada foi nukado nas últimas horas").

## 3. Proposta (tudo geral)

### G1. Via `render` no `web_fetch`: Chromium headless do servidor, sem LLM

- **Onde roda:** o `neo-browser-agent` já tem `/usr/bin/chromium` na VPS. Ele ganha
  `POST /render {url, wait_ms}`, que devolve o DOM depois do JS, sem sessão e sem browser-use.
  O neo-core chama pelo `browser_agent_url` que já existe.
- **No neo-core:** `vias.py` ganha a via `render` (`VIAS = ("direto", "render", "jina", …)`). O
  DOM passa pela MESMA extração do direto (texto, links, tabelas), então o modelo recebe o formato de sempre.
- **SSRF:** o neo-core confere host privado ANTES de pedir o render (a mesma checagem do
  `fetch_readable`), e o endpoint só escuta na rede `browser-net`.
- **Escada:** direto → `render` quando a página direta é casca (G2) → jina → arquivos. A
  `MemoriaDeVias` (tabela `web_via_host`) já guarda a via que funcionou por host; da segunda vez em
  diante, o host vai direto ao `render`.
- **Na mão também:** `web_fetch(via="render")` fica disponível para o modelo (mesmo enum de hoje).

### G2. Reconhecer a casca (o sinal que sobe a escada)

Hoje só o texto vazio sobe. A proposta é um sinal no HTML direto, sem LLM: a página carrega
script de aplicação e tem containers com `id` vazios (placeholders que o JS preenche). O PortWatch
tem `#race-list`, `#ov-score` etc. vazios. **Antes de ligar, medir no corpus:** as URLs que o
`web_fetch` leu em prod (diários), direto × render, e escolher o limiar que pega as cascas sem
renderizar artigo comum. O render custa ~3,5 s, e só a medição diz quantas páginas pagariam isso.

### G3. Página antes do arquivo de dados

Este ponto fica no texto, porque não achei guarda em código que não vire regra por site:
- a descrição do `web_fetch` e a orientação de monitor no `schedule_create` dizem: "o pedido é
  sobre o que o site MOSTRA (placar, preço, ranking)? Leia a página. O arquivo de dados pode
  não ter os números calculados pela página nem estar em dia";
- com G1, ler a página passa a funcionar, coisa que hoje não acontece, e esse é o motivo real de
  o modelo ter ido para o JSON.

### G4. Prévia de JSON com a ordem (`core/workbench/outputs.py`)

- Lista de objetos com campo de data: `changes: [80 × {date, kind, text}] · date 2026-11-25 → 2026-11-26 (crescente: o mais novo é o último)`.
- `jq_examples`: em lista crescente, o exemplo é `.<lista>[-1]`.

### G5. Conversa da tarefa com o estado da tarefa (agenda, vale para toda tarefa com memória)

Turno de chat cuja sessão é a conversa de uma tarefa com memória: recebe o mesmo bloco
`## Memória desta tarefa` (`build_memory_block`), e o `[[STATE]]` da resposta, se vier, atualiza o
`memory_state` pelo mesmo `extract_state`. Assim o "olha de novo" compara com o estado salvo e
deixa a próxima execução em dia.

## 4. Configuração (`neo.toml`, `[web_fetch]`)

```
render_enabled = true
render_wait_ms = 8000        # tempo virtual para o JS terminar
render_timeout_s = 30
render_max_concurrent = 2    # o Chromium é dividido com as sessões do browser-use
shell_signal = false         # G2 liga depois da medição no corpus
```

## 5. Só para esta tarefa (dados, sem código)

Com o ok do Daniel, porque a tarefa é dele:
- zerar o `memory_state` da `fa607a45` (Postgres de prod);
- texto novo da tarefa: ler a página `https://portwatch-vi.xyz/` com `web_fetch` e tirar dela
  líder, score, marco, quantos rastreados, derrubados e o "What changed" mais recente;
- se a F1 não estiver em prod até 27/11 08:00, pausar a tarefa para não sair aviso errado.

## 6. Fases

- **F0** — §5 (dados da tarefa), com o ok.
- **F1** — `POST /render` no `neo-browser-agent` + via `render` no `vias.py` (só com
  `via="render"` explícito). Testes: casca → render devolve os números (fixture de DOM); host
  privado recusado antes do render; timeout vira `transient`.
- **F2** — medir o sinal de casca no corpus (§G2) e ligar a subida automática da escada.
- **F3** — G4 (prévia de JSON com ordem), com teste num JSON com datas e num sem.
- **F4** — G5 (conversa da tarefa com o estado).
- **F5** — G3 (textos das descrições) e E2E.

## 7. Decisões para o Daniel

1. **Render no `neo-browser-agent` (recomendado: o Chromium já está lá) ou um container só para render**
   (isola do browser-use, mas é mais um serviço na VPS).
2. **Subida automática para o render:** ligar só depois da medição (recomendado) ou já ligar com
   um limiar conservador.
3. **G5:** o "olha de novo" no chat atualiza o estado da tarefa? Recomendo que sim: você já viu, e
   o aviso seguinte traz só o que mudou depois.

## 8. Riscos

- **Número animado:** o render pegou "91.4 %" no topo enquanto o card dizia 91.5 (o contador
  ainda animava). Esperar a rede ficar parada ajuda, mas não garante. Página com contador
  animado pode sair com o número do meio da animação.
- **Página renderizada é longa** (33 mil caracteres no PortWatch, o `web_fetch` devolve 8 mil): o
  que está no topo chega, e o resto depende do C4 do saida-grande-plan.md (`web_fetch` guardando
  inteiro).
- **Site que bloqueia headless ou IP de datacenter:** o render falha com motivo e a escada segue
  (jina, arquivos); não cai para o LLM adivinhar.
- **Concorrência com o browser-use** no mesmo Chromium: teto em `render_max_concurrent`.

## 9. Teste (F5)

Prompt (menos de 240 caracteres), na conversa da tarefa no #agenda:

```
olha de novo o portwatch e me diz quem tá na frente
```

O que deve acontecer:
- o diário mostra `web_fetch` na página (via `render`), sem `curl` no JSON;
- a resposta traz o líder que a página mostra (hoje, CGBJ 91,5, com o repo fora do ar);
- com a decisão 3 = sim, o `memory_state` da tarefa muda.

O teste não mede o sinal de casca em outros sites (é a F2). Mandar o id da sessão para eu conferir no diário.

## 10. O que foi feito (26/11), e o que a medição mudou no plano

**F0 (dados, em prod):** `memory_state` da `fa607a45` zerado; o disparo errado das 8:20 (job
`d41af103`) ficou com `texto_literal` "leitura descartada…" e `discarded_reading=true`, para não
entrar como "último resultado" do bloco de memória.

**G1, render (em prod):**
- `docker/neo-browser-agent/app/render.py` + `POST /render` no `app.py`. Chromium pelo **CDP**
  (`websockets`, já na imagem), perfil temporário por render, grupo de processos morto no fim,
  checagem de IP privado (2ª camada). Espera o `networkIdle` (ou `load` + rede quase parada + 1 s),
  confere duas vezes se o texto parou de mudar e devolve o `outerHTML`.
- **Por que CDP e não `--dump-dom`:** a 1ª versão (`--dump-dom --virtual-time-budget`) pegava o
  placar do PortWatch no meio da animação (66.6 e 91.4 no lugar de 91.5). O CDP injeta, antes da
  página, um `requestAnimationFrame` com o horário 10⁷ ms à frente (animação de número nasce no
  valor final) e pede `prefers-reduced-motion`. Três renders seguidos: 91.5 nos três, 3,2–6,6 s.
- `modules/web_search/render.py` (cliente) + `fetch.page_from_dom`: o DOM vira **texto visível**
  (`_texto_visivel_sync`), não matéria. O trafilatura, no DOM renderizado, perdia "91.5", "What
  changed" e "Efforts tracked". Elementos de frase vizinhos (`<b>Playable</b><small>Furthest…`)
  ganham espaço quando o seguinte começa em maiúscula ou um número vem antes de letra.
- A `MemoriaDeVias` NÃO entrou: o `web_fetch` do chat não tem banco. A subida é decidida a cada
  leitura (G2), e o resultado fica no cache do `web_fetch`.

**G2, quando subir (em prod), medido em 54 páginas que o Neo leu em produção:**

| | texto visível direto | vazios com id | o render |
|---|---|---|---|
| portwatch-vi.xyz | 2.200 | 30 | 84% do texto é novo, 245 números novos |
| noticias.uol.com.br | 5.097 | 136 | bloqueado: 293 caracteres |
| letras.mus.br | 4.838 | 36 | bloqueado: 211 caracteres |
| g1, folha, wikipédia | 5–18 mil | 24–36 | quase nada novo |

- Só os vazios não servem (o plano dizia "containers vazios"; dispararia em quase toda notícia).
  Regra: texto visível ≤ `casca_max_texto` (3.000) **e** ≥ `casca_min_vazios` (12) **e** script
  próprio. No corpus, dispara só no PortWatch.
- Custo: a matéria extraída já passando de 3.000 decide sem parse; só 17 das 54 chegam ao parse.
  Mediana 0 ms, p90 12 ms, máx. 39 ms (antes do atalho: 382 ms por página).
- Trava: o render só substitui o direto se trouxer mais texto (`render_descartado` no resultado).
- `js_required` (página sem texto) também sobe, menos PDF sem camada de texto.
- `[web.render]` no `neo.toml` (todos os números acima).

**G3 (em prod):** descrição do `web_fetch` ("pergunta sobre o que o site MOSTRA: leia a PÁGINA, não o
arquivo de dados") e `via=render` no enum.

**G4 (em prod):** `core/workbench/outputs.py`: `list_order` conta a ordem item a item; a forma
mostra `date 2026-11-25 → 2026-11-26 (crescente: o mais novo é o ÚLTIMO, [-1])`; lista fora de
ordem fica calada (o `efforts`, com `assessedAt`, não é série); exemplos com `[-1]`.

**G5 (em prod):** `core/scheduler/task_chat.py` + envoltório no `AIService.process_user_input`
(o corpo virou `_process_user_input_impl`). Turno de chat cuja sessão é a conversa de uma tarefa
com memória recebe o bloco (variante `chat=True`: "o Daniel está falando com você, não é uma
execução"; só escreve `[[STATE]]` se leu a fonte de novo). O `[[STATE]]` da resposta final vira o
`memory_state`, sai do texto e a mensagem salva é acertada (`mark_reply`, `state_via=chat`).

**Testes:** `tests/test_web_fetch_render.py`, `tests/test_json_shape_ordem.py`,
`tests/scheduler/test_task_chat.py` (40). Suíte: 5.541 passam fora de `tests/suporte`.

**Medição: não repetir o erro.** Um script de medição dentro do container do neo-core leu um HTML de
53 MB inteiro e foi morto por memória (o neo-core seguiu `healthy`, mas a flag `OOMKilled` acendeu).
Medição pesada roda num container descartável da imagem, com teto:
`docker run --rm -m 1500m --network none -v …/neo-core:/app:ro -v /tmp/x:/m:ro -w /app --entrypoint python neo-neo-core /m/script.py`.
Os dados do corpus (URLs das conversas) foram apagados no fim.

## 11. A página citada primeiro e o texto da tarefa como pedido dele (26/11, em prod, sem commit)

**O que a sessão `7f84641b` mostrou.** Com o texto curto ("Me diga como está o andamento do port
de GTA VI para PC no PortWatch (portwatch-vi.xyz)…") numa conversa nova, o modelo não chamou o
`web_fetch` nenhuma vez: abriu a nota `portwatch-gta6-monitor` do caderno (reaberta por um chat às
01:18, apesar de fechada em 25/11), cujas entradas ensinavam "tracker.json", fez `curl` no JSON,
leu o `history[-1]` atrasado ("NotNozy lidera"; a página dizia CGBJ 91.5) e gravou mais um snapshot.
E a tarefa das 8:20 nasceu de "deixe um aviso pronto sobre o andamento do gta 6…" (sessão
`260211a5`): o próprio cérebro escreveu "baixe o tracker.json com curl… leia o JSON" no texto.

**Código (geral, sem nome de site):**
- `TurnAuthority` guarda `user_text` e `cited_hosts` (URL ou domínio solto da mensagem, ou do texto
  da tarefa agendada) e `pages_read` (o `web_fetch` anota cada página pedida).
- `core/workbench/page_first.py`: `neo_bash` que baixa (`curl`, `wget`, `requests`, `urllib`,
  `httpx`) de um site citado antes de o turno ter pedido a página volta recusado UMA vez, com
  `web_fetch(url=…)` da página citada. Depois da página, ou do aviso, passa. O arquivo exato que ele
  escreveu passa sempre.
- `core/scheduler/executor.py`: `schedule_create`/`schedule_update` recusam texto de tarefa com
  comando (`curl`, `wget`, `jq`, `neo_bash`, `output_query`, `python -c`, `bash -c`) que ele não
  escreveu neste turno; o erro pede o pedido dele nas palavras dele.
- `tests/test_page_first.py` (12). Suíte: 5.560.

**Dados (com o ok dele):** PKS: apagadas "Tracker PortWatch" (url do JSON), o `data_source:
tracker.json` do "Portwatch VI" (fica a `url` da página) e as três rotinas velhas do PortWatch,
com auditoria (`actor_id=claude_code`). Nota `portwatch-gta6-monitor` arquivada (`done`).

**Fica:** a tarefa `fa607a45` ainda tem o texto com o `curl` no JSON, e o `page_first` deixa
passar o arquivo que o texto cita (é "o que ele escreveu"). Ou o texto muda, ou ele recria a
tarefa com o pedido simples.

**E2E da criação (26/11 14:20, sessão `0f539482`, "deixe um aviso pronto sobre o andamento do gta 6…"):**
a 1ª `schedule_create` veio com "baixar …/data/tracker.json com curl" e foi RECUSADA pela trava; a
2ª gravou o texto simples (tarefa `43197198`, todo dia 08:20, só se mudar). Duas sobras achadas:
- o texto copiou o EXEMPLO da mensagem de erro, que tinha o nome do site: trocado por um molde
  neutro ("me diga como está <o assunto> em <o site que ele citou>…");
- o `curl` e o nome da nota vinham da memória do SISTEMA, injetada em todo prompt:
  `neo-communication-preferences.examples[17]` e `active-projects.items[0]` guardavam o texto antigo
  da tarefa (é a `fai_20261125_56bi`: extração de "preferência" sobre texto de tarefa). Removidos
  os dois itens, com auditoria. Os outros 17 `examples` também são mensagens cruas (continuações de
  job, pedidos longos), não regras: ficam para a `fai_20261125_56bi`.

**"Rodar agora" da tarefa `43197198` (26/11 14:26 e 14:28, sessão `94ed4321`):**
- #1: o `web_fetch` da página foi BARRADO pelo portão ("disparo da agenda, sem ninguém na frente"):
  no turno agendado, `web_fetch` só passa com URL de procedência, e o texto cita o site como
  domínio solto (`portwatch-vi.xyz`), que não contava. O turno pediu aprovação ao Daniel.
  Conserto: `note_user_text` dá procedência à página INICIAL de site citado como domínio solto
  (https/http, com e sem `www.`), só a raiz. Job `d1eed52b` marcado `discarded_reading`.
- #2: o `curl` caiu no `page_first`, cuja mensagem trazia a URL (procedência por resultado de
  tool), e o `web_fetch` passou: "Líder: CGBJ (codec-d/cool_fox), 91.5%", estado salvo. Certo.
- O `mark_reply` da #1 gravou `msg_metadata = [null, {"state_saved": false}]`: o `null` do JSON
  passa pelo `COALESCE` e o `||` vira lista. O `GET /channels/agenda/blocks` caiu em 500
  (`'list' object has no attribute 'get'`). Conserto: `CASE WHEN jsonb_typeof(...)='object'`
  no `mark_reply` e no mover de canal, leitura do canal tolerante, linha reparada.
- Testes: +3 em `tests/test_page_first.py`. Suíte: 5.563.
