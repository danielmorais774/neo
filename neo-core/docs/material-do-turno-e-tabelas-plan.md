# Material do turno e contas sobre tabela

Origem: session-8dd37b6c (28/11/2026). Ele anexou `openrouter_activity_2026-11-28.csv` e
perguntou "quanto foi gastos em cada hora e no total". Zion: `fai_20261128_anwq` e
`fai_20261128_9akr`.

## 1. O que aconteceu (medido no diário)

| Rodada | O que o Neo fez | Problema |
|---|---|---|
| 1 | `fin_statement` + `fin_insights` | a palavra "gastos" carregou a skill `financas` e obrigou uma tool |
| 2 | `file_info` + `file_stage` | ok |
| 3 | `head -2` + pandas (formato, colunas, menor e maior data) | reconhecimento feito à mão |
| 4 | pandas `groupby(dt.hour)` | hora do relógio, sem a data |
| 5 | o mesmo, com −3 h | releu o arquivo inteiro; fuso suposto, sem prova |
| 6–7 | `wm_write`, `web_search` (cotação) | |
| 8 | resposta | tabela 00h, 03h, 06h, 22h, 23h como se fosse um dia só; "as outras 19 horas: zero"; parágrafo sobre o extrato do cartão (PS5) |

Os totais estavam certos (refeitos linha a linha: US$ 0,430711, 276 gerações) e a tabela
crua não entrou no contexto. O fuso também estava certo, mas por sorte: o horário Unix em
`generation_id` (`gen-tts-1795856476` = 09:01:16 UTC) prova que `created_at` está em UTC.

## 2. Defeito → onde → onde mais morde

| Defeito | Onde | Onde mais morde |
|---|---|---|
| Palavra-chave de skill carrega a skill, manda "chame AGORA" e obriga tool, mesmo quando o alvo é o anexo | `ai_service.py` (bloco do autoload, `force_tool_first`) + `library.py` (`autoload_for`, `_match_note`) | e-mail colado com "Prezado cliente" carregou `clientes` e chamou `pks_reveal` 2× (corpus); "soma os gastos dessa planilha"; "quanto paguei nessa fatura.pdf"; qualquer skill que lê dado dele (`financas`, `clientes`, `produtos`, `postgres-neo`, `contato`) |
| A skill gruda na sessão e volta no turno seguinte sem palavra nenhuma | `_touch_active_skill(renew=_kw_match)` | "e só da minimax?" logo depois do CSV |
| `skill_read` libera as tools no meio do turno, mas a guarda contra "registrei sem registrar" não fica sabendo | laço cognitivo (`skill_tool_names` só com as tools do autoload) | qualquer skill aberta pelo `skill_read` |
| "Por hora" agrupado pela hora do relógio (`dt.hour`): mistura dias | código pandas avulso do cérebro | `dt.day` mistura meses, `dt.month` mistura anos; extrato de banco, logs, qualquer série |
| Fuso suposto sem prova | idem | todo export de sistema (UTC) lido como horário local, ou o contrário |
| Arquivo inteiro relido a cada rodada (`pd.read_csv` das 29 colunas) | idem | CSV de algumas centenas de MB estoura o sandbox de 1 GB |
| "Horas zeradas" fora da janela do arquivo | idem | qualquer export que cobre só parte do período |
| `analise_csv.py` cortava em 100 MB sem avisar (última linha podia sair partida) e guardava tudo na memória | `skills/analise-csv/scripts/analise_csv.py` | total de arquivo grande calculado pela skill |

## 3. Conserto 1: material do turno (`core/skills/material.py`)

**Material** = anexo nesta mensagem, ou texto colado com pelo menos
`neo_paste_taint_min_chars` caracteres. Vale também pelas `[skills] material_turnos`
mensagens seguintes da conversa (estado em `extra_metadata["material"]`, como a skill
ativa).

**Skill que lê dado dele** = alguma tool que ela libera é `leitura_privada` na tabela do
portão (`core/authority/risk.py`), contando as `data_*` de quem declara `datasets:`.
O critério é só leitura privada de propósito: `browser_task` é atuação e tiraria a
`compras` do "quanto custa isso?" com a foto do produto. Assim:

| Skill | Lê dado dele? | Com material |
|---|---|---|
| financas, clientes, produtos, postgres-neo, contato | sim | **cede** |
| nota-fiscal (`conferir_cupom`, conta pura), compras, playlists, noticias, imitacao-vozes | não | carrega como antes |

