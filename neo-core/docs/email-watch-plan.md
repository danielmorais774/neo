# Vigia de e-mail com regras em texto (`email-watch`)

> **Estado (09/12/2026)** — as seis fases têm código no workspace. A migração
> `ew1a2b3c4d5e` foi aplicada e as duas caixas têm baseline. O Daniel autorizou
> antecipar a virada. O novo vigia está em `on` e o anterior foi desligado no
> mesmo salvamento. O chamado sintético do Forno Azul chegou a ficha pronta.
>
> **Origem:** conversa de 09/12 sobre o vigia do suporte (`fai_20261209_529d`). O Daniel quer
> decidir em texto quais caixas têm vigia e o que o Neo faz com cada e-mail, sem escrever código
> a cada regra nova. Nas palavras dele: "como se fosse uma skill na qual você só comenta e o Neo
> aprende a usar daquela forma". Exemplo dele: `[vigia][conta5@example.com] sempre me
> avisa em qualquer email`. Os nomes técnicos ficam em inglês.

## 1. Objetivo

1. **Quais caixas têm vigia e o que fazer com cada e-mail ficam escritos num `.md`**, em
   português livre, editável pela aba Skills do neo-panel e pela conversa.
2. **O código fica pequeno e fixo:** ler a caixa, perguntar às regras, executar uma ação de uma
   lista fechada e registrar o que fez e por quê.
3. **Toda decisão cita a linha do arquivo que a justificou.** Quando o Neo errar, o Daniel vê qual
   linha levou ao erro e corrige o texto, não o código.
4. **O vigia do suporte de hoje vira uma seção do arquivo.** O fluxo do chamado (triagem,
   coder, revisor, merge) continua igual.

O que este plano não promete: que uma regra vaga ("e-mail importante") dê sempre a mesma resposta.
§7 diz como isso é medido e contido.

## 2. O que existe hoje

| Fato | Onde | Consequência para o plano |
| --- | --- | --- |
| O vigia olha UMA caixa, a do `[suporte] credencial`, só as não lidas, e abre um job `chamado` por e-mail | `core/suporte/vigia.py` | Vira a ação `support_ticket` (§3.3). O laço passa a ser de todas as caixas do arquivo |
| E-mail automático (`Auto-Submitted`, `List-Unsubscribe`, `noreply`...) é pulado em código | `envio_automatico` em `core/mailbox/client.py` | Passa a ser um FATO entregue às regras (D2) |
| O que já foi visto mora nos próprios jobs `chamado` (`spec_json.chave = caixa:uid`) | `vigia.py` | Não serve quando a ação não cria job (`ignore`, `notify`). Precisa de tabela (§3.5) |
| O cofre resolve caixa por RÓTULO, não por endereço | `MailboxToolExecutor._resolve_box` em `core/mailbox/tools.py` | Falta procurar a credencial `email` pelo campo `address` (§3.1) |
| A caixa do suporte é tirada da escolha sem rótulo das tools de e-mail | `_sem_a_caixa_reservada` | Continua lendo `[suporte] credencial`; nada muda nisso |
| Skills `SKILL.md` recarregam sozinhas pelo mtime, e a aba Skills do neo-panel já edita o corpo | `core/skills/library.py`, `neo-panel/src/SkillsPanel.tsx` | O arquivo de regras é uma skill. Não precisa de tela nova para editar |
| `discovery` aceita `always`, `keyword`, `oculta` | `_DISCOVERY_MODES` | A skill entra no catálogo do cérebro só quando o assunto é vigia de e-mail |
| Detector de injeção em código: 2+ grupos de sinal = suspeito, sem chamar o modelo | `sinais_de_injecao` em `core/suporte/triagem.py` | Reaproveitado como trava (§3.4, T2) |
| Aviso pela ilha da notch e popup, bloco próprio no #geral | `core/suporte/painel.py` (`aviso`), `core/channels/keys.py` | O `notify` usa o mesmo caminho, com bloco `email:<caixa>:<dia>` |
| Turno cognitivo sem ninguém na frente, com `unattended` e principal de agenda | `_run_prompt` em `core/scheduler/runners.py`, `turno_de_fundo` em `core/authority/turn.py` | A ação `task` roda por esse trilho (§3.3) |
| O portão já barra `claude_task` em turno contaminado, de agenda e de fora | `core/authority/gate.py` | A mesma regra barra a mudança de regras de e-mail (§3.6) |

## 3. Desenho

### 3.1 O arquivo

`neo-core/skills/email-watch/SKILL.md`. Exemplo:

```markdown
---
name: email-watch
description: >
  Regras do vigia de e-mail: quais caixas o Neo vigia e o que faz com cada e-mail que chega.
  Leia para mostrar, explicar ou mudar uma regra.
