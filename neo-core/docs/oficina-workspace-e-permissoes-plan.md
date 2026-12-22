# Oficina — Workspace e permissões (plano único)

**Estado.** U0–U4 estão verificadas em produção no merge `45ae0c6b`. U5 foi retirada do escopo. U6 entrega a edição coordenada e a integração Git local. O plano único (`pln_20261219_e53c` no Zion) substitui, para execução, os planos de [Workspace da sala](oficina-workspace-plan.md) e [Perfis de permissão, Git, Cofre e Gerenciador de Queries](oficina-perfis-de-permissao-git-cofre-sql-plan.md).

## Regra central

Quatro fontes decidem cada ação, e um bloqueio em qualquer uma prevalece:

| Fonte | Responde | Onde vive |
| --- | --- | --- |
| **Workspace da sala** | Quais repositórios e pastas a sala oferece | Core (catálogo e vínculos) + Mac (origem real) |
| **Seleção do envio ou da tarefa** | O que entra neste turno ou nesta tarefa, e em que modo (leitura ou edição) | Core, fixada no despacho |
| **Perfil do bot** | O que esse bot pode fazer com o que recebeu | `crew_agent.spec.permission_profile` + autorização local do Mac |
| **Acordo do Planejador** | Quais efeitos o Daniel pediu e autorizou | `planner_guard` (grant derivado) |

O LLM propõe com IDs; Core e host decidem. O host impõe a decisão com sandbox e guard, e não com instrução no prompt.

## O que já existe e é a base

| Peça | Onde | O que reaproveitar |
| --- | --- | --- |
| Sandbox do Claude por sessão | [acp.rs `claude_session`](../../neo-desktop-tauri/src-tauri/crates/crew-host/src/acp.rs) | `sandbox.enabled` + `failIfUnavailable` + `allowUnsandboxedCommands:false` + `filesystem.allowWrite:[work]`. Passar a aceitar **várias raízes**: escrita só no worktree editável. |
| Guard de ferramentas | [guard.py](../../neo-desktop-tauri/src-tauri/crates/crew-host/src/guard.py) | Prende Read/Edit/Write/Glob/Grep a uma pasta e recusa `..`, `.git`, `.env*`, symlink e hard link. Generalizar para **raízes de leitura** e **raízes de escrita**. |
| Sessão só de leitura | `panel_session` (mesmo arquivo) | Modo `--readonly` do guard + `denyWrite:[work]`. É o perfil **Leitura** já pronto. |
| Snapshot de commit | [paths.rs `export_panel_commit`/`export_tree`](../../neo-desktop-tauri/src-tauri/crates/crew-host/src/paths.rs) | Hoje exporta um repo num SHA. Chamar N vezes sob `<pasta da tarefa>/<alias>/`. |
| Worktree e commit com recibo | `paths.rs` (`worktree add`, `commit_with_receipt`) + [resume.rs](../../neo-desktop-tauri/src-tauri/crates/crew-host/src/resume.rs) | Sem mudança para um repo editável. |
| Perfis existentes | `permission_profile` = `readonly`, `writer`, `reviewer` ([store.py](../core/crew/store.py), [planner_build.py](../core/crew/planner_build.py), [delegation.py](../core/crew/delegation.py)) | São os perfis fixos da U4. Não criar outro modelo. |
| Acesso total por bot no Mac | `main`: `4111464`, `panel.rs::bot_full_access` | Autorização local do Mac (Zion `mem_20261219_pixh`). **Ainda não está na pasta de produção**; entra com o merge do pré-requisito. |
| Grant derivado do Planejador | [planner_guard.py](../core/crew/planner_guard.py) (`derive`, `check`, `close`, `revoke`, `open_pending`) | Ciclo único de autorização, pendência e recibo para efeitos de tarefa. |
| MCP `neo-crew` nas sessões | [delegation.rs](../../neo-desktop-tauri/src-tauri/crates/crew-host/src/delegation.rs) | Canal para as ferramentas novas de pasta (U3). |
| Repos do domínio Zion | `domain["repos"]`, `room.settings.default_repo`, `read_only` ([api/routes/crew.py](../api/routes/crew.py), [planner.py](../core/crew/planner.py)) | Fonte de candidatos e comportamento legado a preservar. |

