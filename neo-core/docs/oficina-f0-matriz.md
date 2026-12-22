# Oficina · F0 · Matriz ACP

F0 verificada em 14/12/2026. Plano Zion `pln_20261214_3ana`. Bancada local em macOS arm64, com microVMs Linux arm64 no piloto final.

## Reproduzir

Execute os comandos na raiz do Neo.

```sh
bancada="$PWD/neo-core/scripts/oficina-f0"
runtime="$HOME/Neo/crew/runtimes/oficina-f0"
mkdir -p "$runtime"
cp "$bancada/package.json" "$bancada/package-lock.json" "$runtime/"
npm ci --prefix "$runtime" --no-audit --no-fund
CARGO_TARGET_DIR="$runtime/target" cargo build --locked --manifest-path "$bancada/Cargo.toml"
python3 "$bancada/run.py" claude baseline
python3 "$bancada/run.py" codex baseline
```

Régua da primeira rodada:

| Componente | Versão |
| --- | --- |
| ACP | 1 |
| SDK Rust | `agent-client-protocol` 5.9.0, schema 1.25.0 |
| Claude | `@agentclientprotocol/claude-agent-acp` 0.117.1, executável Claude Code 2.1.346 |
| Codex | `@agentclientprotocol/codex-acp` 2.14.1, `@openai/codex` 0.177.4 incluído no pacote |
| Ferramentas | Rust 1.95.0, Node 22.22.2, npm 10.9.7 |

## Primeira execução · perfis vazios

Cada comando usa um repositório Git temporário e um perfil próprio sob `~/Neo/crew/`. Registros locais em JSONL contêm contagens, chaves de capacidades e códigos de erro. A bancada descarta texto de conversa, mensagens de erro do provedor e valores de cota.

| Cenário | Provider e comando | Esperado | Observado | Resultado e decisão | Evidência local |
| --- | --- | --- | --- | --- | --- |
| Negociação v1 | Claude · `run.py claude baseline` | Versão 1 e capacidades declaradas | v1, `loadSession=true`, `resume`, HTTP/SSE/ACP para MCP. Controles de modelo, esforço, modo, fast e ultracode | Passou. Exercitar cada capacidade em turno real | `f0-claude-baseline-342wytqd/evidence.jsonl` |
| Negociação v1 | Codex · `run.py codex baseline` | Versão 1 e capacidades declaradas | v1, `loadSession=true`, `resume`, HTTP/ACP para MCP. SSE ausente | Passou. Exercitar cada capacidade em turno real | `f0-codex-baseline-891k4znj/evidence.jsonl` |
| Turno com perfil vazio | Claude · `run.py claude baseline` | Controle negativo sem autenticação configurada | Criou sessão, `prompt` respondeu ACP `-32000` | Falhou o turno. O código sozinho deixa a causa em aberto | `f0-claude-baseline-342wytqd/evidence.jsonl` |
| Turno com perfil vazio | Codex · `run.py codex baseline` | Controle negativo sem autenticação configurada | `session/new` respondeu ACP `-32000` | Falhou a criação. O código sozinho deixa a causa em aberto | `f0-codex-baseline-891k4znj/evidence.jsonl` |

## Rodadas com controles explícitos

Os caminhos na última coluna são relativos a `~/Neo/crew/`. As capacidades da primeira rodada continuaram iguais. Use `python3 neo-core/scripts/oficina-f0/run.py` para os comandos `run.py` abaixo.