keywords: [vigia, email-watch, regra de e-mail]
kind: tool_backed
discovery: keyword
tools: [email_watch_rule_add, email_watch_rule_remove]
enabled: true
version: 1
---

# Vigia de e-mail

Cada seção `[watch][endereço]` liga o vigia numa caixa do cofre. Cada linha com `- ` é uma regra.
Uma regra específica vence uma geral.

## [watch][conta5@example.com]
- Sempre me avisa de qualquer e-mail.
- Nota fiscal que chegar: coloca na planilha de contas e me avisa.
- Newsletter e propaganda: ignora.

## [watch][conta6@example.com]
- E-mail de cliente sobre o site ou um pedido: abre um chamado de suporte.
- Aviso automático do Google ou da OpenAI: ignora.
```

**Gramática (o que o código lê; o resto é texto livre):**

- **Seção:** `## [watch][<endereço>]`. O endereço tem de bater com o campo `address` de uma
  credencial `email` do cofre, sem diferença de maiúsculas. Sem credencial, a seção é pulada e o
  #geral recebe um aviso uma vez: "a caixa X está no email-watch mas não está no cofre".
- **Desligar uma caixa:** apagar a seção ou trocar `[watch]` por `[watch-off]`.
- **Regra:** cada linha que começa com `- ` dentro da seção. O código numera as linhas (1, 2,
  3...) só para a citação. O texto é do Daniel e vai ao modelo como está.
- **Texto solto dentro da seção** (fora de `- `) entra como contexto da seção, sem número.
- **Tudo fora de uma seção `[watch]`** é instrução para o cérebro e não vai para a decisão.

O vigia lê o arquivo pela `SkillLibrary` (mesmo hot-reload), independente do `enabled` da skill.
Quem liga e desliga o vigia inteiro é `[email_watch] enabled` no `neo.toml` (§4). Cada decisão
grava o sha256 da seção (`rules_hash`), para saber com qual versão das regras ela foi tomada.

### 3.2 O laço (`core/email_watch/loop.py`)

No `add_periodic` do JobManager, como o vigia de hoje. A cada varredura:

1. lê as seções `[watch]` ativas;
2. para cada caixa: resolve a credencial pelo endereço e lê os e-mails da janela
   (`list_inbox`, com `unread_only = (read_scope == "unread")`, D3);
3. tira os já vistos (tabela `email_watch_seen`, §3.5);
4. aplica as travas que vêm ANTES do modelo (T1, T2);
5. se sobrou algum e-mail, faz UMA chamada de decisão para a caixa, com até `max_per_sweep`
   e-mails (§3.4);
6. valida a resposta, aplica as travas que vêm DEPOIS (T3–T5) e executa as ações;
7. grava cada e-mail em `email_watch_seen` com a ação, as linhas citadas e o `rules_hash`.

Sem e-mail novo, não há chamada de modelo. Uma caixa que falha (senha, IMAP) avisa uma vez e
não derruba as outras.

**Primeira varredura de uma caixa nova:** tudo o que estiver na janela entra em
`email_watch_seen` como `baseline`, sem ação. Sem isso, ligar o vigia no Gmail pessoal
dispararia 24 horas de e-mails de uma vez.

### 3.3 As ações (lista fechada)