## Fora deste plano

Cortes deliberados. Cada um volta quando houver um caso real que precise dele.

- **SQL, Cofre de conexões e Gerenciador de Queries.** Ficam para um plano próprio. Ele só começa depois de duas coisas: backup do neodb (`fai_20261216_qwmr`) e um caso de uso real. A direção registrada é simples: role do Postgres só de leitura, restrita a views, com `default_transaction_read_only` e `statement_timeout`. O banco aplica os limites. Parser de SQL só entra se a role não bastar.
- **Isolamento entre contas e entre Macs como critério de aceite.** Só a conta do Daniel usa a Oficina. A regra é não piorar o isolamento por `user_id` que já existe. Não há matriz de duas contas e dois Macs.
- **Editor de perfis.** CRUD, perfis compartilhados com revisão concorrente e catálogo de ~25 IDs de ação ficam para quando surgir um 4º perfil que os três fixos não cobrem.
- **Publicação remota e deploy.** U5 foi retirada do escopo. O checkout de produção do Neo continua sob integração manual do Daniel.
- **Unificar a confirmação do gateway HTTP.** O gateway mantém seu fluxo. As ações novas usam o grant do Planejador.
- **Aviso de versão nova por bot em tempo real.** A interface oferece **Reler** e a atividade mostra o hash lido. Rastrear a versão por bot e enviar aviso por evento do sistema de arquivos fica para depois.
- **Diagnóstico do Mac** (`mac.system.read` etc.). Entra com um caso de uso real.

## Decisões

