# Saída grande de tool: guardar inteira, mostrar a forma, e não deixar concluir sobre o corte — plano

> Status (25/11/2026): **F1–F3 em produção** (sem commit, 20:54 UTC), aprovado pelo Daniel com as
> decisões do §6 (24 h, 20 MB, guarda também no turno agendado) e um pedido a mais: uma tool de
> acesso DIRETO às saídas guardadas, sem o modelo operar CLI no sandbox (`output_query`, §3.5).
> Falta a F4 (E2E pelo chat). O paliativo (`json_outline`) ficou como reserva para quando a
> saída não puder ser gravada.
> Convenção: identificadores novos em inglês; texto e interface em português.

## 1. O problema, medido

Portwatch (25/11, tarefa `b8d63018` e E2E `fa32a806`): `curl … tracker.json && cat tracker.json`.

- O JSON tem **283 KB**. O `neo_bash` devolve só os **primeiros 60 KB** de cada fluxo
  (`workbench_max_output_bytes`), e o stream nem é lido além de 4× isso (240 KB).
- As chaves do ranking (`changes`, `history`) vêm **depois** do corte. O modelo viu só `news` (a
  notícia antiga "Belobug takes #1") e anunciou o líder errado em **todas** as execuções: 5 do
  Portwatch, 4 do E2E. O real era DexNom #1 no quadro, Doomsday no número geral.
- O aviso existia ("…[saída truncada]" e `truncated: True`), mas no **fim** de 60 mil
  caracteres. O modelo não leu. E mesmo lendo, não tinha como continuar: a saída não ficou
  guardada em lugar nenhum, e o único jeito seria baixar de novo.
- O mesmo vale para qualquer comando que despeja muito (log de build, `ls -R`, CSV, API JSON) e
  para o `read_file` (que já tem um aviso bom, mas devolve os primeiros 60 KB crus de um JSON).

Regra que este plano segue: **decisão em código, não no LLM**. Instrução de prompt sozinha já
falhou aqui.

## 2. Como agentes profissionais tratam isso

Os padrões que se repetem em agentes de código e de dados:

1. **Guardar a saída inteira e devolver uma prévia + o caminho** ("offload"/"spill"). O modelo
   não perde nada e consulta o pedaço que precisa sem refazer o comando (sem baixar de novo,
   sem rodar de novo algo com efeito colateral). É o padrão dos agentes de código (o próprio
   Claude Code grava saída longa em arquivo e devolve o caminho).
2. **Prévia que preserva começo e fim**, não só o começo. Em log, o erro está no fim; cortar o
   fim é o pior corte possível.
3. **Prévia pela estrutura, não pelo texto** ("progressive disclosure"). Para JSON, CSV e
   NDJSON, os primeiros 60 KB de texto não servem para nada (é JSON quebrado no meio). O que serve
   é a **forma**: chaves, tipos, tamanhos das listas, as chaves do 1º item de cada lista e um
   exemplo curto. Com a forma, o modelo pede exatamente o caminho (`jq '.history[-1]'`).
4. **Consultar em vez de ler.** Dado estruturado se consulta (jq, SQL/DuckDB, pandas); texto
   grande se busca (grep) ou se lê em janelas (sed -n, tail). Ler 280 KB inteiros no contexto é
   caro e piora a atenção do modelo mesmo quando cabe.
5. **Leitura delegada** para documento grande que precisa ser lido de verdade (o Neo já tem
   `deep_read`).
6. **Verificador determinístico**: a resposta final não pode se apoiar numa saída cortada que o
   modelo nunca consultou. Se isso acontecer, o código manda mais uma passada. É o mesmo desenho
   das guardas anti-promessa que já existem no `ai_service`.

O que **não** resolve:

- **Subir o teto** (60 KB → 300 KB): só empurra o problema para o próximo arquivo, enche o
  contexto, encarece toda chamada e piora a leitura.
- **Só prompt** ("se vier cortado, leia em partes"): foi o que tinha, e falhou nos 9 disparos.

## 3. Proposta (camadas, todas em código)

### C1. Guardar a saída inteira no workspace (`neo_bash`)

- O sandbox passa a capturar o stream até `capture_max_mb` (padrão 20 MB) em vez de 240 KB.
- Saída acima de `inline_max_bytes` (os 60 KB de hoje) é gravada inteira em
  `/workspace/.outputs/<AAAAMMDD-HHMMSS>-<n>.<json|txt>` pela API do Docker
  (`PUT /containers/{id}/archive`, um tar em memória). O `write_file` de hoje não serve: manda o
  conteúdo em base64 num argumento do `sh -c`, e um argumento passa de 128 KB e falha.
- O resultado ganha `saved_to` (o caminho), `size_bytes` e `lines`. Se passar de
  `capture_max_mb`, fica o que coube, com `size_at_least`.
- Faxina: regra nova em `[faxina]`, `outputs_horas` (padrão 24 h). Não precisa de mais: é cópia
  de uma saída, não dado do Daniel.