| Ação | O que o código faz | Efeito para fora? |
| --- | --- | --- |
| `ignore` | nada; fica só o registro | não |
| `notify` | aviso no bloco `email:<caixa>:<dia>` do #geral e, se a regra pedir, na ilha da notch ou no WhatsApp (`where`: `geral`, `notch`, `whatsapp`). O texto é uma linha escrita pelo modelo e limpa pelo código (sem controle, cortada) | não |
| `notify` com `detail = summary` | o mesmo, com um resumo do e-mail em vez de uma linha | não |
| `support_ticket` | cria o job `chamado` com o mesmo `spec_json` de hoje (`chave`, `caixa`, `uid`, `de`, `assunto`, `repo_*`). O `runner.py` e a triagem não mudam | depende do fluxo do chamado, que já tem seus portões |
| `task` | cria um job que roda um turno do Neo pelo trilho da agenda (`_run_prompt`): a instrução é o TEXTO DAS LINHAS CITADAS, e o material é a referência do e-mail (caixa + uid), que o turno lê com `email_ler`. `unattended`, principal de agenda, turno contaminado assim que lê o e-mail | sim, e todo efeito para fora passa pelo portão (card) |

Uma decisão pode juntar `notify` com `task` ("coloca na planilha e me avisa"). `ignore` não se
junta com nada.

O `task` é o que dá a versatilidade: "nota fiscal → planilha de contas" usa as skills que já
existem (`nota-fiscal`, planilha) sem código novo. O que o `task` faz é limitado pelo que o
cérebro pode fazer num turno sem ninguém na frente, e não pela lista de ações do vigia.

### 3.4 A decisão (`core/email_watch/decide.py`)

**Entrada, por caixa:**

- as linhas numeradas da seção e o texto solto dela (do Daniel, confiável);
- por e-mail, em bloco delimitado e marcado como conteúdo de terceiro:
  - remetente, assunto e data, limpos e cortados como em `vigia._limpo`;
  - `automatic` (o motivo de `envio_automatico`, ou vazio);
  - os nomes dos anexos;
  - o começo do corpo (`snippet_chars`);
  - os sinais de injeção (`sinais_de_injecao`).

**Saída, em JSON:** para cada e-mail, `{id, actions: [...], lines: [n...], where?, text?,
detail?}`.

**O código confere:**

- cada ação está na lista fechada;
- cada linha citada existe NAQUELA seção;
- `task` e `support_ticket` têm pelo menos uma linha citada;
- `ignore` está sozinho.

O que não passa vira `fallback_action` (`notify` por padrão), com a nota "a decisão veio
inválida". JSON quebrado, prazo estourado ou modelo fora do ar também caem no `fallback_action`.
Nenhum e-mail some sem registro.

**Modelo:** o papel `email_watch` no catálogo de LLM usa `z-ai/glm-5.3-flash`
via OpenRouter. O limite `openrouter_max_price_per_million` vale para entrada e
saída, tanto na classificação quanto no resumo para a ilha.

**Travas em código (não dependem do arquivo):**

- **T1:** e-mail da própria caixa ou resposta automática nossa → pulado antes do modelo, como hoje.
- **T2:** 2+ grupos de sinal de injeção → nem vai ao modelo. Vira `notify` com a marca
  "suspeito", em linha escrita pelo código.
- **T3:** 1 grupo de sinal → `task` e `support_ticket` são trocados por `notify` com a marca
  "suspeito". A triagem do suporte já trata o caso de 1 sinal; aqui o vigia é mais rígido porque
  o `task` não tem triagem.
- **T4:** teto de `task` por caixa por dia (`max_tasks_per_day`). Passou do teto, vira `notify`
  com "teto de tarefas do dia".
- **T5:** `ignore` em e-mail de pessoa (não automático) cita a linha no registro. Se o Daniel
  quiser, o resumo do dia conta os ignorados (fora da primeira versão; §9).

### 3.5 A tabela `email_watch_seen`