| # | Decisão | Consequência |
| --- | --- | --- |
| **D1 — Identidade** | Três registros: **recurso** da conta (`git_repo` ou `live_folder`, ID estável, nome), **origem** no Mac (checkout ou pasta, caminho canônico, só no host; o Core recebe ID opaco e disponibilidade) e **vínculo de sala** (sala, recurso, alias, `pre_selecionado`). O mesmo repo em duas salas é o mesmo recurso com dois vínculos. Os repos do domínio Zion só preenchem a lista de candidatos, e o Daniel confirma cada vínculo. Sugerir um recurso já cadastrado pelo remoto fica fora da U0: com um Mac só, não traz ganho. Nunca deduplicar por path, nome ou domínio Zion. | Repos do domínio Zion viram **candidatos**, não vínculos automáticos. Repos aninhados são recursos independentes. |
| **D2 — Modos** | Por recurso na tarefa: **Sem acesso**, **Leitura** ou **Edição**. Na conversa, tudo é Leitura. **Edição** autoriza escrever no worktree da tarefa e fazer commit local em `oficina/*` com recibo, e mais nada. | Na U6, a integração Git local exige confirmação própria sobre todos os SHAs da entrega. |
| **D3 — Base** | A tarefa fixa um SHA por repo no momento da aprovação. `fetch` pode atualizar refs de rastreamento a qualquer hora sem mexer na base. Mudar a base gera uma nova composição: o Planejador revalida o escopo e as provas dependentes caem. Não existe `pull` no worktree da tarefa. | O cartão mostra **base desatualizada** e oferece **Revisar escopo**. |
| **D4 — Legado** | `default_repo` vira o repo pré-selecionado no seletor. A sala `read_only` continua filtrando executores para `readonly` e sem repos ([store.py `members`](../core/crew/store.py)). `allow_repo` do bot continua como portão: com `false`, o bot não recebe nenhum repo. O campo singular `repo` continua aceito quando há um só repo e o host não anunciou `workspace_multi_root`. | Sala e bot existentes se comportam igual até alguém mexer no Workspace. |
| **D5 — Perfis** | Três perfis fixos, os que já existem. **Leitura** (`readonly`): só raízes de leitura. **Dev local** (`writer`): leitura + escrita no worktree editável + commit local. **Revisor** (`reviewer`): leitura do commit entregue. A tela de permissões do bot oferece só **Leitura** e **Dev local**. O **Revisor** é um papel que o Planejador atribui na tarefa, não algo que o Daniel escolhe à mão. O **acesso total** fica por cima, como autorização local do Mac por bot e provider. | A tela mostra o **efetivo**: perfil, vínculo da sala e acesso total no Mac. |
| **D6 — Acesso total × perfil restrito** | Com acesso total, o escopo do Workspace vale só para as ferramentas gerenciadas; o shell tem o alcance da conta, e a interface diz isso. Para voltar a um perfil restrito, o Daniel confirma no Mac. O host revoga a autorização local e **encerra a sessão ACP** (não retoma: nova sessão com sandbox). | Nenhuma mudança feita na conta cria ou estende acesso total. |
| **D7 — Aprovação e recibo** | Os efeitos de tarefa usam só o ciclo do `planner_guard`: grant derivado ligado a tarefa, tentativa, alvo e base; checagem no Core e no host antes do efeito; `close` com recibo. A leitura em conversa não pede aprovação: a seleção do envio é o escopo. Nenhuma tabela nova de aprovação em U0–U4. | Um caminho de aprovação para auditar, e não três. |
| **D8 — Repasse entre bots** | A regra vale só para o que o **sistema anexa sozinho**. Num repasse ou síntese, o Core e o host anexam a **referência** (recurso, caminho, SHA ou hash), nunca o conteúdo do arquivo lido por outro bot. O bot de destino lê com o próprio escopo. O texto que o bot escreve na própria resposta não é filtrado: só o Daniel lê as respostas. | Um arquivo não entra no contexto de outro bot sem passar pelo escopo dele. A síntese do Neo continua funcionando, sem filtro de audiência. |

## Pré-requisito antes da U0

A base de código está dividida e com trabalho sem commit. Construir em cima disso multiplica os itens "em prod sem commit, falta E2E".

1. **Reconciliar os dois checkouts, com o `main` como linha da Oficina** (decidido em 19/12).
2. **Fechar o que está aberto na Oficina:** E2E da P1 da tela Etapas, Planejador v3 parado na P7, commit e E2E da P2 da memória dos bots.

### Situação em 19/12

- Os dois checkouts são worktrees do mesmo repo. O Mutagen sincroniza `/Users/usuario/Documents/projects` com a VPS, então **`local/contabo-sync` é o código de produção**.
- O `main` (`/Users/usuario/Neo/crew/dev/neo-main-local`) tem 66 commits que `local/contabo-sync` não tem: Planejador P4–P8, conversas por sala, acesso total por bot, skills, atividade ao vivo e guias por bot. No sentido inverso são 9 commits. A pasta de produção ainda tem 153 entradas sem commit (74 modificadas, 79 novas).
- Boa parte do trabalho da Oficina foi copiada à mão do `main` para a produção sem commit. Por isso a produção roda uma versão parcial e às vezes intermediária desse trabalho.
- Há outro agente commitando nos dois branches (guias de conversa direta). Os números mudam ao longo do dia.

### Merge feito na cópia (prova)

Feito no worktree `scratchpad/merge/neo`, branch local `wip/contabo-sync-1912`. Nada foi enviado ao remoto.