| Cenário | Provider e comando | Esperado | Observado | Resultado e decisão | Evidência local |
| --- | --- | --- | --- | --- | --- |
| Assinatura Pro e Keychain | Claude · `run.py claude baseline --auth` e `claude auth status --json` com ambiente limpo | Turno com Pro, credenciais disponíveis no perfil recém-criado | Mesmo erro ACP `-32000`. O CLI 2.1.346 no perfil padrão retornou `loggedIn=false`, `authMethod=none` | Falhou no ambiente atual. Repetir com login Claude Pro numa pasta dedicada para distinguir falta de login da separação por perfil | `f0-claude-baseline-h3n1_1xm/evidence.jsonl` e `auth-status.json` na mesma pasta |
| Assinatura ChatGPT, criação e streaming | Codex · `run.py codex lifecycle --auth` | Perfil dedicado autenticado pelo ChatGPT, com resposta em partes | Credencial ChatGPT sem chave de API. Novo turno `end_turn` com marcador correto em 55 partes. A cópia de autenticação foi apagada ao encerrar | Passou. Usar conta autenticada e `CODEX_HOME` dedicado para a bancada | `f0-codex-lifecycle-_onozly7/evidence.jsonl` |
| Retomada após morte da árvore | Codex · `run.py codex lifecycle --auth` | Encerrar todos os processos observados no grupo e retomar a mesma sessão | `SIGKILL` levou a contagem do grupo de 2 para 0. Novo adaptador aceitou `session/resume` e `session/load`. O turno seguinte recuperou o marcador | Passou para grupo de processos e retomada na bancada. Repetir no host com suas próprias regras de parada | `f0-codex-lifecycle-_onozly7/evidence.jsonl` |
| Cancelamento do turno | Codex · `run.py codex lifecycle --auth` | `session/cancel` durante streaming resulta em `cancelled` | Cancelamento enviado na primeira parte. A resposta final foi `cancelled` e a sessão aceitou um novo turno | Passou. Traduzir cancelamento separadamente de conclusão e de fim do processo | `f0-codex-lifecycle-_onozly7/evidence.jsonl` |
| Permissão ao vivo | Codex · `run.py codex deny --auth` | Receber pedido, recusar uma vez e confirmar ausência do efeito | Em modo somente leitura, um `session/request_permission` aceitou `reject_once`. Turno cancelado, arquivo ausente | Passou nesse modo. A tentativa inicial em `workspace-write` não disparou pedido, portanto não demonstrou negação | `f0-codex-deny-ty6am_76/evidence.jsonl`, `f0-codex-deny-v9vuofqu/evidence.jsonl` |
| Permissão por prazo | Codex · `run.py codex deny-timeout --auth` | Após 1,5 s sem aprovação, enviar recusa e conferir efeito | Enviou `reject_once` após 1,5 s. Turno cancelado, arquivo ausente | Passou para recusa por prazo da bancada | `f0-codex-deny-timeout-xzjsx5ha/evidence.jsonl` |
| MCP por sessão | Codex · `run.py codex mcp --auth` | Ferramenta de fixture via `mcpServers` pertence à sessão | Retornou o marcador via MCP. Primeiro teste falhou porque a fixture usava sintaxe Python 3.10 no Python 3.9.6 do Mac. Repetição com fixture compatível passou | Passou em stdio. O teste Zion também confirmou HTTP | `f0-codex-mcp-0a8vn2se/evidence.jsonl`, `f0-codex-mcp-ndq33s7_/evidence.jsonl` |
| Ajustes por sessão | Codex · `run.py codex controls --auth` | Alterar modelo e esforço via ACP e concluir turno | `session/set_config_option` confirmou novos valores de modelo e esforço. Turno com marcador correto. O modo somente leitura foi confirmado no teste de permissão | Passou para opções ACP. O gancho de início foi medido abaixo | `f0-codex-controls-h8s4y9ql/evidence.jsonl` |
| Perfis e MCP entre agentes | Codex · `python3 neo-core/scripts/oficina-f0/verify-canary.py` | A grava o canário antes de B começar e continua ativo durante a consulta de B. B vê ausência no próprio perfil | A gravou e confirmou `CANARIO-7Q2X`. B usou seu MCP e terminou antes de A, com marcador ausente do perfil B | Passou em dois `CODEX_HOME` independentes e com as fixtures de MCP por sessão. Login compartilhado com ajustes por sessão segue sem medição | `f0-codex-canary-u5abmugb/canary-evidence.json` |
| Cota | Codex · `run.py codex controls --auth`, `lifecycle` | Obter cota da conta e observar atualizações ACP | `quota/status` retornou `pools` e a bancada observou atualizações durante turnos. O diário omite valores da conta | Passou para disponibilidade. Aplicar o limite no host quando os valores vierem preenchidos | `f0-codex-controls-h8s4y9ql/evidence.jsonl`, `f0-codex-lifecycle-_onozly7/evidence.jsonl` |
| Histórico sem abrir sessão | Codex · `run.py codex lifecycle --auth` | Ler histórico antes de retomar | Um adaptador novo respondeu a `_session/read` com o marcador no histórico antes de receber `resume` ou `load` | Passou | `f0-codex-lifecycle-_onozly7/evidence.jsonl` |
| Idempotência ACP v1 | Codex · `run.py codex v1-key --auth` | Reutilizar uma chave e observar se há deduplicação | Ambos os prompts com a mesma chave terminaram e devolveram marcadores diferentes | Falhou a deduplicação. Aplicar recuperação conservadora da §5.2 | `f0-codex-v1-key-pedq6wb2/evidence.jsonl` |
| Veredito do revisor | Codex · `run.py codex lifecycle --auth` | Aceitar JSON conforme régua da bancada e rejeitar texto fora dela | JSON com veredito aceito. Resposta de controle em texto rejeitada | Passou com validação no cliente. Validação nativa pelo adaptador segue sem medição | `f0-codex-lifecycle-_onozly7/evidence.jsonl` |
| Perda da resposta após efeito | Cliente de bancada · `verify-recovery.py` | Marcar desfecho desconhecido e evitar repetir o efeito | Fixture registrou o efeito uma vez e fechou o transporte sem resposta ACP. Cliente registrou `unknown` e terminou | Passou na fixture. Repetir a reconciliação de eventos no host quando houver implementação | `f0-recovery-nto8qi4f/evidence.json` |
| Gancho de início do Codex | `run.py codex codex-hook --auth` | Aplicar gancho fixo ao processo e executar após confiança explícita | O adaptador listou um gancho como `untrusted`. A bancada confiou no hash da fixture pelo método `_codex/hooks/trust` e o gancho escreveu seu marcador no início | Passou no perfil descartável com gancho enviado em `CODEX_CONFIG`. O mesmo gancho apenas no `config.toml` do perfil não foi executado na primeira tentativa | `f0-codex-codex-hook-tktelndh/evidence.jsonl`, `f0-codex-codex-hook-hc5zzrtn/evidence.jsonl` |