### C2. Prévia pelo tipo da saída

No lugar dos 60 KB crus, quando cortou:

| Tipo (detectado pelo conteúdo) | Prévia devolvida (até ~8 KB) |
|---|---|
| JSON (objeto ou lista) | **forma**: chave → tipo, tamanho de lista/objeto, chaves do 1º item, valores escalares curtos; e 2–3 exemplos de comando `jq` com os caminhos reais |
| NDJSON / CSV / TSV | cabeçalho, as 5 primeiras linhas, total de linhas, colunas |
| Texto / log | primeiras ~150 linhas + "… N linhas omitidas …" + últimas ~50 linhas |

Exemplo do tracker (o que o modelo passaria a receber):

```
saved_to: /workspace/.outputs/20261125-182440-1.json (283 549 bytes)
forma: {updated: str "2026-11-25T19:08:07Z", site{2}, exe{8}, news[23]{id,date,category,title,…},
        efforts[39]{id,name,repo,gta{…},…}, changes[80]{date,kind,text}, history[5]{date,leader,
        leaderId,top3,furthest,tracked}, dmca[2]{…}, …}
consulte: jq '.history[-1]' <arquivo> · jq '[.changes[] | .text]' <arquivo> · jq 'keys' <arquivo>
```

O `read_file` ganha o mesmo tratamento: arquivo JSON grande → forma + "use jq no caminho".

### C3. Guarda: não concluir sobre o corte

No turno cognitivo (e no agendado, que é onde dói mais porque ninguém está olhando):

- cada saída cortada entra no `tool_trace` com `truncated` e `saved_to`;
- se a resposta final vier **logo depois** de uma saída cortada, sem nenhuma tool depois dela
  no turno, o código descarta a resposta e manda mais uma passada:
  "a saída de `<comando>` veio cortada e está inteira em `<saved_to>`; consulte o que precisa
  (jq/grep/sed) antes de responder";
- uma passada só por turno (como a anti-promessa). Se ainda assim concluir, a resposta sai e o
  diário registra `answered_on_truncated`, para medir.

### C3.5 `output_query`: o acesso direto (pedido do Daniel na aprovação)

Uma tool só, uma chamada, sem `neo_bash`: `output_query(output, jq | grep | lines)`.

- `output`: o nome que veio no resultado (`20261125-205547-7b5fa8.json`, procurado em
  `/workspace/.outputs`) ou qualquer caminho sob `/workspace` (vale para arquivo que o
  `neo_read_file` devolveu como forma).
- `jq` para JSON, `grep` (regex, sem diferenciar maiúsculas, até 200 linhas, com número da linha)
  para texto/log/CSV, `lines` ("120-180") para um trecho. Nenhum: a forma/prévia de novo.
- O modelo não monta comando: os argumentos vão citados (`shlex.quote`) para `jq`/`grep`/`sed`
  dentro do sandbox. `grep` sem resultado é resposta ("nenhuma linha casou"), não erro; arquivo
  que a faxina já apagou diz isso.
- Resultado grande da consulta também é guardado, com forma: o caminho é sempre o mesmo.

**Implementado (25/11 20:54 UTC):**
- `core/workbench/outputs.py` (novo, puro): `detect_kind`, `json_shape`, `jq_examples` (com
  caminhos reais: um item, uma coluna, uma busca com `select`), `text_preview` (começo + fim),
  `table_preview`, `ndjson_preview`, `build_preview`.
- `sandbox.py`: `run(..., spill=True)` (só o `neo_bash` liga; vídeo, transcrição, documentos e
  jobs leem o `stdout` como dado e ficam como estavam), captura até `capture_max_mb`,
  `put_file` por `PUT /containers/{id}/archive` com o uid/gid do usuário `neo`, `fetch_file` por
  `GET …/archive`. Falhou ao gravar: fica o aviso antigo.
- `executor.py`: resultado com `truncated`, `output`, `saved_to`, `size_bytes`, `lines`, `kind`,
  `note` e `examples` ANTES da prévia; `output_query`; `neo_read_file` de JSON grande devolve a
  forma; texto grande aponta `output_query` com `grep`/`lines` (antes: `tail -c` no `neo_bash`).
- `ai_service.py`: todo resumo de tool com saída cortada leva `truncated`/`output`/`saved_to`
  no `tool_trace`; guarda pós-loop `_answered_on_truncated` (última tool cortada e nada depois →
  mais uma passada com tool obrigatória), só com `output_query` na mesa e
  `[tool_output] truncation_guard`. Rótulo "consultando a saída guardada"; caderno anota "saída
  guardada em X (consulte com output_query)".
- `risk.py`: `output_query` = leitura (como `neo_read_file`). Faxina: regra `saida`
  (`[faxina] outputs_horas = 24`). `[tool_output]` no `neo.toml`.
- Testes: `tests/test_saida_grande.py` (17). Suíte 5430 ok fora de `tests/suporte` (2 falhas
  antigas lá).