| Passo | Resultado |
| --- | --- |
| Snapshot | `db92e58` + estado sem commit de 15:58, commitado como WIP (`d7942bd`). Sem a chave SSH e sem os `.bak` (ver abaixo). |
| `git merge main` (`5750405`) | 27 conflitos. Em 19 arquivos, a versão da produção é idêntica a uma versão antiga do `main`. Nos outros 8 (`acp.rs`, `lib.rs`, `panel.rs`, `CrewConversation.tsx`, `CrewDesk.css`, `CrewExecutionActivity.tsx`, `CrewTaskCard.tsx`, `crew.ts`), é um estado intermediário entre `69aba7a` e `8ac28ac` que o `main` depois reescreveu. **Os 27 foram resolvidos com o `main`.** Merge commitado como `f6456c5`. |
| O que muda em relação ao `main` | Só 26 arquivos fora da Oficina: recall de consulta anterior, email_watch, suficiência, roteador, docs e `neo.toml`/`ajustes.py` (+6 linhas). **Nenhum arquivo de `core/crew`, `crew-host` ou `src` do Desktop difere do `main`.** |
| Migrações | Um só head no alembic (`dc1a2b3c4d5e`), o mesmo já aplicado no neodb de produção. |
| `tsc --noEmit` | OK. |
| `cargo test` do `crew-host` | 23/23. |
| pytest completo | 8.717 passam. Das 25 falhas, 19 somem quando a cópia recebe o `.env` da raiz. Restam 6: 4 já falham hoje na produção (`auth/test_route_coverage` com as rotas `/crew/mcp` e Argus sem guarda, `test_julgar`, `test_judge_on`, `test_cognitive_fim_das_rodadas`) e 2 de `tests/suporte` que só falham em cópia. **Nenhuma regressão.** |

**Chave SSH no repositório.** `neo-desktop-tauri/termux-mobile` é uma chave SSH privada, não está no `.gitignore` e aparece como arquivo novo na pasta de produção. Um `git add -A` lá a commitaria num repo público. Antes de aplicar o merge na pasta real, mover a chave para `~/.ssh` ou colocá-la no `.gitignore` (`tsk_20261130_f5mz`).

### Como aplicar na pasta de produção

Aplicar o merge é um deploy: o Mutagen leva os arquivos para a VPS e o Core recarrega.

1. Combinar com o agente das guias de conversa direta e esperar ele parar. Confirmar no `app.log` da VPS que não há turno rodando.
2. Tirar `termux-mobile` do repo (passo acima) e apagar os `session-worker-proxy/*.bak.*`.
3. Em `local/contabo-sync`, commitar o trabalho sem commit como WIP, revisando a lista antes de dar `git add`.
4. `git merge main`. Para cada arquivo em conflito, conferir com o mesmo teste da cópia se a versão da produção existe no histórico do `main` ou é intermediária. Se for, usar `git checkout --theirs`. Um arquivo com mudança só da produção que o `main` não tem precisa de merge à mão.
5. Antes de commitar, rodar no repo o pytest, o `cargo test` do `crew-host` e o `tsc`. As 6 falhas acima são a referência.
6. Reiniciar o `tauri dev` do Desktop, porque o Rust do `crew-host` muda, e fazer um E2E curto da Oficina: uma conversa numa sala, uma tarefa com Etapas e a tela de permissões do bot.
7. Daí em diante, os worktrees `oficina/*` saem do `main`, e `local/contabo-sync` recebe o `main` por merge, nunca por cópia de arquivo.

## Fases

Ordem: U0 → U1 → U2. A U3 e a U4 podem andar em paralelo depois da U0. Cada fase tem diário `oficina-wp-uN-diario.md` com as medições. O E2E no Desktop usa um prompt de teste injetado pelo agente. Limites (tamanho, tempo, número de arquivos e de repos) vão em `[crew_workspace]` no `neo.toml`.

### U0 — Contrato mínimo

**Entrega**
- Migration aditiva: `crew_resource` (id, user_id, kind, name), `crew_room_resource` (room_id, resource_id, alias único por sala sem diferenciar maiúsculas, `pre_selecionado`, revision). Registro de origens no host em arquivo privado do journal (resource_id → caminho canônico, device).
- Popular os vínculos a partir dos repos do domínio Zion de cada sala Git, só para salas que já têm `default_repo` ou repo usado. `default_repo` vira `pre_selecionado`.
- Capacidade `workspace_multi_root` no handshake do host. O Core só oferece o seletor novo quando o host anuncia essa capacidade.
- Guard com `--read-root` e `--write-root` repetíveis, mantendo a forma atual com um único argumento (compatível).