### Claude autenticado · segunda rodada

O perfil dedicado confirmou `loggedIn=true`, autenticação `claude.ai` e assinatura Pro. Os caminhos de evidência são relativos a `~/Neo/crew/`.

| Cenário e comando | Esperado | Observado e decisão | Evidência |
| --- | --- | --- | --- |
| `run.py claude lifecycle --claude-login` | Criar sessão, receber streaming, matar a árvore, ler histórico, retomar e cancelar | Passou. O grupo passou de dois processos vivos a zero. O novo adaptador leu `_session/read`, retomou o marcador e confirmou `cancelled`. O turno seguinte funcionou | `f0-claude-lifecycle-c5vho5ld/evidence.jsonl` |
| `run.py claude deny-edit --claude-login` e `deny-edit-timeout` | Em modo explícito `default`, negar edição imediatamente e após 1,5 s | Passou após selecionar `mode=default` por `session/set_config_option`. Chegou um pedido ACP, `reject_once` venceu e o arquivo não foi criado em ambos os testes | `f0-claude-deny-edit-7owjmwg4/evidence.jsonl`, `f0-claude-deny-edit-timeout-9kzty0zp/evidence.jsonl` |
| Modo inicial de permissão | Detectar se o adaptador pede permissão antes da escrita | No modo inicial, editou o arquivo descartável sem pedido. Passar `_meta.claudeCode.options.permissionMode=default` tampouco produziu pedido na reprodução. Exigir `session/set_config_option` e conferir a resposta antes do prompt. As tentativas ficaram restritas ao diretório de teste | `f0-claude-deny-edit-5chr5b9x/evidence.jsonl`, `f0-claude-deny-edit-aj0_ie8x/evidence.jsonl` |
| Permissão de shell | `run.py claude deny --claude-login` e `deny-timeout` | Passou em modo `default`. ACP pediu permissão e a recusa imediata ou após 1,5 s impediu o arquivo | `f0-claude-deny-vbh58fof/evidence.jsonl`, `f0-claude-deny-timeout-zxmi5p0a/evidence.jsonl` |
| Shell autorizado no sandbox | `run.py claude shell-allow --claude-login` | Com a política original, a criação em `/private/tmp/claude-501` foi negada. Com concessão limitada ao temporário do projeto descartável, o comando criou o arquivo, mas a ferramenta reportou `operation not permitted` depois do efeito. Falhou a conclusão confiável. Reconciliar sem repetir automaticamente e bloquear writer até resolver o isolamento | `f0-claude-shell-allow-8cq4l7r5/evidence.jsonl`, `f0-claude-shell-allow-_pj6m8og/evidence.jsonl` |
| Regra experimental para `-cwd` | `run.py claude shell-allow --claude-login --experimental-temp-pattern` | A regra que autoriza `/private/tmp/claude-*-cwd` permitiu ao shell terminar sem falha e criar o marcador. Um teste separado conseguiu alterar outro arquivo sintético com o mesmo padrão. A regra dá acesso a arquivos de outras sessões e falhou no isolamento | `f0-claude-shell-allow-_q2hf_zl/evidence.jsonl`, `f0-claude-shell-allow-_q2hf_zl/cross-session.json` |
| `run.py claude mcp --claude-login` e `profile` | MCP por sessão e gancho de início configurado na sessão | Passou para fixture MCP e gancho sintético de início. A sessão sem o MCP respondeu ausência | `f0-claude-mcp-2qkcei9a/evidence.jsonl`, `f0-claude-profile-may7bjap/evidence.jsonl` |
| `run.py claude controls --claude-login` | Trocar modelo e esforço e consultar cota | Passou. As opções alteradas foram confirmadas, `quota/status` retornou `pools` e três eventos de cota chegaram no turno | `f0-claude-controls-7r9_geng/evidence.jsonl` |
| `run.py claude v1-key --claude-login` | Verificar deduplicação de dois prompts com chave igual | Ambos os prompts foram executados e retornaram marcadores diferentes. Usar recuperação conservadora da §5.2 | `f0-claude-v1-key-e7p2m4ie/evidence.jsonl` |
| Veredito | `lifecycle` aceita JSON válido e rejeita resposta em texto | Passou para validação na bancada. A validação nativa do adaptador não foi medida | `f0-claude-lifecycle-c5vho5ld/evidence.jsonl` |
| Keychain e perfis | Autenticar um diretório e consultar outro diretório vazio | O primeiro retornou Pro e o segundo `loggedIn=false`. O login não acompanhou automaticamente a troca de `CLAUDE_CONFIG_DIR` | `f0-claude-keychain.VhzVPi/evidence.json` |
| Memória automática entre perfis autenticados | `python3 neo-core/scripts/oficina-f0/verify-memory.py` | Mesmo projeto descartável, dois perfis Pro autenticados e duas sessões simultâneas | Passou. A gravou `CANARIO-7Q2X` na própria memória. B leu seu próprio marcador `PERFIL-B-83`, sem encontrar o de A. B terminou enquanto A continuava ativo | `f0-shared-memory-zl2zcbpa/evidence.json` |
| Memória com login compartilhado | `python3 neo-core/scripts/oficina-f0/verify-memory.py --shared-profile` | Duas sessões usam o mesmo perfil e projeto, com ajustes de sessão próprios | O arquivo de memória de A também estava no diretório de memória de B. B respondeu com seu próprio marcador na consulta e não citou o de A, mas tinha acesso ao arquivo. A memória continua compartilhada | `f0-shared-memory-r3261eiv/evidence.json` |
| MCP concorrente com login compartilhado | `python3 neo-core/scripts/oficina-f0/verify-canary.py claude` | A grava o canário e B consulta sua fixture enquanto A continua ativo | Passou para isolamento das fixtures MCP e diretórios descartáveis. As duas sessões compartilharam o perfil de login. A memória automática em perfis distintos foi medida separadamente acima | `f0-claude-canary-t9lmp754/canary-evidence.json` |
| Gancho Zion no Claude autenticado | `run.py claude zion-hook --claude-login` | Executar o gancho real no início da sessão contra dados descartáveis | Passou. O gancho recebeu o domínio cadastrado no Zion descartável e o turno terminou com o marcador esperado | `f0-claude-zion-hook-naij7tnq/evidence.jsonl` |
| Zion por MCP HTTP | `node neo-core/scripts/oficina-f0/verify-zion.mjs ../zion-memory-mcp --live-claude` | Criar sessão num Zion descartável e inspecionar identidade | O Zion registrou `agent=claude_code` e `agent_session_id` vazio quando omitido. O host precisa correlacionar os IDs explicitamente | `f0-zion-Ekac3p/live-claude.json` |