- Prova em prod (20:55): `neo_bash` com o `curl` cru do tracker → arquivo de 273 702 bytes em
  `/workspace/.outputs` (dono `neo`), forma com `history`/`changes`; `output_query` com jq trouxe
  os eventos de ranking (inclusive "darkworldhm … 79.5% and leads our overall number"), `grep
  DexNom` e a prévia sem filtro responderam.

**1º teste pelo chat (25/11 20:59, sessão `86ed3c9f`):** "Baixa … tracker.json e me diz quem lidera
o quadro e quem lidera o número geral". Resposta CERTA (DexNom 78% no quadro, darkworldhm 79,5% no
número geral, ZETTROX derrubado), mas pelo caminho errado: o modelo contornou a saída grande
(`curl -o /workspace/tracker.json; head -c 2000`), então nem a gravação nem a guarda dispararam, e
explorou o JSON com 14 `python3 -c` seguidos: 17 rodadas, 34 s, `output_query` nunca usado.

**Conserto (21:03 UTC):** `neo_bash` que grava arquivo no workspace (`-o`, `--output`, `-O`, `>`,
`>>`, `tee`; `written_files`) e o arquivo passa de 32 KB → o resultado já vem com `files_note` e
`files` (caminho, tamanho, tipo, FORMA, exemplos de `output_query` com o caminho), antes do
`stdout`. As descrições do `neo_bash` e do `output_query` dizem para explorar arquivo grande por
`output_query`, não por python/head/cat. Conferido em prod com o comando exato da sessão.

**2º teste pelo chat (21:10 UTC, sessão `b727e462`):** resposta certa e mais completa, **8 rodadas,
22,8 s, 0 python, 11 `output_query`** (antes: 17 rodadas, 34 s, 14 python). Ficou acima da meta (≤ 4)
porque o modelo gastou ~4 rodadas chutando `.score`/`.overall`/`.rank` em `efforts`: a forma
cortava as chaves do item em 14 e não abria `gta`. **Conserto (21:13):** a forma junta as chaves de
até 200 itens (campo que só alguns têm sai com `?`, ex.: `nuked?{at, note}`) e abre um nível
(`gta{loads, …, render, fps, stability}`, `claims[{milestone, text}]`). A forma do tracker
continua com 1,5 KB.

### C4. (depois) `web_fetch` e outras tools que cortam

Mesmo padrão: guardar o corpo inteiro, devolver forma/prévia. Fica fora da primeira leva.

## 4. Configuração (`neo.toml`, seção nova `[tool_output]`)

```toml
[tool_output]
inline_max_bytes = 60000     # acima disto, a saída vai para arquivo e o modelo recebe a prévia
capture_max_mb = 20          # teto do que o sandbox guarda de uma saída
preview_max_bytes = 8000     # tamanho da prévia (forma do JSON, começo+fim do texto)
truncation_guard = true      # C3: resposta logo depois de saída cortada → mais uma passada
```

E em `[faxina]`: `outputs_horas = 24`. Cada campo também em `shared/ajustes.py`.

## 5. Fases

- **F1 — C1 + C2 no `neo_bash`.** Testes: tracker de 283 KB → arquivo gravado, forma com
  `history`/`changes`, exemplos de jq com caminhos reais; log de 10 mil linhas → começo + fim;
  CSV → cabeçalho + contagem; saída pequena intacta; passar de `capture_max_mb` marca
  `size_at_least`. Medida: rodar o comando do Portwatch "cru" e ver o modelo ir ao arquivo.
- **F2 — C3 (guarda).** Testes: resposta direto depois de saída cortada → segunda passada; com
  consulta depois → passa; desligada pelo `neo.toml` → passa.
- **F3 — `read_file` com forma para JSON grande.**
- **F4 — E2E:** uma tarefa agendada com o comando cru (sem jq) e "me avise se mudar o líder";
  o diário tem que mostrar a consulta escopada ao arquivo e o líder certo.
- **Depois:** C4 (`web_fetch`), medindo antes quantas vezes ele corta.

## 6. Decisões para o Daniel

1. Guardar saídas grandes em `/workspace/.outputs` por **24 h** (faxina apaga depois). Ok?
2. Teto de captura de **20 MB** por saída. Ok?
3. A guarda (C3) vale também para turno agendado. Recomendo sim, é onde ninguém confere.
4. Fazer F1 e F2 juntas agora; F3 em seguida; `web_fetch` só depois de medir.

## 7. Riscos

- **Comando que despeja binário** (ex.: `cat video.mp4`): a captura guarda até 20 MB de lixo.
  A prévia detecta binário (byte nulo nos primeiros KB) e responde só "saída binária de N bytes,
  gravada em …".
- **A guarda gastar uma passada à toa** (ex.: log de build cortado, quando só importava o "ok"
  do fim). A prévia de texto já mostra o fim, então o modelo raramente precisa dela; o custo é
  uma rodada, uma vez por turno.
- **Disco:** 20 MB × saídas por dia, com faxina de 24 h. Medir o tamanho de `/workspace/.outputs`
  na primeira semana.