**Aceite**
- Testes do guard: leitura permitida em duas raízes; escrita recusada fora da raiz de escrita; `..`, symlink entre raízes, hard link, `.git` e `.env*` recusados em qualquer raiz.
- Sala antiga sem vínculos novos despacha exatamente como antes (teste com o payload singular).

### U1 — Vários repos em leitura na conversa

**Entrega**
- Desktop: **Workspace do envio** com seleção múltipla de repos da sala, no lugar do seletor de um repo. Começa no pré-selecionado e mostra o SHA resolvido.
- Host: resolve o SHA de cada repo no Mac e exporta cada um com `export_panel_commit` para `<pasta do turno>/<alias>/`. Sessão com `cwd` na pasta do turno, `denyWrite` nela e guard com uma raiz de leitura por alias.
- Core: grava em cada turno a composição `{resource_id, alias, sha}` e a mostra na atividade.

**Aceite (E2E na sala Neo)**
- Perguntar algo que exige `neo` e `neo-browser`. O bot cita arquivos dos dois, e as linhas batem com o SHA registrado.
- `neo-vision` fora da seleção: Read pelo caminho absoluto do checkout real é negado (guard), e `cat` pelo Bash também é negado (sandbox).
- Sala com um repo e host sem a capacidade nova: fluxo idêntico ao atual.
- Medir no diário: tempo de exportação por repo, tamanho e tempo até a primeira resposta, comparando com o fluxo de um repo.

### U2 — Tarefa com um repo editável e outros em leitura

**Entrega**
- Cartão da tarefa e Planejador: **Recursos da tarefa**, uma linha por repo com Sem acesso, Leitura ou Edição (no máximo uma Edição), base SHA e estado do host. Funciona igual com a tarefa vinda do chat ou do Planejador.
- Host: worktree do repo editável em `<pasta da tarefa>/<alias>/` (`worktree add -b oficina/...`) e snapshots dos outros. Claude com `allowWrite:[worktree]`; guard com raiz de escrita só no worktree. Codex com o worktree como única raiz gravável do sandbox.
- O grant derivado (D7) passa a incluir a composição: `{edit: {resource, base}, read: [{resource, sha}]}`. `check` compara a composição antes do despacho.
- A revisão recebe o commit entregue e as mesmas bases de leitura.

**Aceite (E2E com repos descartáveis)**
- Tarefa edita B e lê A. Write, Edit e `echo >` pelo Bash no snapshot de A são negados. O commit sai em `oficina/*` com recibo.
- A base de B avança entre a aprovação e o despacho: o cartão fica desatualizado e nada roda até **Revisar escopo**.
- ACK perdido depois do commit: a retomada lê o recibo e não repete o commit.
- O revisor recebe o SHA entregue de B e o SHA de A usado como referência.

### U3 — Pasta ao vivo em leitura

**Entrega**
- **Configurações da sala → Workspace → Vincular pasta:** seletor nativo, alias, bots que podem ler. O host grava a origem canônica. O Core guarda só ID, alias e disponibilidade.
- Ferramentas `crew_folder_list(resource, dir, page)` e `crew_folder_read(resource, path)` no MCP `neo-crew`. O Core confere vínculo, seleção do envio e bot. O host faz a contenção com as mesmas regras do guard no instante da abertura, e aplica os limites de tamanho e tipo (texto e Markdown) do `neo.toml`.
- Atividade: evento com bot, alias, caminho relativo, sha256, mtime e horário. **Reler** no detalhe.
- A pasta real não entra nas raízes do sandbox: o acesso é só pela ferramenta.