`(mailbox, uid, uidvalidity, seen_at, decision, actions, lines, rules_hash, model, job_id,
note)`, com chave única `(mailbox, uidvalidity, uid)`.

- serve de memória do que já foi visto (substitui a leitura das chaves dos jobs `chamado`);
- serve de diário: a lista "últimas decisões" do painel (F5) e as medições saem dela;
- não guarda corpo nem assunto. Assunto e remetente só aparecem no aviso e no job, como hoje.

**Migração do suporte:** na F2, as chaves `caixa:uid` dos jobs `chamado` existentes entram como
`baseline`, para nenhum chamado antigo reabrir.

### 3.6 Mudar as regras pela conversa (F4)

Duas tools, destravadas pelo `skill_read("email-watch")`:

- `email_watch_rule_add(mailbox, line, after?)`: acrescenta uma linha na seção. Cria a seção
  se a caixa estiver no cofre.
- `email_watch_rule_remove(mailbox, line_number)`: remove uma linha.

**O portão trata as duas como o `claude_task`:** recusa em turno contaminado, de agenda e de fora.
Uma regra só nasce de uma mensagem do Daniel, nunca de um e-mail, de uma página lida ou de um
`task` do próprio vigia.

**Antes de gravar, o card mostra a linha e a seção.** Exemplo: "Vou acrescentar em
`conta6@example.com`: '- LinkedIn: ignora.' Confirmar?". O arquivo é escrito pela
`SkillLibrary` (mesmo hot-reload), e a próxima varredura já usa a regra nova.