**Ceder** significa:
- não carrega o corpo da skill, não libera as tools sozinho, não obriga tool na 1ª rodada;
- não renova a skill grudada, e uma skill grudada que lê dado dele também cede;
- o aviso do catálogo deixa de ser ordem: "o alvo deste pedido é o anexo desta mensagem;
  só abra a skill com `skill_read` se ele pedir para gravar ou consultar o dado dela";
- a guarda anti-mentira fica armada com as tools da skill que cedeu. E toda skill que lê
  dado dele, aberta pelo `skill_read` no meio do turno, também arma a guarda. É o que
  segura o "registra esses gastos da planilha" sem o carregamento forçado.

Quando palavras de duas skills casam ("confere os gastos dessa notinha" com a foto), só a
que lê dado cede; a `nota-fiscal` continua carregando.

**Com material, nenhuma palavra é ordem (rodada 2, depois do E2E 85ba0ee1).** Ele colou um
e-mail real dos Correios. "produto" e "nota fiscal" vinham do PRÓPRIO e-mail: a `produtos`
cedeu certo, mas a `compras` (que não lê dado dele) carregou com "chame AGORA" e tool
obrigatória. Obrigado a chamar alguma, o Neo fez `email_buscar` 3× e `vault_list` na caixa
pessoal dele para responder "o que esse e-mail quer de mim?". Com material agora:
- a skill que não lê dado dele ainda carrega, mas como **oferta** ("Skill à mão…: use só se
  o pedido precisar dela para tratar o material");
- o aviso do catálogo diz "se a palavra veio do material, deixe a skill de lado";
- `force_tool_first` não liga;
- palavra nenhuma renova a skill grudada.

A `nota-fiscal` com a foto continua indo pela leitura: a ficha do anexo já manda ler antes
de falar.

**As guardas da resposta também sabem do material (rodada 3, depois do E2E 950c4ccc).** No
reteste do e-mail, a rodada 1 saiu certa: resposta direta, sem tool. Duas guardas que leem a
resposta confundiram a descrição do material com o Neo:
- **Anti-alegação-de-download.** O padrão forte `(em|no) anexo` disparou em "imprimir o rótulo
  que está em anexo", que descreve o anexo DO E-MAIL. Ela mandou "PARE: chame file_save AGORA",
  e o Neo foi achar o e-mail na caixa pessoal dele, baixou o rótulo e salvou nos Downloads do
  Mac sem ele pedir. Agora, com material, um gatilho cujas palavras de conteúdo vêm todas do
  material é eco, não entrega (`_eco_do_material`, `_e_eco`). Num anexo, o vocabulário
  "anexo/arquivo" é do arquivo dele.

  Medido em prod: 20 disparos no histórico, 3 em turno com material, os 3 desta sessão e
  falsos. Os outros 17 não mudam. Alegação falsa de verdade ("disponível para download no botão
  abaixo", "segue o arquivo", "pode baixar pelo link") continua pegando com material.
- **Anti-mentira (regressão do 1º conserto).** Armada com as tools da `produtos` (que cedeu),
  ela chamou de mentira um "Salvei agora", dito depois de um `file_save` de verdade. A
  correção mandava refazer, e a trava de "uma vez só" zerava a cada volta do desktop: 3
  `file_save`, 4 `save_generated_file`, 27 rodadas. Agora, com material, nem a skill que cedeu
  nem a que veio como oferta armam a guarda. O `skill_read` de uma skill que lê dado dele ainda
  arma.

**Medição no corpus de produção (28/11, 1095 sessões, 464 ativações por palavra-chave):**
o classificador nunca preenche `skill_name` para as skills da biblioteca (464 de 464
nulos), então ele não serve de sinal. 1 ativação tinha anexo (este caso). Outras do mesmo
tipo vieram de colagem (e-mail com "Prezado cliente" → `clientes` → `pks_reveal` 2× e
`solicitar_dado` 2×).

## 4. Conserto 2: contas sobre tabela (`skills/analise-csv/scripts/tabela.py`)

Usa só a biblioteca padrão, mais o openpyxl para `.xlsx` (está no sandbox). Lê em fluxo:
a memória depende do número de grupos. Medido: 1 milhão de linhas (73 MB) em 4,3 s e
30 MB de RSS no Mac; os números batem com uma conta independente.

- `perfil ARQ --fuso …`: tipo de cada coluna, mín/máx/soma ou valores mais comuns, o fuso
  da coluna de data **com a prova** (horário Unix noutra coluna da linha que bate com a
  data em ≥ 90% das linhas conferidas, em degraus de 15 min) e a janela no horário dele.
  Sem prova, diz que não sabe. Tem teto de tempo (sai PARCIAL) e de caracteres (corta
  colunas do meio, nunca o fuso nem o comando).
- `agrupar ARQ --por COL:periodo --soma COL …`: o período é o instante truncado COM a data
  (`27/11/2026 22h`). `hora_do_dia` e `dia_da_semana` existem, mas o rótulo diz que somam
  todos os dias. Agrupar uma coluna de data sem período é recusado. Sobre o fuso:
  - a prova vence o `--fuso-origem` chutado, a não ser com `--forcar`;
  - sem prova e sem `--fuso-origem`, não converte e avisa.

  A saída traz a janela, as horas e dias **dentro dela** sem nenhuma linha, a conferência
  (cada linha entra num grupo, então a soma fecha com o TOTAL) e as linhas sem data ou sem
  número, contadas. Também aceita `--filtro`, `--media/--min/--max`, `--max-grupos` (com
  "… N grupos omitidos" somado) e `--json`.
- O `file_stage` de CSV/TSV/XLSX (`core/files/stagers.py`) roda o perfil no sandbox e manda
  junto, no horário do usuário (`scheduler_timezone`). Se o perfil falhar, o stage segue.
- A ficha do anexo de tabela ganha uma dica (`_DICAS_POR_FORMATO_DE_ANEXO`, a mesma tabela
  que já fazia a do `.docx`).
- `analise_csv.py` virou um repasse para o `tabela.py perfil`. A skill foi para a
  `version: 2`.
- **`--tambem-por` (rodada 2, depois do E2E 7ca3d2a6).** No "e só da minimax?" o Neo
  acertou o `--filtro`, mas voltou ao pandas com `dt.hour` porque queria hora, provedor e
  app de uma vez. O `agrupar` só fazia uma quebra por chamada. Agora `--tambem-por COL`
  (repetível) dá outra tabela na mesma leitura, com o mesmo filtro e as mesmas medidas.

Não entra nada no prompt fixo: o perfil e a dica só aparecem quando há tabela.

## 5. Constantes (`config/neo.toml`)

- `[skills] material_turnos = 3`
- `[tabela] perfil_ao_materializar = true`, `perfil_tempo_max_s = 20`, `perfil_max_chars = 4000`

## 6. Testes

- `tests/skills/test_material_do_turno.py`: regra pura, biblioteca com as skills reais (o
  caso, a skill grudada, nota-fiscal e compras seguem, palavra mista, e-mail colado,
  aviso condicional), estado na sessão, dica do anexo, `skill_read` armando a guarda.
  Sem o patch do `ai_service.py`, 4 deles falham.
- `tests/skills/test_tabela.py`: o caso (rótulos com data, prova do fuso, buracos, janela),
  `hora_do_dia`, recusa sem período, fuso sem prova, fuso informado, prova contra chute,
  fuso no texto, número de 10 dígitos que não é prova, CSV brasileiro, categoria com teto,
  filtro, perfil (parcial, teto de caracteres), 100 mil linhas.
- `tests/files/test_stage_perfil_da_tabela.py`: perfil no stage, PDF sem perfil, falha não
  derruba, desligado no toml.
- `.xlsx` testado no sandbox com uma planilha sintética: linha em branco antes do
  cabeçalho, data e número tipados, abas.

## 7. E2E

1. **O caso.** Conversa nova, anexar o mesmo CSV, mandar `quanto foi gasto em cada hora e
   no total?`. Esperado:
   - nenhuma tool `fin_*`;
   - `file_stage` com PERFIL e depois um `agrupar` por `created_at:hora`;
   - resposta com 27/11 22h, 27/11 23h, 28/11 00h, 03h e 06h, a janela e o fuso;
   - nada de extrato, nada de "19 horas zero".

   No diário: "Skill cedeu ao material".
2. **A sequência.** Na mesma conversa: `e quanto foi gasto só com a minimax?`. Esperado:
   material herdado, nenhuma `fin_*` e um `agrupar` com `--filtro`.
3. **A mesma classe, outra situação.** Conversa nova, colar um e-mail longo (≥ 240
   caracteres) com "Prezado cliente…" e perguntar `o que esse email quer de mim?`.
   Esperado: `clientes` não carrega, nenhuma `pks_reveal` ou `data_*`.
4. **O que não pode quebrar.** `quanto gastei esse mês?` sem anexo carrega a `financas` e
   chama `fin_statement`, como antes.

### Resultado do E2E (28/11, 13:47–13:53 UTC)

| Teste | Sessão | Resultado |
|---|---|---|
| 1. CSV + "quanto foi gasto em cada hora e no total?" | 7ca3d2a6 #1 | ✅ zero `fin_*`, "Skill cedeu ao material", PERFIL no stage, `agrupar --por created_at:hora`, resposta com 27/11 22h…28/11 06h, janela, fuso provado, buracos explicados. 5 rodadas, 17 s (antes: 8, 38 s) |
| 2. "e quanto foi gasto só com a minimax?" | 7ca3d2a6 #2 | ⚠️ material herdado ✅, zero `fin_*` ✅, números certos (conferidos), mas o 3º passo foi pandas com `dt.hour` → `--tambem-por`. ❌ disse "esse CSV veio de outra conversa": ver §8 |
| 3. e-mail colado (Correios) | 85ba0ee1 | ⚠️ `produtos` cedeu ✅, resposta boa, mas `compras` carregou com tool obrigatória → 4 tools à toa no e-mail dele → "nenhuma palavra é ordem" |
| 4. "quanto gastei esse mês?" sem anexo | cb410529 | ✅ `financas` carregou, `fin_balances` + `fin_insights`, como antes |

| reteste e-mail | 950c4ccc | rodada 1 ✅ (sem tool, resposta certa); depois duas guardas confundiram o material → rodada 3 |
| reteste CSV + "por hora, por provedor e por app" | 948286ca | ✅ um `agrupar` com `--tambem-por` e `--filtro`, números certos, sem pandas (leu o `--help` antes) |

## 8. Fora deste conserto

- **Aviso de origem falso** (`core/files/ledger.py`, `nota_de_origem`). Ele anexou de novo um
  CSV com o mesmo nome de um de outra conversa (8dd37b6c). O aviso casa pelo NOME do arquivo
  dentro do comando, contra os documentos de outras conversas, sem ver que ESTA conversa
  também tem um documento com esse nome (e o mesmo caminho no sandbox). Resultado: "⚠ ORIGEM…
  é de OUTRA conversa" 8×, e o Neo disse a ele que o arquivo não tinha sido anexado nesta
  sessão. Conserto proposto: nome ou caminho que também é de um documento desta conversa não
  acusa origem externa.
- **Guarda de "uma vez só" recomeça a cada volta do cliente.** `lie_retried` e
  `download_claim_retried` são do laço; cada `tool_result` do desktop abre um laço novo e
  zera as travas. Foi o que transformou um falso positivo em 27 rodadas na 950c4ccc.
- **Colagem como anexo (sugestão dele, 28/11).** O desktop já guarda os pedaços colados
  (`pastedChunksRef` em `Chat.tsx`), mas manda só a contagem (`pasted_chars`). Mandando os
  pedaços, o core separa a fala dele do material: palavra-chave e classificador olham só a
  fala, e o material vai num bloco próprio (ou num `colagem.txt` no catálogo). Exige mexer no
  desktop (TS + Rust).
- **Caderno de outra conversa lido primeiro.** Nos testes 1 e 2, a 1ª tool foi `wm_read` da
  nota `gasto-openrouter-por-hora` da 8dd37b6c, que ainda traz a conta velha ("demais horas
  0"). Desta vez ele refez certo; a nota velha continua lá.

- **Tool obrigatória em falso positivo de palavra-chave, sem material.** Exemplo do corpus:
  discussão sobre CLT com "salário" acabou chamando `get_weather` e `wm_write`. O
  `force_tool_first` obriga *alguma* tool quando a palavra é de outro assunto. Exige outro
  desenho (forçar só as tools da skill, ou checar depois em vez de forçar antes).
- `noticias` com texto colado continua carregando (não lê dado dele); pode resumir as
  notícias do dia no lugar do texto colado. Sem caso no corpus.
- O cérebro ainda pode escrever pandas avulso; o perfil e a dica tornam o `agrupar` o
  caminho mais curto, sem proibir o outro.