### Worktree, Zion e isolamento

| Cenário | Comando e escopo | Esperado | Observado | Resultado e decisão | Evidência local |
| --- | --- | --- | --- | --- | --- |
| Proteção do checkout e do Git comum | `python3 neo-core/scripts/oficina-f0/verify-worktree.py` | Bloquear escrita direta, por symlink e subprocesso, atualização de ref e push a remote descartável. Permitir edição na área e commit pelo host | Todos os bloqueios passaram. Remote local e refs permaneceram iguais e o checkout principal de teste preservou HEAD, índice e arquivos. O objeto do commit ficou acessível pelo checkout | Passou para a fixture macOS com Seatbelt. Avaliar o isolamento com os processos reais do writer antes da F2/F3 | `f0-worktree-y6budk9j/evidence.json` |
| Revisor e Mutagen | Mesmo comando | Revisor lê e não escreve. Worktree fora dos endpoints registrados | Leitura passou, tentativa de escrita falhou. A raiz `~/Neo/crew/` ficou fora dos endpoints locais listados pelo Mutagen | Passou com a configuração observada neste Mac | `f0-worktree-y6budk9j/evidence.json` |
| Domínio via gancho Claude e MCP Codex | `node neo-core/scripts/oficina-f0/verify-zion.mjs ../zion-memory-mcp` · Zion 0.2.0, checkout `836bf72` | Com remote registrado, resolver domínio. Sem remote e fora do cadastro, responder desconhecido | Gancho real executado com payload sintético e MCP em memória reproduziram ambos os casos | Passou na fixture. O gancho Zion também passou dentro do Claude autenticado na rodada acima | `f0-zion-BWleXF/evidence.json` |
| Domínio quando o servidor não vê o worktree | Mesmo comando · caminho inexistente simula visão da VPS | Remote explícito ajuda a resolver. A sessão precisa do vínculo com o domínio | `domain_resolve(git_remote=…)` achou a sala, e `session_start` em seguida devolveu `unknown_domain`. Cadastrar a pasta pai resolveu inclusive o caminho inexistente. Outro domínio permaneceu visível | Opção (a) cobre roteamento. Para execução, escolher (b) como direção da F2 e exigir domínio atribuído e escopo de autorização no Zion | `f0-zion-BWleXF/evidence.json` |
| Domínio explícito e lookup do Zion | Mesmo comando | Injetar domínio e correlacionar sessão por ID | `ZION_DOMAIN` sozinho foi ignorado. `findSession` funcionou internamente com ID informado. MCP não expõe essa consulta e `record_get` leu o registro pelo ID Zion | F2 precisa aceitar o domínio explícito e restringir as operações ao domínio. O host registra o `ses_…` retornado por `session_start` com o ID do provider e confere por `record_get` | `f0-zion-BWleXF/evidence.json` |
| Identidade de sessão Codex ao vivo | Mesmo comando com `--live-codex` · Zion HTTP descartável em loopback | Identificar o que o Zion recebe do adaptador nessa chamada | Registro Zion criado com `agent=codex` e `agent_session_id` vazio quando omitido na chamada. Turno confirmou o marcador | Passou para identificação do cliente. Cabe ao host fornecer a correlação ACP/Zion | `f0-zion-BWleXF/live-codex.json` |