**Aceite (E2E)**
- Dois bots leem `contrato.md` v1. O Daniel salva v2. Um bot relê e recebe v2, com hash diferente na atividade.
- `../`, symlink para fora, hard link, `.env` e um arquivo acima do limite: recusados com motivo de produto, sem expor o caminho absoluto.
- Desvincular a pasta ou tirar o bot do vínculo: a leitura seguinte é negada. Com o Mac offline, o estado aparece como **Mac offline**.
- Bash do bot tentando `cat` do caminho real é negado pelo sandbox.

### U4 — Perfis efetivos e acesso total explícito

**Entrega**
- **Configurações do bot → Permissões:** perfil (Leitura, Dev local, Revisor), acesso total no Mac (sim ou não, por provider) e, ao abrir uma sala, o **efetivo nesta sala**: repos e pastas que ele recebe e em que modo.
- Troca de perfil pela conta: só vale no próximo turno e nunca reaproveita sessão ACP de geração anterior.
- Sair do acesso total para um perfil restrito segue a D6.

**Aceite (E2E)**
- Bot com acesso total passa para Leitura: o turno seguinte abre sessão nova com sandbox, e um Write fora da raiz é negado.
- A tela mostra o mesmo alcance que o host aplicou, conferido contra os argumentos da sessão no journal.

### U5 — Push e PR

Fase retirada do escopo. Publicação remota fica fora do plano.

### U6 — Edição coordenada de vários repositórios

O cartão de tarefa com revisão e o Planejador aceitam mais de um recurso em **Edição** quando o Mac anuncia essa capacidade. O Planejador exige autorização de escrita no acordo para cada repositório editável. O primeiro repositório é o diretório inicial da sessão Claude. Cada repositório editável tem seu próprio worktree em `oficina/*`. Referências ficam em cópias somente leitura.

A configuração privada do Mac recebe `workspace_verifications`. Cada entrada usa os nomes de registro de todos os repositórios selecionados, incluindo as referências. Os comandos rodam a partir da pasta que contém os aliases. O host executa a suíte em cópias dos SHAs entregues e das referências fixadas, com o sandbox de testes. Exemplo para dois repositórios registrados e vinculados como `app` e `biblioteca`:

```json
"workspace_verifications": [
  {
    "repos": ["app", "biblioteca"],
    "commands": ["/usr/bin/cmp app/contrato.txt biblioteca/contrato.txt"]
  }
]
```

O Codex recebe o diff da composição e as mesmas versões. O cartão mostra cada base, SHA entregue e branch de destino. A confirmação lista a ordem de integração. O Mac integra nos checkouts locais e registra um recibo por repositório. Se algum falhar após o primeiro merge, o cartão mostra **Integração parcial**. A retomada reconhece os recibos anteriores e revalida o primeiro pendente.

A [bancada da U6](oficina-wp-u6-diario.md) cobre uma mudança de contrato que precisa dos dois commits, a alteração de uma base secundária antes do despacho, uma falha parcial na preparação e a retomada da integração.

## Depois

| Frente | Portão |
| --- | --- |
| **SQL** | Plano próprio após backup do neodb e caso real. |
| **Editor de perfis** | Um 4º perfil necessário. |

## Riscos e o que observar

- **Codex e Claude com sandbox diferentes.** O aceite de cada fase roda nos dois adaptadores. Se um deles não conseguir impor a fronteira, a opção aparece **indisponível** para aquele provider e o host não oferece um modo degradado em silêncio.
- **Resume de sessão com composição antiga.** Toda retomada compara a composição gravada com a atual. Se mudou, abre uma sessão nova em vez de dar `session/resume`.
- **Tamanho do envio com vários repos.** Medir na U1 antes de subir o teto de repos por turno.
- **Exportação sem `.env.example`.** O `export_panel_commit` já omite esses arquivos. Manter isso nos snapshots multi-repo.