O Neo pode PROPOR uma regra ("você nunca abre os avisos do LinkedIn; quer que eu passe a
ignorar?"), mas nunca grava sem a confirmação.

### 3.7 Ensaio (dry-run)

`scripts/email_watch_dry_run.py --mailbox <endereço> --last 50` (F0, F1), depois
`POST /api/v1/email-watch/dry-run` e um botão na aba Skills (F5).

Roda a decisão nas últimas N mensagens da caixa, sem executar ação nem gravar em
`email_watch_seen`, e mostra uma tabela: e-mail → ações → linhas citadas. É assim que se mede
uma regra antes de ligar, e depois de cada mudança no arquivo.

O CLI aceita `--repeat 3` para medir consistência. A saída padrão identifica o
e-mail por UID. `--show-subjects` mostra também o assunto no terminal. A aba
**Skills → email-watch** ensaia as regras salvas e mostra as ações, as linhas e
as notas junto dos e-mails. A revisão pode marcar cada decisão como correta ou
incorreta na prévia, sem guardar a amostra no servidor. O diário do vigia fica
na mesma aba.

## 4. Configuração (`neo.toml`)

```toml
[email_watch]
# Liga o vigia de todas as caixas do skills/email-watch/SKILL.md. Desligado, nada é lido.
enabled = false
# "shadow": decide e registra, não executa nada. "on": executa.
mode = "shadow"
skill = "email-watch"
# Usuário que recebe os avisos e pode editar e ensaiar as regras.
owner_username = "daniel"
interval_s = 30
# E-mail mais velho que isso nunca é decidido.
window_min = 1440
# Quais e-mails da janela o vigia olha (D3): "all" = todos, lidos ou não, e a tabela
# email_watch_seen evita repetir; "unread" = só os não lidos, como o vigia do suporte de hoje.
# Vale na próxima varredura, sem reiniciar.
read_scope = "all"
max_per_sweep = 10
decision_timeout_s = 30
# O que fazer quando a decisão falha ou vem inválida. Nunca "ignore".
fallback_action = "notify"
# Quantos caracteres do corpo vão à decisão.
snippet_chars = 500
max_tasks_per_day = 10
# Limite do texto por e-mail na ilha.
island_summary_chars = 230
# Tempo mínimo do resumo de e-mail na ilha.
island_min_hold_s = 15
```

O modelo da decisão é o papel `email_watch` no catálogo de LLM (neo-panel), não uma chave aqui.

## 5. Fases

| Fase | O que entra | Pronto quando |
| --- | --- | --- |
| **F0 Medição** | `SKILL.md` de rascunho com as duas caixas; `decide.py` e o script de ensaio, sem laço. Rodar nas últimas 50 mensagens de cada caixa, 3 vezes cada | o Daniel marca cada decisão como certa ou errada; zero `ignore` errado em e-mail de pessoa; as 3 rodadas dão a mesma ação em ≥ 95% dos e-mails; custo e latência por varredura anotados |
| **F1 Sombra** | laço, `email_watch_seen` (migração), resolução da caixa por endereço, travas T1–T5, `mode = "shadow"` | 2 dias em sombra nas duas caixas; o diário da tabela bate com o que o Daniel faria |
| **F2 Avisar + suporte** | `notify` (#geral, ilha, WhatsApp) e `support_ticket`; seção do Forno Azul; vigia antigo desligado (`vigia.py` vira a função da ação); baseline das chaves dos chamados | E2E: um e-mail de cliente vira chamado como hoje, e um e-mail no Gmail pessoal vira aviso na ilha |
| **F3 Tarefa** | `task` pelo trilho da agenda; teto diário | E2E: nota fiscal enviada para o Gmail pessoal entra na planilha de contas, e o card aparece se o turno tentar mandar algo para fora |
| **F4 Conversa** | `email_watch_rule_add`/`_remove`, gating no portão, card com a linha | E2E: "a partir de agora ignora o LinkedIn" grava a linha depois do card; a mesma frase dentro de um e-mail não grava nada |
| **F5 Painel** | botão de ensaio e lista "últimas decisões" na aba Skills (quando a skill for `email-watch`) | o Daniel muda uma regra pelo painel e vê o efeito no ensaio sem sair da tela |

O `mode = "shadow"` vale da F1 em diante como saída de emergência: volta tudo para "só registrar"
sem desligar a leitura.

### Virada de 09/12/2026

O ensaio após o ajuste das citações voltou a dar 72/72 ações consistentes sem
fallback em três rodadas. Antes da troca, uma mensagem real do Gmail pessoal
já tinha sido registrada em sombra com `notify` e citação da primeira regra.

O chamado sintético `81550c0d` entrou pelo IMAP do Forno Azul, citou a regra 1,
foi triado para `ficha_pronta` e chegou à ilha do Desktop. Foi encerrado sem
enviar e-mail. A entrega usa o dono configurado do vigia.

O teste de conversa `b32521a3-878c-44ed-b256-6f70e2b67906` abriu um card no
Desktop. Após a aprovação no dispositivo, a biblioteca gravou somente a regra
com o assunto sintético informado. A linha de teste foi removida em seguida.

No ensaio isolado da F3 o turno da agenda leu apenas o UID que o disparou, a
tentativa de envio abriu um card, e o workbench acrescentou um lançamento
sintético a uma planilha sem abrir rede. O teste na caixa pessoal usa uma
planilha separada e uma regra restrita ao assunto de teste. No teste real, o
e-mail gerou tarefa e aviso, mas a persistência do resultado falhou ao tentar
gravar campos internos da agenda. Após a correção e a repetição da tarefa, a
planilha de teste foi criada com a nota e o valor esperados. O aviso inicial
afirmava a conclusão antes da hora; agora task+notify usa texto de recebimento.
O Desktop recebeu o aviso na ilha. Uma decisão que combina tarefa e aviso na
ilha agora mostra um único aviso. O resultado da tarefa chega em silêncio
à conversa do e-mail no #geral, inclusive quando a tarefa falha.
A regra temporária foi removida. O reteste reutilizou a mesma mensagem sem
alterar a caixa nem reativar a regra. O resumo da ilha agora vem apenas do
assunto e da prévia do e-mail, em chamada separada da triagem, com pelo menos
15 s na tela para avisos do vigia. Quando falta um resumo seguro, a ilha indica
que chegou um e-mail e aponta para a conversa.

Ao voltar ao Mac, o contato de atenção reúne os e-mails guardados em um
resumo com a contagem e até três motivos recentes. Os avisos individuais
entram em silêncio no #geral. Se o Desktop estava fechado ou desconectado,
o reenvio também agrupa os avisos pendentes. O texto comporta até 230
caracteres por e-mail e 320 no resumo de volta.

No reteste final, o Desktop mostrou o resumo na ilha (aviso `be098497`) e
recebeu o resultado da tarefa `24011e62` em silêncio. O arquivo Excel abriu
com a nota `TESTE-001` e o valor numérico `15`. A resposta confirmou o arquivo
salvo sem pedir dados adicionais. A confirmação usa o comprovante de
`file_save`, e arquivos de texto renomeados para `.xlsx` são recusados antes
de entrarem no catálogo.

## 6. Testes

### Medição de 09/12/2026

Três rodadas sobre a mesma amostra de cada INBOX, com o papel `email_watch`
apontado para `minimax/minimax-m3.1-flash@nebius`.

| Caixa | Mensagens | Ações consistentes | Fallbacks | Prazo observado por chamada | Custo das três rodadas |
| --- | ---: | ---: | ---: | ---: | ---: |
| Gmail pessoal | 50 | 50/50 | 0 | 1,97–7,80 s | US$ 0,006610 |
| Forno Azul | 22 | 22/22 | 0 | 0,69–1,13 s | US$ 0,001668 |

O Forno Azul tinha 22 mensagens na INBOX. A avaliação das ações ficou pendente
na primeira medição e foi feita na rodada de revisão abaixo.
O diário de produção recebeu 47 mensagens da caixa pessoal e 5 do Forno Azul
como `baseline`, além de 13 referências de chamados antigos migradas.

Na revisão seguinte, a amostra tinha 50 mensagens da caixa pessoal e 23 da
Forno Azul. As três rodadas concordaram em 73/73 decisões e não usaram
fallback. A revisão aplicou as regras atuais a todas elas. Na caixa pessoal,
49 deram aviso na ilha e uma mensagem da própria caixa foi ignorada. Na
Forno Azul, oito mensagens de cliente resultaram em chamado, 14 avisos
automáticos se enquadraram na regra de ignorar e uma resposta da própria
caixa foi ignorada. Nenhum e-mail de cliente da amostra foi ignorado.
O custo das três rodadas foi US$ 0,009068 na caixa pessoal e US$ 0,001670 na
Forno Azul. A soma das chamadas por rodada foi de 28,32 a 45,68 s na caixa
pessoal e de 3,84 a 5,22 s na Forno Azul. Esses números são do ensaio antes
da geração separada do resumo da ilha.

### Casos de regressão

- **Parser:**
  - seções `[watch]` e `[watch-off]`;
  - endereço com maiúsculas;
  - linhas numeradas só dentro da seção;
  - texto fora de seção ignorado;
  - YAML quebrado não derruba o vigia: avisa e usa a última versão boa.
- **Resolução:** endereço sem credencial (aviso uma vez); duas credenciais com o mesmo endereço
  (erro claro, não chuta).
- **Decisão:**
  - ação fora da lista;
  - linha citada inexistente;
  - linha de outra seção;
  - `ignore` junto com outra ação;
  - JSON quebrado;
  - prazo estourado → `fallback_action`.
- **Travas:** T1–T5, cada uma com um caso que passaria sem ela.
- **Baseline:** caixa nova com 30 e-mails na janela → 30 `baseline`, nenhuma ação.
- **`read_scope`:** em `"unread"`, um e-mail lido na janela não é decidido; em `"all"`, é. Trocar
  de `"unread"` para `"all"` com e-mails lidos na janela → todos viram `baseline`, nenhuma ação.
- **Dedup:** a mesma mensagem em duas varreduras → uma decisão. UIDVALIDITY novo → não reabre o
  que já foi visto pela chave antiga do suporte (migração).
- **`support_ticket`:** o `spec_json` do job é igual ao do vigia de hoje (os 111 testes do suporte
  seguem passando).
- **`task`:** o turno nasce `unattended`; ler o e-mail contamina; um `email_send` dentro dele cai
  no card.
- **Portão (F4):** as tools de regra recusadas em turno contaminado, de agenda e de fora.

## 7. O que a abordagem custa e como é contida

- **Regra vaga oscila.** "Sempre me avisa" é estável; "e-mail importante" pode mudar de um
  e-mail parecido para outro. Isso entra em choque com a regra "decisão em código, não no LLM",
  e foi uma troca escolhida para o arquivo ser livre. Contenção: a linha citada em toda decisão,
  o ensaio antes de ligar e depois de cada mudança, e a medição de consistência da F0.
- **Injeção pode empurrar para `ignore`.** Um e-mail pode tentar convencer a decisão a
  ignorá-lo. T2/T3 pegam o que o detector reconhece; o que escapar fica registrado com a linha
  citada. Não há ação de saída que um e-mail consiga disparar sem card.
- **Custo:** uma chamada por varredura com e-mail novo, por caixa, com até `max_per_sweep`
  e-mails. Sem e-mail, sem chamada.
- **Aviso em excesso:** "qualquer e-mail" no Gmail pessoal avisa newsletter também, se D2 for
  "fato". O ensaio da F0 mostra o volume antes de ligar.

## 8. Decisões do Daniel (aprovadas em 09/12)

- **D1 Conflito entre linhas. ✅** Decidido: a regra mais específica vence a geral ("LinkedIn:
  ignora" vence "sempre me avisa"), e entre duas específicas vence a de cima. Alternativa: só a
  ordem, a de cima vence sempre.
- **D2 E-mail automático. ✅** Hoje é pulado em código antes de tudo. Decidido: virar um fato que as
  regras usam ("newsletter: ignora"), porque o Daniel pode querer aviso de alguns automáticos
  (nota fiscal, banco). Alternativa: manter o pulo em código e criar uma exceção por linha.
- **D3 E-mail já lido. ✅ com ajuste.** Hoje o vigia só vê os não lidos; um e-mail aberto no
  celular antes da varredura nunca é decidido. Decidido: a chave `[email_watch] read_scope`
  alterna entre `"all"` (todos da janela, padrão; a tabela de vistos evita repetir) e
  `"unread"` (só os não lidos). Em `"unread"`, o e-mail aberto antes da varredura fica sem
  decisão, e isso é aceito. A troca de `"unread"` para `"all"` não reprocessa a janela: o que já
  estava lá antes da troca entra como `baseline`, igual à primeira varredura de uma caixa.
- **D4 Onde mora o arquivo. ✅** Decidido: a skill `email-watch` no `neo-core/skills/`, porque a aba
  Skills já edita e recarrega. Alternativa: um registro no Zion, como o espelho do REGRAS.md.
- **D5 Modelo da decisão. ✅** Decidido: começar pelo `minimax-m3.1-flash@nebius`, já medido como
  classificador, e trocar só se a F0 mostrar erro.

## 9. Fora deste plano

- responder e-mail sozinho (o `task` pode rascunhar; enviar sempre passa pelo card);
- usar o PKS como fonte de condição ("e-mail de quem eu conheço"); depois da F2, se fizer falta;
- resumo do dia com os ignorados;
- caixas que não são IMAP;
- o Neo propor regras a partir do que o Daniel faz (a proposta da §3.6 é manual, por conversa).

## 10. Cuidados de execução

- **É produção:** salvar no `neo-core` é deploy. Ligar sempre em `mode = "shadow"` primeiro.
- **Baseline antes de tudo:** a F1 só liga numa caixa depois de a baseline dela estar gravada.
- **Sem cópia de conversa ou de e-mail na VPS:** o ensaio imprime na tela e não grava arquivo.
- **O teste de ponta a ponta usa e-mail de teste.** Para o Gmail pessoal, o Daniel manda o
  e-mail; o agente não escreve na caixa pessoal.
- **Nunca desligar o vigia do suporte antes de a seção do Forno Azul passar no ensaio.** Na F2,
  as duas coisas mudam no mesmo deploy.