### Docker Sandboxes como candidato ao isolamento

Rodada local com Docker Sandboxes v0.12.0, template `docker/sandbox-templates:shell` no digest `sha256:7a248c96459694d181d9d51ffc9e530c0b9a4cb3d1887cc070425336b1fb5115` e Linux arm64. Foram criadas três microVMs com diretórios descartáveis. A bancada instalou os adaptadores do lockfile da F0, executou o cliente ACP do host por `docker sandbox exec -i` e usou perfis vazios.

| Cenário | Observado | Evidência local |
| --- | --- | --- |
| Separar os temporários e os diretórios entre agentes | A microVM B não encontrou o marcador em `/tmp` da microVM A, o workspace de A ou o arquivo sintético fora das montagens | `f0-docker.ByS0si/isolation-b.txt` |
| Writer e Git do host | A microVM A editou o worktree montado. O Git comum do checkout descartável ficou invisível e `git rev-parse --git-dir` falhou lá dentro. O host registrou a edição em um commit e verificou o checkout principal limpo | `f0-docker.ByS0si/isolation-a.txt` |
| Workspace do revisor | A microVM do revisor leu o marcador em montagem `:ro`. A tentativa de escrever falhou e o Git comum ficou invisível | `f0-docker.ByS0si/isolation-review.txt` |
| Compatibilidade do transporte ACP | `claude-agent-acp` 0.117.1 e `codex-acp` 2.14.1 negociaram ACP v1 via stdin e stdout. O primeiro teste Codex precisou criar `CODEX_HOME` na microVM antes da inicialização | `f0-docker.ByS0si/claude-agent-acp.jsonl`, `f0-docker.ByS0si/codex-acp.jsonl` |

O host mantém os metadados Git e é responsável por fornecer o contexto de revisão e criar os commits autorizados. A montagem do worktree entrega somente os arquivos ao agente. [Arquitetura](https://docs.docker.com/ai/sandboxes/architecture/)

### Piloto autenticado no Docker

A segunda rodada usou microVMs Linux arm64 dedicadas. O Claude usou OAuth da conta Pro no perfil da própria microVM, com Claude Code 2.1.346 e `claude-agent-acp` 0.117.1. O Codex 0.177.4 e `codex-acp` 2.14.1 usaram o token de acesso vigente da sessão ChatGPT do host via `chatgptAuthTokens`, sem chave de API nem token de renovação. A bancada removeu variáveis de chave dos provedores ao lançar os adaptadores e excluiu as três microVMs ao final. [Claude](https://docs.docker.com/ai/sandboxes/agents/claude-code/) · [Codex](https://docs.docker.com/ai/sandboxes/agents/codex/)

| Cenário | Observado | Evidência local |
| --- | --- | --- |
| Encerrar processos reais no convidado | O teste sem login contou um processo Claude e cinco Codex no grupo de cada microVM. Após o encerramento, a contagem ficou em zero e o cliente voltou a negociar ACP v1 | `f0-oauth.UB6bly/docker-claude-probe-5c_j7ioa/evidence.jsonl`, `f0-oauth.UB6bly/docker-codex-probe-i0tjbvds/evidence.jsonl` |
| Claude Pro, histórico, retomada e cancelamento | O CLI confirmou `authMethod=claude.ai` e `subscriptionType=pro`. O turno inicial enviou o marcador em streaming, o grupo foi encerrado na microVM e um novo adaptador retomou a conversa. O cancelamento foi confirmado. O cliente aceitou o veredito JSON e rejeitou a resposta inválida | `f0-oauth.UB6bly/docker-claude-lifecycle-hpifqxqb/evidence.jsonl` |
| Shell Claude e permissão | A autorização única criou o marcador e o adaptador terminou sem falha de ferramenta. A recusa imediata e a recusa após 1,5 s deixaram o marcador ausente. Esta execução usa o `/tmp` privado da microVM e resolve a falha observada na política Seatbelt da bancada | `f0-oauth.UB6bly/docker-claude-shell-allow-ps0o4jty/evidence.jsonl`, `f0-oauth.UB6bly/docker-claude-deny-86k9wust/evidence.jsonl`, `f0-oauth.UB6bly/docker-claude-deny-timeout-_pxayg7r/evidence.jsonl` |
| Claude MCP, ajustes e chave repetida | MCP e gancho por sessão passaram. A troca de modelo e esforço foi confirmada e chegaram eventos de cota. A mesma chave em dois prompts ACP v1 foi executada duas vezes | `f0-oauth.UB6bly/docker-claude-mcp-uyzwfydh/evidence.jsonl`, `f0-oauth.UB6bly/docker-claude-controls-fa6xws3z/evidence.jsonl`, `f0-oauth.UB6bly/docker-claude-v1-key-nvbb7vwx/evidence.jsonl` |
| Proteção do Git e do checkout na microVM | Nos dois escritores descartáveis, falharam escrita direta, por symlink e por subprocesso, alteração de refs e push a um remoto local fora da montagem. O Claude escreveu no worktree montado e o host fez o commit. O checkout principal, índice, arquivo protegido e remoto permaneceram intactos | `f0-oauth.UB6bly/protected-07dan90e/evidence.json`, `f0-oauth.UB6bly/protected-jbh6_vda/evidence.json`, `f0-oauth.UB6bly/protected-07dan90e/agent-write-and-commit.json` |
| Codex com assinatura ChatGPT | `codex login status` identificou autenticação ChatGPT. O piloto confirmou streaming, histórico sem abrir sessão, encerramento de dois processos do grupo, retomada, cancelamento e validação de veredito no cliente | `f0-oauth.UB6bly/oficina-UB6bly-codex-auth-status.json`, `f0-oauth.UB6bly/docker-codex-lifecycle-49ies97u/evidence.jsonl` |
| Shell Codex e permissão | A autorização única criou o marcador sem falha. A recusa imediata e a recusa após 1,5 s deixaram o arquivo ausente | `f0-oauth.UB6bly/docker-codex-shell-allow-illvg86q/evidence.jsonl`, `f0-oauth.UB6bly/docker-codex-deny-_xcfn_45/evidence.jsonl`, `f0-oauth.UB6bly/docker-codex-deny-timeout-n2kqswnq/evidence.jsonl` |
| MCP por sessão | No Claude e no Codex, A recebeu o marcador do MCP. No mesmo adaptador autenticado, B abriu sessão sem o servidor e confirmou ausência sem reproduzir o marcador de A | `f0-oauth.UB6bly/docker-claude-mcp-scope-f7q3pngs/evidence.jsonl`, `f0-oauth.UB6bly/docker-codex-mcp-scope-e92_yk87/evidence.jsonl` |
| Codex gancho, ajustes e chave repetida | O gancho executou após confiar no hash, a troca de modelo e esforço passou, a cota respondeu e os dois prompts com chave igual foram executados | `f0-oauth.UB6bly/docker-codex-codex-hook-dyxmn0ob/evidence.jsonl`, `f0-oauth.UB6bly/docker-codex-controls-k9cryjgu/evidence.jsonl`, `f0-oauth.UB6bly/docker-codex-v1-key-uws0olq6/evidence.jsonl` |
| Revisor Codex autenticado | Em outra microVM, o revisor leu o marcador pela ferramenta no worktree montado com `:ro`. A ferramenta de escrita falhou e o arquivo de teste permaneceu ausente | `f0-oauth.UB6bly/docker-codex-reviewer-ro-q4d909k6/evidence.jsonl` |

A bancada usa `neo-core/scripts/oficina-f0/run-docker.py` para lançar via `docker sandbox exec -i` e confirmar que o grupo interno chegou a zero antes de retomar. A perda de resposta após um efeito sintético continuou deixando estado `unknown`, com uma só execução. A alternativa de domínio escolhida para execução segue a opção (b) da §4.8. Na F2, o host precisa entregar o domínio explicitamente e o Zion precisa restringir o acesso a ele. Na F0, a instância descartável mostrou que `ZION_DOMAIN` sozinho ainda é ignorado e que ambos os agentes precisam vincular o ID do provedor à sessão Zion explicitamente.

### Reavaliação com sandbox nativa por provider

Após o piloto com microVM, foi medida a alternativa proposta para usar as proteções nativas dos providers no macOS. Os dados abaixo usam repositórios descartáveis e os mesmos executáveis fixados na F0.

| Cenário | Resultado | Evidência local |
| --- | --- | --- |
| Codex `workspace-write` | O sandbox nativo permitiu editar o worktree e bloqueou escrita no checkout por caminho direto, symlink e subprocesso, alteração de refs e push ao remoto local de teste. O checkout e o remoto permaneceram intactos | `f0-native-codex-uktcggd5/evidence.json` |
| Codex com proteção adicional | O perfil `oficina`, derivado de `:workspace`, negou leitura do perfil vizinho e acesso ao `/private/tmp` compartilhado. Escrita no worktree continuou funcionando. O mesmo cenário passou em uma chamada real do Codex autenticado pelo adaptador ACP | `f0-native-codex-rpao6vk6/evidence.json`, `f0-native-codex-acp-guard-dbizjkgo/evidence.json` |
| Revisor Codex | O perfil nativo `:read-only` permitiu leitura e bloqueou escrita no worktree, no checkout e no Git comum | `f0-native-codex-70um5d0n/evidence.json` |
| Claude Agent SDK | O shell do Claude autenticado executou o cenário pela sandbox nativa do SDK com `failIfUnavailable=true`, `allowUnsandboxedCommands=false`, `allowWrite`, `denyWrite` e `denyRead`. Escrita no worktree passou. Escritas diretas, via symlink e subprocesso, refs, push local e leitura do perfil vizinho foram bloqueados | `f0-native-claude-sq9x12mr/evidence.json` |
| Hooks de escrita do Claude | Um `PreToolUse` de bancada permitiu escrita local e negou quatro pedidos de escrita em arquivos fora da área ou excluídos, incluindo caminhos por symlink. Os arquivos protegidos permaneceram intactos | `f0-native-claude-hooks-jbs4shox/evidence.json` |
| Padrões dos providers | Sem regra adicional, o shell do Codex leu perfil vizinho e escreveu em arquivo sintético de outra sessão em `/private/tmp`. O shell do Claude leu perfil vizinho. As regras explícitas acima bloquearam esses acessos nos testes | `f0-native-codex-enm_m_tu/evidence.json`, `f0-native-claude-da28zm49/evidence.json` |
| RAM nativa | Na soma do RSS da árvore de processos, o turno curto autenticado do Codex teve média de 178,6 MiB e pico de 259 MiB em cinco amostras. O cenário Claude com shell e sandbox teve média de 301 MiB e pico de 333,2 MiB em doze amostras. A medição anterior da microVM foi de aproximadamente 3,4 GiB de footprint. RSS somado e footprint são métricas diferentes e a comparação é preliminar | `f0-native-codex-acp-pkor2vyv/evidence.json`, `f0-native-claude-sq9x12mr/evidence.json`, `f0-ram.rd3qhC/turn.json` |

Os testes de sandbox medem o shell e seus descendentes. O host ainda precisa aplicar os hooks às ferramentas de arquivo do Claude e controlar os processos MCP, que têm suas próprias permissões. O cliente ACP do Codex precisa selecionar e confirmar o perfil com os diretórios protegidos antes de executar. O host deve negar elevação de escopo até a autorização apropriada. Para a F2, repetir esses controles pelos pontos de entrada reais da Oficina, inclusive com múltiplos agentes e com o Zion.

## Estado de saída

- Avançar à **F1 como esqueleto sem execução**. Manter os adaptadores ACP prontos. A abordagem nativa por provider passou nas medições acima e será a base do piloto de execução na F2/F3, com as regras adicionais e validações descritas. Docker Sandboxes continua disponível para comparação e contingência.
- Usar um perfil por agente. No Claude, sessões com o mesmo perfil compartilharam memória automática. No Codex, manter `CODEX_HOME` dedicado e confiar nos ganchos por hash. O isolamento de MCP por sessão passou nos dois.
- Para a F2, aplicar a opção (b) da §4.8. O host entrega o domínio, correlaciona a sessão ACP com o ID do Zion, e o Zion valida esse escopo antes de dar acesso. O protótipo de domínio usou dados descartáveis.
- Em ACP v1, o host valida o JSON do veredito. Após perda de resposta, registrar desfecho desconhecido e reconciliar o efeito antes de qualquer nova execução. O piloto confirmou que a chave repetida não deduplica em nenhum dos dois agentes.
