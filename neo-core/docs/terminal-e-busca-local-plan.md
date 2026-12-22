# Terminal e busca local no desktop

Plano de 07/12/2026, a partir da análise registrada no Zion (`ses_20261207_8xkh`). São quatro partes, implantadas separadamente e cada uma com arquivos, testes e critério de saída:

1. a falha de shell vai direto ao cérebro, sem o roteiro de recuperação do core;
2. `buscar_arquivos` com varredura direta, Kensaku em escopo configurado e Spotlight como último recurso;
3. faixa sem card dentro do sandbox do macOS, com o parser tree-sitter-bash;
4. `abrir_app`, que resolve o app pelo que está instalado.

**Situação em 08/12:** F0 e F1a no commit `3efbf9e`, F1b no `5a32bd0`. A F2a está em uso no Mac, sem commit, com janela de medição até 21/12. A F3a está em sombra até 14/12. F2b e F2c estão congeladas até 21/12. F3b, F3c e F4 estão pendentes.

## Premissas (confirmar na revisão)

| | Premissa |
|---|---|
| P1 | O terminal não é trocado por um agente pronto (Claude Code, opencode, Open Interpreter, Goose). Eles seriam um segundo cérebro, cada delegação ao Claude Code leva cerca de 13 s, e a proteção deles é mais fraca que a do `command_policy.rs`: na F0 do [plano do Claude Code](claude-code-delegation-plan.md), o modo `auto` gravou fora da pasta. Usamos peças prontas por baixo (sandbox, parser, motor de busca), e a decisão continua em código, no cliente. |
| P2 | O sandbox vale **só para o que roda sem card**. Instalar, apagar, acessar a rede e rodar script continuam com card e rodam no Mac de verdade depois do clique, como hoje. |
| P3 | A busca começa pela varredura direta do disco e, nas pastas com índice configurado, pelo Kensaku (sujeito à F2b). O Spotlight é o último recurso: entra quando a busca principal volta vazia **ou é cortada** pelo teto de entradas ou pelo prazo. Decisão de 08/12 (regra `mem_20261208_krvu` no Zion), que substituiu a P3 original, em que o Spotlight era o motor padrão. |
| P4 | Ficam fora: OpenShell (hospeda agente em contêiner e não governa o shell do Mac), OPA (o difícil da política são os fatos do disco, não a linguagem da regra), bubblewrap e nsjail (só Linux), E2B (sandbox na nuvem, sem acesso ao disco do Mac) e terminal persistente com PTY (sem demanda medida). |

## Linha de base (medida em 07/12)

Fontes: diários do core (`/app/logs/session-*.md`, 1.497 conversas de 01/06 a 07/12), log do desktop (`~/Library/Logs/com.neo.desktop/`, linhas `[policy]` de 08/11 a 07/12) e testes no Mac.

| Medida | Valor |
|---|---|
| Comandos de shell no Mac, últimos 30 dias | 121 (72 do cérebro, 49 do classificador) |
| Falha nos resultados de comando | 11% nos últimos 30 dias (19 de 178); 52% de junho a novembro (191 de 369) |
| Roteiro de recuperação (`### Recovery` no diário), últimos 30 dias | 10 execuções: 7 sem ação, 2 `retry`, 1 `respond` |
| Política do desktop, 08/11 a 07/12 | 64 comandos rodaram sozinhos e 90 pediram card. 48 dos 90 foram por "construção de shell que eu não confiro"; em pelo menos 16 desses a única construção era `2>/dev/null` ou `2>&1` |
| Comandos de busca (`find`, `mdfind`, `grep -r`), últimos 30 dias | 19 de 121; os de arquivo do usuário são `find` por nome com `-maxdepth` |
| Pedidos de "achar arquivo no Mac", 6 meses (3.546 mensagens) | 22 mensagens casaram com o filtro; lidas uma a uma, cerca de 10 eram pedido real, todos por nome ou pasta; nenhum por conteúdo do disco. Os pedidos por conteúdo eram sobre conversas antigas, que o [índice de contexto](indice-de-contexto-plan.md) cobre |
| Spotlight neste Mac | nome no disco inteiro em 0,12 s; texto dentro de PDF em 1,5 s |
| Instalação e `sudo`, 6 meses | 1 instalação (`pip install --user`), nenhum `sudo` |
| Abrir ou controlar app, 6 meses | 55 pedidos. Abrir app pelo nome: 17, com 3 falhas (2 apps que não estavam instalados, 1 por aspas quebradas no nome). Abrir arquivo ou pasta: 14, sem falha. `osascript`: 20, com 8 falhas, todas tentando controlar aba de navegador (volume, mudo, URL, JavaScript) |

Teste do seatbelt no Mac (perfil: lê tudo, grava só no temporário, sem rede), **rodado pelo terminal do editor, não pelo app Neo**. Funcionaram: listar `/Applications`, Spotlight de apps e de arquivos, `brew list`, `which`, ler `~/Documents`, `osascript` simples e `open -a` chegando ao LaunchServices. Foram bloqueados: gravar na Área de Trabalho e `curl`.

**Não medido ainda:**
- quantos cards foram aprovados e quantos foram recusados (o log diz só que o card apareceu);
- o comportamento do sandbox com o processo responsável sendo o app Neo (permissões TCC);
- o Kensaku.

A F0 transforma as medições avulsas de 07/12 em script versionado, e o plano compara com ele.

## Classe do defeito

| Defeito | Onde está | Onde mais morde |
|---|---|---|
| O core adivinha o próximo comando a partir do texto do erro, antes do cérebro ver a falha. O roteiro é da época do Linux (flatpak, snap, dpkg) e tem um LLM utilitário cuja resposta é usada sem conferência | `modules/desktop/ai_service.py`: `_recover_from_tool_error`, `_build_diagnostic_command`, `_find_app_from_diagnostic`, `_extract_program_name`, o ramo `_is_diagnostic` de `process_tool_result` e `gui_launched` em `_detect_error_type` | `fai_20261207_yd6c` (o passo 1.5b monta `mkdir -p … && : >` com `requires_approval=False`; no desktop o card aparece porque o `$` cai no Ask, mas a explicação diz "Criando…"); `fai_20261207_y7rg` (`execute_command` não entra no roteiro); `fai_20261207_sf9m` (busca de programa só em Linux); o prompt utilitário manda "Para permissão → adicione sudo"; o LLM utilitário escolhe `tool_name` e `requires_approval` sem validação, inclusive `execute_command` (ver a próxima linha) |
| O desktop roda `execute_command` sem conferir que ele mesmo o aprovou (`fai_20261207_wcws`) | `neo-desktop-tauri/src-tauri/src/services/ai_agent.rs`: no ramo de `execute_command`/`run_command`, só `run_command` passa por `command_policy::evaluate`; `execute_command` só é vetado se o core mandar `requires_approval=true` | Qualquer caminho do core que monte `execute_command` com conteúdo vindo de LLM pula o card. Hoje o caminho legítimo é um só (`process_command_approval`, depois da aprovação); o outro é a recuperação acima. A regra do projeto diz que a decisão mora no cliente porque o core monta argumentos de LLM, e este ramo confia no core |
| A política lê o comando com um parser próprio que recusa o que não entende, e o card sai por causa da sintaxe, não do risco | `command_policy.rs::parse` (`>`, `<`, `(`, `$`, crase, `{`, `[` → `None` → Ask) | 48 de 90 cards em 30 dias; os comandos de leitura do cérebro (`grep -rn … 2>/dev/null`, `find … 2>/dev/null \| head`); passo de plano com card local |
| O sistema operacional não garante o que a política liberou sozinha: o comando roda com os poderes do app | `shell.rs::run_limited` (o único executor), chamado por `ai_agent.rs::run_command_blocking` e `local_jobs.rs` (o comando Tauri `execute_command` saiu em 08/12) | Toda exceção futura do parser vira escrita ou rede sem card. Comando liberado pode ler credencial (`.env`, `.ssh`): a política pergunta quando o alvo é sensível, mas só se ela enxergar o alvo |
| A busca de arquivo do usuário é montada em shell pelo modelo | O cérebro usa `run_command` com `find ~/… -maxdepth N -iname … 2>/dev/null` | Profundidade limitada, `~/Library` e pastas ocultas de fora, card por causa do `2>/dev/null`; também "onde fica o projeto X", "cadê o arquivo", `grep -rn` em projeto e "que apps eu tenho" |
| O nome do app é adivinhado pelo modelo, sem consultar o que está instalado, e passa por aspas de shell | `run_command` com `open -a "<nome>"` | Apps que não estão instalados (navegador errado), nome com espaço escapado duas vezes, abrir arquivo com app e mostrar no Finder |

**Fora deste plano (falha própria no Zion, `fai_20261207_sy5q`):** controlar aba de navegador por AppleScript, que respondeu por 8 das 8 falhas de `osascript`. O caminho certo é a extensão (`ext_bridge`), não o shell.

---

## F0. Medição reproduzível

**Entrega:** `neo-core/scripts/medir_terminal.py`, lido no container por stdin (`ssh contabo-neo 'docker exec -i neo-core python -' < neo-core/scripts/medir_terminal.py`), sem cópia na VPS. Ele imprime só contagens, nunca comando, caminho ou mensagem: o repo é público e os diários são pessoais. O script mede, por janela de 30 dias e antes dela:

- comandos de shell por origem (`raw_command`, `run_command (cérebro)`) e por categoria (listar, buscar, ler, mexer em arquivo, abrir app, script, rede, sistema);
- resultados (sucesso ou falha) e tipo de erro;
- blocos `### Recovery` e `Escalando ao cérebro`;
- comandos com `2>/dev/null` ou `2>&1`;
- pedidos de busca local (o filtro de 07/12; a leitura manual fica fora do repo);
- abrir e controlar app por tipo.

No Mac, um script de shell junto conta `[policy] auto`, `[policy] pede` e os motivos no log do desktop.

**Saída:** os números da linha de base se reproduzem (com a variação natural da janela).

**Feito em 07/12.** O script ficou em `neo-core/scripts/medir_terminal.py`, mais `neo-core/scripts/medir_politica_desktop.sh` para o log do Mac.
- Ele data cada bloco pela interação. Os 265 diários antigos sem essa linha usam a data do arquivo, e o script mostra essa contagem no topo.
- Nos 30 dias até 07/12: 123 comandos (73 do cérebro, 50 do classificador) e 19 falhas em 182 resultados. Antes disso: 191 falhas em 369.
- Política no log do Mac: 156 linhas, das quais 48 são "construção de shell". Bate com a linha de base.

## F1. A falha de shell vai direto ao cérebro (parte 1)

### F1a. Core

- Em `process_tool_result`, uma falha de `run_command` ou `execute_command` fora de plano segue o caminho que já existe: `_pode_escalar_ao_cerebro` → `_resume_after_command` com `_escalated=True`. O cérebro recebe a saída, o erro e o código de saída, o mesmo que Claude Code e Codex devolvem ao modelo.
- Saem `_recover_from_tool_error`, `_build_diagnostic_command`, `_find_app_from_diagnostic`, `_extract_program_name` (se mais nada a usar), o ramo `_is_diagnostic` e o `gui_launched`. `_detect_error_type` fica só como rótulo no diário, se o `slog` ainda o usar.
- Com `neo_brain_shell_enabled` desligado ou já escalado, a resposta é a mensagem honesta com o erro (o `else` de hoje).
- Ferramenta nomeada (`save_generated_file`, `write_file` etc.) não muda: o roteiro já devolvia `None` para ela.
- Plano (PlanManager) não muda: ele tem o próprio ramo de falha, antes deste.
- Conferir os outros usos de `MAX_TOOL_RETRIES` antes de mexer nele.

**Testes:**
- `tests/test_diagnostico_de_permissao.py` passa a afirmar que "permissão negada" escala ao cérebro sem nenhum comando montado pelo core.
- Saem de `tests/test_client_tool_error_recovery.py` os testes do roteiro (`test_recovery_skips_*`); os de bloqueio de `/workspace` e de `file_id` ficam.
- Novo: para `run_command` e `execute_command`, com permissão negada, programa inexistente, caminho inexistente e `exit 1`, o core não emite `tool_request` nem `command_request` próprio e chama `_resume_after_command` uma vez. Com a flag desligada ou já escalado, sai a mensagem.
- `tests/test_nomes_indefinidos.py` continua passando.
- A suíte inteira roda pelo `.venv` antes de salvar, porque salvar no core é publicar.

**Feito em 07/12 (em produção às 20:30 UTC; commit `3efbf9e`).**
- `modules/desktop/ai_service.py` perdeu 808 linhas: os seis métodos do roteiro (incluindo `_caminho_do_erro_de_permissao`, que veio da 5q82), o ramo `_is_diagnostic` e o `MAX_TOOL_RETRIES`. O `grpc_server.py` deixou de passar `_is_diagnostic`.
- Testes: saiu `tests/test_diagnostico_de_permissao.py`, e `tests/test_client_tool_error_recovery.py` ficou só com a trava de `/workspace`. Entrou `tests/test_falha_de_shell_vai_ao_cerebro.py`, com 14 casos: 5 tipos de erro × 2 ferramentas, a flag desligada, a falha já escalada, a ferramenta nomeada e a conferência dos argumentos que o `grpc_server` passa.
- Suíte: 7.958 passam. As 3 falhas que restam são as mesmas na cópia sem a mudança (`auth/test_route_coverage`, `channels/test_judge_on`, `test_cognitive_fim_das_rodadas`).
- E2E 1 (`a4251ff0`, permissão negada) e E2E 2 (`7e8bdbc9`, `grep` sem resultado): os dois comandos rodaram sem card. O diário mostra `Escalando ao cérebro` e nenhum `### Recovery`, e as respostas estão certas.
- O E2E 3 (`magick -version`) depende do clique no card, porque `magick` não está na lista da política.
- O WhatsApp também grava `### Recovery`, com tipos próprios. Por isso o script separa "roteiro de recuperação do shell" e o critério de 7 dias olha só essa seção.

### F1b. Desktop: só executa o que aprovou

- Ao aprovar um `command_request` (clique ou auto-aprovação da política), o cliente guarda `(texto do comando, origem: clique | auto, momento)`, numa entrada de uso único com validade curta.
- Um `execute_command` que chega do core só roda se casar com uma entrada guardada, que é consumida. Sem entrada, o cliente recusa com um resultado explicado ("comando sem aprovação registrada neste aparelho — não executado"). O core não aprova comando.
- A origem guardada é o que a F3 usa para escolher entre sandbox e execução normal.

**Testes Rust:** comando aprovado roda uma vez; o mesmo texto de novo é recusado; texto diferente do aprovado é recusado; entrada vencida é recusada.

**E2E** (prompts injetados pela `/v1/input`; o clique no card fica com o Daniel):
1. "lista o conteúdo da pasta /private/var/root do meu mac" (permissão negada; mesma cena de `a80272f8`);
2. "roda `magick -version` no meu mac e me diz a versão" (programa que pode não existir; cena de `a0535e77`);
3. "mostra o que tem em ~/Desktop/pasta-que-nao-existe-neo" (caminho inexistente, outra instância da classe).

Em cada um, o diário tem `Escalando ao cérebro` e nenhum `### Recovery` nem `Auto-diagnosing`, e a resposta explica a falha sem pedir que o Daniel rode nada.

**Saída:**
- os 3 E2E passam;
- yd6c, y7rg e sf9m vão para `fixed` com o commit;
- `fai_20261207_wcws` vai para `fixed` com o commit da F1b;
- 7 dias depois, nenhum `### Recovery` no diário.

**Reversão:** `git revert` (é remoção de código).

**F1b feita em 07/12 (no app em uso).**
- A trava mora em `command_policy.rs`: o card oferecido, a aprovação (clique ou política) e o consumo único pelo texto exato, com validade de 5 minutos. Um `command_id` que chega com dois textos não vale. O Parar apaga tudo.
- `ai_agent.rs` recusa o `execute_command` sem aprovação com "comando sem aprovação registrada neste aparelho". A recusa volta ao cérebro pelo caminho da F1a.
- 204 testes Rust passam, 4 deles novos.
- E2E do caminho automático: `d6da4324` (`[policy] executa o aprovado (Auto)`).
- Caminho do clique validado no uso normal em 07/12: 11 aprovações, 11 execuções `(Clique)`, nenhuma recusa indevida, e o card recusado não rodou.
- O comando Tauri `execute_command` (`commands/mod.rs`) rodava shell a pedido da tela, sem política, e nada na interface o chamava. Saiu em 08/12, junto com o `executeCommand` de `tauriApi.ts` e do `CommandService`: script nenhum no webview chega mais ao shell sem a política. O caminho do Neo (`run_limited` depois da aprovação registrada) não mudou; E2E `3d1d8d37` (`echo`, aprovado pela política).

## F2. `buscar_arquivos` (parte 2)

### F2a. Ferramenta com Spotlight e ripgrep

**Contrato:**

| Argumento | Uso |
|---|---|
| `nome` | parte do nome, sem diferenciar acento nem maiúscula |
| `conteudo` | texto dentro do documento ou do código |
| `significado` | descrição do assunto quando o usuário só sabe do que trata o arquivo |
| `variantes` | até duas expressões curtas em português propostas pelo cérebro para buscar o assunto |
| `sem_indice` | quando `true`, faz apenas a varredura local. Os pedidos comuns usam a busca híbrida |
| `tipo` | `pdf`, `planilha`, `documento`, `imagem`, `video`, `audio`, `app`, `pasta`, `codigo` |
| `pasta` | limita a busca a uma pasta |
| `modificado_desde` | data ISO |
| `limite` | padrão 20, teto 100 |

Pelo menos um entre `nome`, `conteudo`, `significado` e `tipo` é obrigatório.
Quando houver `conteudo`, a consulta literal tem prioridade.

**Motores, na ordem escolhida pelo desktop**

- **Kensaku**, quando há índice configurado para o escopo. Se o escopo for misto, a consulta ao índice e a varredura rodam em paralelo, com deduplicação por caminho.
- **Varredura local**, quando falta evidência no Kensaku ou o escopo não está no índice. Percorre a pasta com `ignore` e extrai o texto sob demanda. Sem pasta indicada, começa pela pasta pessoal e prioriza Downloads, Área de Trabalho e Documentos. Teto de 20 mil entradas e prazo de 6 s, com 1,4 s reservados ao Spotlight. Pula pastas ocultas e o que o `.gitignore` declara (dependências, builds, caches) em todo modo de busca; só a busca por um nome oculto (`.algo`) entra nelas. O resultado sinaliza limites de tempo, tamanho e acesso.
- **Spotlight**, último recurso: entra quando a busca principal volta vazia ou é cortada pelo teto de entradas ou pelo prazo. No corte, os achados da varredura e os do Spotlight são unidos e reordenados pelo nome (motor `varredura_local+spotlight`). O cliente chama `mdfind` direto, com argumentos escapados e `-onlyin` para a pasta. Nas buscas por significado, ele entra depois das reformulações, quando nenhuma trouxe evidência ou alguma foi cortada.

A varredura lê texto simples com o motor do ripgrep. Para Word e RTF, usa `textutil`. Para PDFs com texto e formatos com importador disponível, usa `mdimport -t -o` e lê o resultado temporário do importador. As extrações não são enviadas ao índice e o arquivo temporário é removido ao fim. PDFs só de imagem podem ficar sem texto extraível.

As sessões de bancada da varredura e da busca híbrida estão em [busca-local-bancadas.md](busca-local-bancadas.md).

**Acesso:** as regras de `file_ops::access_for`. Sensível (`.ssh`, `.env`, chaves, keychain) não aparece; pasta de sistema não aparece; `~/Library` só aparece quando é a `pasta` pedida.

**Saída:**
- uma lista com `caminho`, `tipo`, `tamanho`, `modificado` e, na busca por conteúdo, um trecho de uma linha;
- o total encontrado, o motor usado e os cortes;
- o tamanho passa por `bound_tool_result`.

**Desktop:** novo `src-tauri/src/services/busca_arquivos.rs`. Entra em `file_ops::client_tools()` e é despachado em `ai_agent.rs` no mesmo braço de `read_user_file`. É só leitura, então não tem card.

**Core:**
- schema em `modules/desktop/tools.py`;
- entra em `_ANNOUNCE_REQUIRED_TOOLS`, para que só o cliente que anuncia receba a ferramenta;
- a retomada segue o caminho de `read_user_file` (`_resume_after_file_tool`);
- os caminhos achados passam por `_record_disk_evidence`, então a guarda de fundamentação os considera vistos;
- a regra do `run_command` no prompt do cérebro ganha "para procurar arquivo, use `buscar_arquivos`";
- o classificador não ganha a ferramenta nesta fase;
- o teto de itens mostrados ao modelo fica no `neo.toml` (`[busca_arquivos]`); os tetos duros ficam no Rust.

**Testes:**
- Rust: montagem e escape da consulta do Spotlight, filtro de sensíveis, teto e corte, ripgrep numa pasta temporária com `.gitignore`;
- Rust só no macOS (`#[cfg(target_os = "macos")]`, `#[ignore]` fora do Mac): Spotlight acha um arquivo criado no temporário depois de indexado;
- core: gate por anúncio, schema e retomada.

**E2E:**
1. "onde fica o projeto zion no meu Mac?" (cena real);
2. "procura no meu Mac uma planilha com 'orçamento' no nome";
3. "acha um pdf no meu Mac que fale de 'nota fiscal'" (conteúdo).

No diário, cada um tem `buscar_arquivos` e nenhum `find` pelo `run_command`.

**Saída:**
- os 3 E2E sem card e com a resposta certa;
- em 14 dias, os comandos de busca pelo shell caem para perto de zero, excluindo `grep` em projeto que o cérebro use para ler código.

**Em uso no Mac desde 07/12.**

- O desktop anuncia `buscar_arquivos` ao cérebro. Quando o classificador monta uma busca de arquivo no shell, o turno vai ao cérebro com `buscar_arquivos` na mesa. Comandos de terminal pedidos explicitamente seguem a rota normal. Regra revista em 08/12 (`fai_20261208_wxwr`, abaixo).
- O Spotlight combina os termos de conteúdo e pode extrair uma linha pelo importador do documento. Em projetos, o ripgrep pesquisa texto literal e respeita o `.gitignore`. A varredura de um volume com índice desligado sinaliza cobertura parcial.
- Em 07/12, os três testes pelo desktop usaram o Spotlight com um despacho cada e zero pedidos de aprovação ou chamadas de shell. Projeto Zion `db6f3bef`, planilha sintética `df5b0596` e PDF sintético `e6736d73`. O PDF devolveu o trecho esperado. Os arquivos sintéticos foram removidos após a conferência.
- Rust com 214 testes aprovados e 20 ignorados na suíte padrão. O teste de Spotlight em pasta indexável passou em execução dedicada. Core com 7.936 testes aprovados e as mesmas 29 ocorrências da base comparada no mesmo ambiente.
- Acompanhar a incidência de buscas pelo shell a partir de 07/12 às 21h58 (Fortaleza). A janela de 14 dias fecha em 21/12 às 21h58.

**Regressão observada no uso real em 07/12**

- A sessão `ce686292-0de8-43b0-a204-5f2f8772b8d7` fez 23 buscas. Vinte e duas voltaram vazias e a única busca com resultado levou a um upload de arquivo sem relação com o pedido.
- A busca por nome aceita termos separados por espaços, hífens e sublinhados. O filtro `documento` inclui PDFs e preserva `pdf` como tipo do resultado. O cérebro começa pelos termos distintivos, encerra consultas repetidas sem novos resultados e devolve o caminho quando o pedido é localizar o arquivo.
- A repetição no Mac, sessão `31179fb0-2183-4995-a8fa-e6095c28b98e`, encontrou o PDF certo com seis chamadas de `buscar_arquivos`, sem shell, card ou upload. Rust com 216 aprovados e 20 ignorados. Core com 7.937 aprovados e as mesmas 29 ocorrências da base comparada.

**Revisão de 08/12: varredura cortada e busca vazia**

- **Varredura cortada (`fai_20261208_tx4k`).** Com a varredura como motor padrão, a busca por nome desde a pasta pessoal gastava o teto em pastas de build e de código: Documents tem 544 mil entradas, e o teto acabava em cerca de 3% dela. O Spotlight só entrava no vazio, então um nome que também aparecia na faixa percorrida devolvia só os falsos. Agora a varredura pula ocultos e ignorados também na busca por nome, e o corte chama o Spotlight (`precisa_do_ultimo_recurso` em `busca_arquivos.rs`; o mesmo critério na busca por significado). Quando o Spotlight percorre o índice sem corte próprio, o teto e o prazo da varredura deixam de marcar a busca como parcial (`juntar_com_spotlight`).
- Medido pelo `run` do desktop contra a pasta pessoal: "studeo" devolvia 3 itens de páginas salvas num projeto, com `teto_entradas`, e nunca `~/Documents/studeo`; depois, `~/Documents/studeo` vem em primeiro, em 1,7 s. "revolucao francesa" e "zion-memory-mcp" continuam certos.
- **Busca vazia volta ao cérebro (`fai_20261208_9y77`).** O core encerrava o turno com frase pronta quando a primeira busca por significado não trazia evidência, mesmo com o pedido apontando uma pasta. Saiu o encerramento: o resultado vazio volta ao cérebro com todas as ferramentas, e a nota diz que o vazio vale só para os filtros usados. A guarda `_busca_no_disco_repetida` segura o laço.
- Testes: Rust 239 aprovados e 24 ignorados (3 novos); core 8.070 aprovados e as mesmas 3 falhas de antes (2 testes novos, que falham no código antigo).
- E2E pelo Neo Desktop em 08/12:
  - "onde fica a pasta do Studeo no meu Mac?" (`17a80422`): respondeu `~/Documents/studeo`;
  - o pedido da 9y77, ler a última resposta do Codex em `~/.codex` (`1fd9800b`): o turno seguiu até a resposta, sem a frase pronta;
  - o E2E 1 da F2a refeito na ordem nova, "onde fica o projeto zion no meu Mac?": `1b3d9f8e` achou o projeto, mas avisou cobertura parcial; depois de `juntar_com_spotlight`, `6ef4def4` respondeu só o caminho, em 9 s.
- Falta conferir no diário dessas sessões o motor e os cortes de cada `buscar_arquivos`.
- **Rota do classificador (`fai_20261208_wxwr`).** O `_pedido_de_busca_local` trocava a rota quando as palavras do pedido pareciam busca no disco, jogava fora o comando que o classificador tinha montado e deixava só `buscar_arquivos` na primeira rodada. Foi ele que levou o pedido de ler `~/.codex` para a busca por assunto, perdendo o `ls -t ~/.codex` do classificador. A medição nas mensagens reais (3.786 interações) achou poucos casos e, antes da ferramenta, metade errada: 2 de 4.
  - Agora a troca olha o comando, não as palavras. A rota só muda quando o classificador monta uma busca de arquivo no shell (`find`, `mdfind`, `locate`, `fd` ou `rg --files`, em qualquer trecho do comando) e o pedido não pediu o terminal (`_classificador_montou_busca_no_shell`). Listar, ler ou qualquer outro comando segue a rota escolhida. Saíram as três expressões de palavras e a restrição da primeira rodada: o cérebro recebe todas as ferramentas.
  - Testes: core com 8.067 aprovados e 5 falhas que também falham na base sem a mudança. O teste novo cobre buscas em trecho com `cd`, `sudo`, variável e caminho absoluto, comandos de leitura que seguem a rota e pedidos que citam o comando.
  - E2E pelo Neo Desktop em 08/12, sem nenhum `find` executado:
    - o guia do pró-labore (`cce1844d`): achou o PDF em `~/Downloads/documents`, sem shell;
    - "dá uma olhada nos .txt da pasta …" com dois arquivos de teste (`e1b9c8c2`): o `ls | grep` do classificador seguiu, o Neo leu os dois com `cat` e opinou com os números dos arquivos. A pasta de teste foi apagada;
    - a última resposta do Codex em `~/.codex` (`5a880caf`): a resposta bate com a sessão mais recente do Codex no disco;
    - "procura na minha pasta Downloads os PDFs que têm boleto no nome" (`7a26ed78`): achou o único `boleto.pdf`.
  - Falta conferir no diário a decisão do classificador nesses turnos e o evento "Busca no disco do usuário".
  - Visto no E2E dos `.txt`: o mesmo `cat` rodou duas vezes. Era o seguimento da rota de comando do classificador, que não lembrava os próprios passos (`fai_20261208_dcc4`, corrigida à parte: os passos atravessam a cadeia, o passo repetido não é despachado e a resposta lê todos).
- **Quem fecha o pedido depois do Mac (`fai_20261208_ajh4`).** O mesmo pedido de ler os `.txt` de uma pasta e opinar caía em quatro caminhos, e só o cérebro tinha os passos e as guardas. Em prod, sem commit:
  - o fim do plano (completo ou parado num passo sem comando) vai ao cérebro com a saída inteira de cada passo que rodou e a lista do que ficou por fazer; antes era o molde `build_final_response`, que lista os passos e não responde (b59977de);
  - a cascata que estaciona no cliente guarda as ordens descartadas, e o resultado do comando vai ao cérebro com elas (894e7b85);
  - o cérebro que recebe o pedido nessas entregas, e na falha de um comando, volta com o metadado do turno (`client_tools`) e o dono; antes recebia os argumentos do comando;
  - todo passo entregue leva a pasta em que rodou (`cd <pasta> && …`); sem ela, `find .` devolvia `./a.txt` sem caminho;
  - uma rodada do cérebro com duas ações no Mac despachava só a primeira e descartava a outra sem aviso; agora elas seguem uma de cada vez (fila do lote), e o que não vai ao Mac volta como aviso;
  - caminho de arquivo que não apareceu no pedido nem em nenhuma saída volta ao cérebro para conferir (`ls` ou `buscar_arquivos`) em vez de abrir o seletor; o seletor abre se ele insistir no mesmo caminho. Dois turnos de teste (66c3cfee, 8593b6c2) ficaram parados sem nenhuma ação no desktop; a hipótese é o seletor aberto esperando clique, sem confirmação no diário.
  - E2E: c2118f86 (plano: `find` + `cat` dos dois arquivos e opinião com os números) e 56c09623 (cérebro: sem seletor, mas leu só `ideias-cafeteria.txt`, que ele conhecia de uploads anteriores dos testes). A leitura de um arquivo só é escolha do modelo, não perda no caminho; não há guarda para isso.
  - Testes: `tests/test_continuacao_no_cerebro.py` (12); suíte com 8.084 aprovados e as 5 falhas da base.

### F2b. Bancada do Kensaku (com o ok do Daniel)

**Congelada até 21/12.** A linha de base registra cerca de 10 pedidos reais de achar arquivo em 6 meses, todos por nome ou pasta. Nos pilotos, o ganho por significado veio da reformulação, que vale sem índice, e o do Kensaku ficou no OCR. Reabrir se a janela de 14 dias da F2a mostrar pedidos por assunto ou por conteúdo.

- Usar uma versão fixa a partir da release do GitHub e ler o código dessa versão (MIT, Rust + Tauri).
- Começar com uma pasta isolada. Qualquer ampliação do índice depende da definição do novo escopo com Daniel.
- **Régua:** as buscas reais dos diários mais 20 escritas pelo Daniel (incluindo buscas por significado, sem o nome do arquivo), com a resposta certa marcada por ele. Fica **fora do repo**, porque é pessoal.
- Medir, para a busca sem índice e para o Kensaku:
  - acerto entre os 5 primeiros, separado em nome, conteúdo e significado;
  - latência;
  - tamanho do índice;
  - CPU e memória durante a indexação e em repouso;
  - ganho do OCR.
- **Critério de adoção:** com a P3 de 08/12, a referência é a busca sem índice (varredura, com o Spotlight no fim). O Kensaku entra no uso diário se, na régua, acertar pelo menos 5 casos a mais que ela no modo `significado`, sem perder nos outros modos, e com custo em repouso dentro do limite fixado antes da medição. As duas pontas usam as mesmas reformulações, para separar o ganho do motor do ganho das variantes. O desktop consulta o índice só para leitura.
- **Risco:** o projeto é novo (poucas estrelas, um mantenedor). Daí a versão fixada, a leitura do código e uma saída simples (desinstalar e remover o índice).

**Pilotos de 07/12** (tabelas e sessões em [busca-local-bancadas.md](busca-local-bancadas.md))

- Numa pasta isolada, com 17 consultas, o Kensaku 1.0.20 empatou com o Spotlight em conteúdo (5/5), perdeu em nome (1/5; 5/5 com o filtro `name:`), ganhou um caso por significado (1/5 contra 0/5) e dois por OCR (2/2). Ocupou cerca de 490 a 570 MB de memória.
- Num segundo teste, a primeira reformulação em português levou a busca por significado de 2/8 para 8/8 acertos. O ganho veio da reformulação, que também vale sem índice (o Spotlight achou o documento com as variantes do cérebro na sessão `002d007d`).
- A adoção segue pendente da régua completa e de uma medição em uso contínuo.

Para pedidos por significado, o cérebro pode preservar a descrição original e propor uma variante com termos prováveis do documento em português. Por exemplo, “dinheiro que gastei a trabalho” pode virar “reembolso de despesas de viagem”. O desktop executa as consultas no mesmo escopo e agrupa os candidatos pelo caminho. Testar uma segunda variante quando faltar evidência nos primeiros resultados. A posição serve para ordenar candidatos, enquanto nome ou trecho precisa sustentar a resposta ao usuário. Filtros de tipo, pasta e data ficam fora do texto reformulado e continuam aplicados localmente.

Na bancada completa, usar as mesmas consultas e filtros para comparar Spotlight e Kensaku, ambos com e sem a reformulação gerada pelo Neo Core. Medir acerto no primeiro resultado e nos cinco primeiros, falsos positivos quando o arquivo está ausente, e latência da busca completa. A comparação distingue o ganho das variantes do ganho do motor.

**Integração de teste**

- O cérebro propõe as variantes no próprio despacho de `buscar_arquivos`. O desktop roda a descrição original e a primeira variante em paralelo. A segunda fica reservada para o caso em que não haja nome ou trecho com os termos buscados. Os caminhos são deduplicados e os resultados com evidência vêm primeiro.
- `buscar_arquivos_significado` é uma capacidade anunciada pelo desktop. Clientes anteriores recebem a primeira reformulação como busca por conteúdo, usando o contrato já disponível.
- O Kensaku é opcional e usa um índice separado já construído. O processo do Neo Desktop recebe `NEO_KENSAKU_CLI` com o caminho absoluto da CLI 1.0.20, `NEO_KENSAKU_DATA_DIR` com a pasta de dados do Kensaku, e `NEO_KENSAKU_PASTAS` com as raízes autorizadas separadas por `:`. Para uma única raiz, aceita também `NEO_KENSAKU_PASTA`. O desktop confere se essa lista coincide com as raízes do índice antes de consultá-lo. Uma busca por pasta usa a interseção com esse escopo. Os filtros são reaplicados aos arquivos reais e os trechos do índice exigem tamanho e data de modificação compatíveis.
- A busca por significado no Spotlight aceita flexões simples em português, como `viagem` e `viagens`. O desktop aplica o tipo conhecido pelo arquivo mesmo quando os metadados do Spotlight sugerem uma categoria mais ampla.
- O caminho só serve de fundamento para uma operação de arquivo quando a busca por significado devolve evidência no nome ou no trecho. O cérebro avalia a relevância dessa evidência para o pedido original. Busca vazia ou sem evidência volta ao cérebro, porque o vazio vale só para os filtros usados e o pedido pode trazer outra pista, como pasta, nome ou tipo (`fai_20261208_9y77`).

As sessões do teste de integração estão em [busca-local-bancadas.md](busca-local-bancadas.md).

### F2c. Busca local em dois níveis

**Etapas 1 e 2 descongeladas em 09/12 (decisão do Daniel); a etapa 3 segue congelada até 21/12, junto da F2b**, porque é a única que instala o Kensaku e cria índice no Mac. As etapas 1 e 2 não dependem dele: rodam com varredura, ripgrep, importadores e Spotlight. Cada etapa tem abaixo arquivos, testes, prompts de E2E e critério numérico. O roteiro de execução, passo a passo, está em [f2c-busca-em-dois-niveis-implementacao.md](f2c-busca-em-dois-niveis-implementacao.md). A decisão de ampliar a busca tem um dono só: o desktop escolhe os motores e quando ampliar; o core só barra a busca repetida; o cérebro escolhe outra modalidade quando o pedido traz outra pista.

Uma solicitação usa `buscar_arquivos`. O Core identifica a intenção e passa os filtros. O Desktop escolhe os motores, decide quando ampliar e devolve caminhos, trechos e cobertura. O refinamento de um pedido anterior, como informar que o arquivo é PDF, mantém o restante da consulta.

#### Nível 1. Busca rápida

- **Nome, caminho ou arquivo recém-criado.** Começar pelo disco, priorizando a pasta e os filtros do pedido.
- **Palavra-chave ou frase em documento.** Usar o Kensaku onde houver cobertura e trecho compatível com o arquivo atual. Na área sem cobertura, extrair o texto sob demanda. Busca em escopo misto pode usar os dois motores em paralelo.
- **Assunto.** Usar uma consulta curta em português, com as pistas distintivas do pedido. O título e o tipo podem sustentar uma localização. Um pedido de palavra-chave exige que o termo apareça no trecho.
- **Decisão de ampliar.** Para localizar um arquivo, encerrar quando houver evidência suficiente. Para pedidos por todos os resultados, exigir cobertura do escopo antes de afirmar completude. Cortes de tempo, quantidade de entradas e acesso são sinais de cobertura parcial.

#### Nível 2. Busca ampliada

- Para assunto, testar uma variante adicional em português. Em busca literal, preservar o termo e os filtros originais.
- Varredura das áreas ainda não cobertas e verificação direta de arquivos novos ou com trecho indexado desatualizado. Reaproveitar o texto já extraído no mesmo pedido para avaliar as variantes. Deduplicar os caminhos.
- Usar o Spotlight somente se as tentativas principais ficarem sem evidência suficiente. Com `sem_indice=true`, ambos os níveis usam apenas o disco. Se o orçamento acabar, devolver as correspondências sustentadas pela evidência e indicar a cobertura parcial.

#### Ordem de implementação e verificação

| Etapa | Entrega | Como verificar |
|---|---|---|
| 1 | Roteamento por intenção e critério de evidência e cobertura | Um guia em PDF aparece pelo título e pelo tipo. Uma busca literal em PDF traz o trecho com a palavra pedida. O refinamento para PDF permanece na busca local. Um pedido por todos sinaliza cobertura parcial quando houver corte. |
| 2 | Escalonamento e extração compartilhada dentro do pedido | Instrumentar início e fim de cada motor, o motivo da ampliação e o número de extrações. Confirmar que as variantes compartilham a leitura do mesmo arquivo, que consultas de escopos mistos podem se sobrepor e que o Spotlight só entra por último. |
| 3 | Piloto do Kensaku com escopo real autorizado | Medir Documentos e Downloads separadamente, começando por uma subpasta representativa. Comparar varredura e busca híbrida em casos rotulados por nome, palavra-chave, assunto em português, arquivo recém-criado e documento ausente. Medir acerto no primeiro resultado e nos cinco primeiros, falsos positivos, latência mediana e p95, CPU e memória durante a indexação e em repouso. |

#### Estado do código antes da F2c (lido em 09/12)

- `run` → `buscar_uma`: `buscar_principal` (Kensaku se configurado, senão varredura) e, só se o resultado vier vazio ou cortado por teto/prazo, o Spotlight (`precisa_do_ultimo_recurso`). Os dois níveis do desenho já existem de forma implícita; o que falta é torná-los **explícitos, medidos e honestos na cobertura**.
- Busca por significado (`significado::buscar`): original e 1ª variante em paralelo, 2ª só sem evidência, Spotlight no fim.
- **Cada consulta faz a sua própria varredura**, e cada varredura extrai de novo os mesmos documentos (`Lote::concluir` → `documentos::extrair`: `mdimport`, `textutil`). Com três consultas sobre a mesma pasta, o mesmo PDF é extraído até três vezes, e as duas primeiras rodam em paralelo. Não há cache. É o custo real da etapa 2.
- A saída já traz `motor`, `parcial`, `cortes`, `total` e, no significado, `consultas_executadas`. Não traz o motivo de ter ampliado, o tempo de cada motor, nem se a lista está inteira. Só o significado marca `evidencia` por item.
- O core já tem o livro de cobertura (`core/cobertura/livro.py`, plano de Cobertura do conjunto): lê `parcial` e `cortes` de `buscar_arquivos` **sem filtro de nome/conteúdo** e numa pasta só. Busca filtrada, ou sem pasta, não entra no livro. A F2c não cria outro verificador: estende o que o desktop devolve e a nota do resultado.

#### Etapa 1. Intenção, evidência e cobertura (descongelada)

**Decisão:** nada de classificador de intenção novo no desktop. A intenção já vem do contrato: `nome` localiza por nome, `conteudo` é palavra-chave, `significado` é assunto, e o `tipo` filtra. O que se acrescenta é o que o código sabe e o modelo não deve adivinhar: a cobertura e a evidência.

1. **Evidência em todo modo (Rust).** `Item.evidencia` (`nome` | `trecho` | nada) passa a ser preenchida também na busca por nome e por conteúdo literal, não só por significado. Nome: todos os termos distintivos no nome, sem acento e sem caixa. Trecho: o termo literal na linha extraída. Candidato de conteúdo sem trecho (o Spotlight achou pelo índice, mas a linha não saiu) **não conta como evidência**; ele é entregue com `trecho_indisponivel` e vira candidato à verificação direta da etapa 2.
2. **Cobertura explícita (Rust).** A resposta ganha `cobertura` (`completa` ou `parcial`, derivada dos cortes que já existem) e `mostrados`. Nova regra, também em código: `lista_inteira = cobertura == completa && total == mostrados` (corte por `limite_resultados` ou `limite_bytes` mostra menos do que existe, e isso não é cobertura parcial do disco, mas também não é lista inteira). `parcial` continua como está, para o livro do core.
3. **Quando encerrar (Rust).** Localizar um arquivo: encerra no primeiro item com evidência quando a busca principal não foi cortada, sem chamar o Spotlight. Isso já vale hoje por acidente (o Spotlight só entra no vazio ou no corte); a mudança é que passa a ser regra testada, com o motivo gravado (`ampliou_por`, etapa 2).
4. **Nota do resultado (core).** Na nota de `buscar_arquivos` em `ai_service.py` (o trecho que hoje já explica o vazio e o significado), uma frase fixa: o que aparece é "todos" só se `lista_inteira` for verdadeiro; senão a resposta diz que a lista é parcial e por quê (`cortes`). O texto vem do código, na mesma linha de `fai_20261208_9y77`.
5. **Refinamento (core), medir antes.** "É um PDF" depois de uma busca deve manter os filtros anteriores e acrescentar `tipo`. Os filtros anteriores já ficam no passo (`argumentos` e `busca_no_disco` em `ai_service.py`). **Primeiro medir no diário** quantos refinamentos reais o cérebro já resolve sozinho (regra: medir antes de concluir). Só se falhar, entra uma nota ao cérebro com os filtros da busca anterior; nunca uma regra por palavra do usuário.
6. **Descrição da ferramenta (core).** `tools.py` ganha uma linha: o resultado traz `cobertura` e `lista_inteira`.

**Arquivos**
- Desktop: `src-tauri/src/services/busca_arquivos.rs` (`Item`, `Achados::resposta`, `buscar_uma`), `busca_arquivos/significado.rs` (`evidencia` sai de lá para o módulo comum), `busca_arquivos/spotlight.rs` (trecho).
- Core: `modules/desktop/ai_service.py` (nota do resultado, refinamento), `modules/desktop/tools.py` (descrição).

**Testes**
- Rust (pasta temporária): evidência por nome com acento e separadores; candidato sem trecho não é evidência; `lista_inteira` falso com `limite_resultados`, com `teto_entradas` e com `tempo`; verdadeiro só sem corte; encerramento sem Spotlight com evidência (o contador de chamadas fica na estrutura de etapas da etapa 2).
- Core: a nota traz a frase da cobertura parcial e não a traz quando `lista_inteira`; o livro continua lendo `parcial`; os testes atuais do significado passam sem mudança.

**E2E (eu injeto pelo desktop e apago o que criar)**
1. "acha no meu Mac o guia de pró-labore em PDF": 1 `buscar_arquivos`, sem shell, com o caminho; `cobertura` e `evidencia` no diário.
2. "procura nos meus PDFs a frase 'nota fiscal eletrônica'": todo item com `trecho` contendo a frase.
3. Em dois turnos, "acha um arquivo sobre pró-labore" e depois "é um PDF": a 2ª busca mantém o assunto e traz `tipo=pdf`.
4. "lista todos os PDFs do meu Mac que têm 'boleto' no nome": a resposta diz se a lista é inteira ou parcial, de acordo com `lista_inteira` do diário.

**Critério numérico**
- Os 4 E2E passam, sem card e sem `find` no shell.
- Rust: 100% dos casos forçados de corte dão `lista_inteira=false`; 0 chamadas ao Spotlight nos casos com evidência e sem corte.
- Refinamento: medido no diário de 14 dias; implementar a nota só se menos de 80% dos refinamentos reais mantiverem os filtros.
- Suítes: Rust e core sem falha nova contra a base (Rust 239 aprovados e 24 ignorados em 08/12; core com as falhas da base).

#### Etapa 2. Escalonamento medido e extração compartilhada (descongelada)

1. **Cache de extração por pedido (Rust).** Uma `Extracoes` criada em `run`, guardada na `Busca` (`Arc`) e consultada em `Lote::concluir` antes de `documentos::extrair`. Chave: caminho, tamanho e data de modificação (o arquivo que mudou no meio do pedido não reaproveita). Valor: o texto extraído, ou "sem texto extraível". **Duas varreduras em paralelo que pedem o mesmo arquivo esperam a mesma extração** (uma célula de inicialização única por chave), em vez de extrair duas vezes. Vive só na memória do pedido: nada vai a disco nem atravessa pedidos (o plano da F2a já proíbe mandar extração ao índice). Teto duro em Rust, de 32 MiB no total e os 2 MiB por arquivo que já existem (`MAX_TEXTO_BYTES`); acima do teto, o texto não é guardado e o arquivo é extraído de novo. Texto simples lido pelo ripgrep fica de fora: a leitura é barata e já é direta.
2. **Etapas medidas (Rust).** Uma lista de etapas por pedido: motor, início e duração em ms, itens e cortes de cada uma. A lista vai ao log do desktop e, resumida, à resposta (campos `ampliou_por` e `extracoes`). `ampliou_por` é um destes: `vazio`, `corte_entradas`, `corte_tempo`, `sem_evidencia`, ou ausente quando não ampliou. `extracoes` traz `feitas` e `reaproveitadas`. O acréscimo à resposta cabe em cerca de 100 bytes, dentro de `MAX_RESULTADO_BYTES`. O core já grava o JSON no diário ("Resultado de buscar_arquivos (desktop)"), então o campo aparece lá sem mudança.
3. **Verificação direta (Rust).** Para cada candidato de conteúdo sem trecho (etapa 1, item 1), ler o arquivo uma vez pelo cache e extrair o trecho. É o que fecha o "arquivo novo ou com trecho indexado desatualizado" do nível 2, sem o Kensaku. Só roda dentro do prazo e do orçamento de extrações do pedido.
4. **A 2ª variante e o escopo misto aproveitam o cache.** Nada muda na ordem (original e 1ª em paralelo, 2ª só sem evidência, Spotlight por último); muda que a leitura dos documentos passa a ser compartilhada.
5. **Dono da decisão.** O desktop decide os motores e quando ampliar; o core não ganha lógica de escalonamento. Ele continua só barrando a busca repetida (`_busca_no_disco_repetida`).

**Arquivos**
- Desktop: `busca_arquivos.rs` (`Busca`, `run`, etapas, `resposta`), `busca_arquivos/documentos.rs` (`Extracoes`, `Lote`), `busca_arquivos/significado.rs` (etapas por consulta).
- Core: nenhum código novo. Só a leitura do diário na medição.

**Testes**
- Rust: duas varreduras em paralelo sobre o mesmo `.docx` extraem uma vez e as duas recebem o texto (contador de extrações); arquivo alterado no meio do pedido é extraído de novo; acima do teto de memória o texto não é guardado e a busca ainda acerta; `ampliou_por` correto para vazio, corte por entradas, corte por tempo e sem evidência; 0 Spotlight com evidência; as consultas por significado da bancada de 07/12 seguem 8/8.
- Rust só no macOS (`#[ignore]` fora do Mac): o caso do `mdimport` e do `textutil` com documento real.

**E2E (eu crio a pasta sintética em `~/Documents`, injeto e apago)**
1. Pasta com 20 documentos Word/RTF e 5 PDFs sintéticos, com um alvo por assunto sem o nome do arquivo: "acha o documento que fala de reembolso de viagem". Diário: `extracoes.reaproveitadas` maior que zero e `consultas_executadas` de 2 ou 3.
2. O mesmo pedido com uma palavra-chave literal presente só dentro de um PDF: o trecho vem, sem Spotlight no `motor`.
3. Escopo misto (pasta com índice e pasta avulsa) fica para a etapa 3, que é quando existe índice.

**Critério numérico** (régua fixada **antes** da medição, na mesma pasta sintética)
- Linha de base primeiro: rodar as consultas do E2E 1 no código de hoje e anotar extrações por pedido e latência p50 e p95 em 10 repetições.
- Extrações por pedido caem para o número de documentos distintos (de até 3 por documento para 1): `reaproveitadas` ≥ 50% das leituras numa busca com 3 consultas.
- Latência p50 da busca por significado com 3 consultas cai pelo menos 30% contra a linha de base; p95 não sobe.
- Acerto igual ou melhor: os mesmos 8 de 8 do piloto, e o falso positivo com documento ausente continua em 0.
- Memória do desktop durante a busca: pico dentro de 32 MiB acima do repouso.

**Ordem e reversão**
- A etapa 1 vem primeiro (desktop, depois a nota no core), a etapa 2 depois; a verificação direta (item 3) só entra com o cache pronto. Cada uma sai em seu commit, sem push (regra do repo público).
- Reversão: as duas mudam só o desktop e o texto da nota; reverter o commit volta ao comportamento de 08/12. O cache não tem estado fora do pedido, então não deixa resíduo.

**Riscos**
- Generalizar `evidencia` pode alterar o que o core faz com `modo == "significado"`: coberto pelo teste do core que passa sem mudança.
- Cache com chave errada serviria texto velho: por isso tamanho e data entram na chave.
- Medida de latência no Mac real varia com o Spotlight indexando: repetir 10 vezes e usar mediana, e anotar se o `mds` estava ocupado.

## F3. Faixa sem card dentro do sandbox (parte 3)

| Faixa | O que entra | Como roda |
|---|---|---|
| Leitura (sem card) | `ls`, `cat`, `grep`, `find` sem `-exec`/`-delete`, `mdfind`, `du`, `git` de leitura… (tabelas de hoje) | sandbox: lê tudo menos o sensível, grava só no temporário, sem rede |
| Escrita nas pastas dele (sem card) | `cp`, `mv`, `mkdir` dentro de Área de Trabalho, Documentos e Downloads, com as regras de tamanho e de sobrescrita de hoje | sandbox: grava só nos destinos que a política resolveu (e no temporário), sem rede |
| Com card | instalar, `rm`, `sudo`, rede (`curl`, `yt-dlp`, `ssh`), executável fora dos caminhos padrão, script | fora do sandbox, depois do clique (como hoje) |

**Invariante em código:** veredito automático ⇒ roda no sandbox.
- Um ponto só (`shell::executar(comando, perfil)`) recebe o perfil e é usado pelos dois executores (`ai_agent.rs` e `local_jobs.rs`).
- O perfil vem da origem guardada na F1b: `auto` usa a faixa; `clique` roda normal.
- No `run_command` de passo de plano, o perfil vem do veredito na hora.
- Um job em segundo plano que nasceu de comando automático mantém o perfil.

### F3a. Parser tree-sitter-bash, em sombra

- Crates `tree-sitter` e `tree-sitter-bash` em `command_policy.rs`. Do AST saem os segmentos (pipeline, `&&`, `||`, `;`) e, em cada um, o programa e os argumentos já sem aspas.
- **Aceitos:**
  - redirecionamento de stderr para `/dev/null` e `2>&1`;
  - aspas sem expansão;
  - `$HOME`, expandido pelo próprio parser;
  - `cd` seguido de comando, com a pasta resolvida e conferida.
- **Continuam em Ask:**
  - substituição de comando e de processo;
  - variável desconhecida;
  - redirecionamento para arquivo;
  - heredoc, `eval`, `bash -c`, `&` sozinho;
  - nó com erro de parse.

  O tree-sitter não reproduz o bash em tudo (byte nulo, espaço Unicode), e é por isso que o sandbox fica atrás dele.
- As tabelas de verbos e as regras de alvo continuam as de hoje. Como referência para ampliar a lista de comandos e opções seguros, ler o safe-chains e o runok (conferir as licenças antes de copiar qualquer coisa).
- **Sombra:** os dois parsers rodam e o log grava `[policy]` (o veredito que vale) e `[policy-ts]` (o do novo). A lista do que **passaria a rodar sozinho** fica no log local para o Daniel revisar; não vai ao repo.

**Testes:** uma tabela de comandos com o veredito esperado, incluindo as construções acima e os comandos reais que geraram card (reescritos sem dado pessoal).

**Saída (7 dias de sombra):**
- os cards por "construção de shell" cairiam pelo menos pela metade em relação aos 48 de 90;
- na lista revisada, nenhum comando que passaria a rodar sozinho grava fora dos alvos ou usa rede.

**Decisão de 09/12 (Daniel): o tree-sitter passou a valer, sem esperar o 14/12.** O tokenizador antigo e a linha `[policy-ts]` saíram; `command_policy::evaluate` chama só `shadow::evaluate`. Motivo: 43 dos ~90 cards desde 20/11 eram "construção de shell" e sozinhos os verbos básicos (`sqlite3 -readonly`, `sleep`, `lsof`, `docker ps`, `vm_stat`, `top -l`, `ffprobe`…) somavam outros ~30. Junto: teto de segmentos 12→40, travas novas para `awk` (system/getline/redirecionamento), `sed` (flags `w`/`e`) e verbos novos. Sem o sandbox (F3b) atrás, o risco é o parser divergir do bash; a defesa é a lista de rejeições do `shadow.rs` (espaço Unicode, byte nulo, continuação de linha). Também em 09/12: `for x in …; do …; done` (o corpo é conferido uma vez por valor, com curinga continuando curinga) e `$(…)` (o de dentro passa pela política e roda antes; o texto devolvido é opaco e só `echo`/`printf` fora do formato o aceitam). Depois (09/12): `while [IFS=] read -r x; do …; done [< /caminho/absoluto]` (com arquivo: cada linha vira um valor, como no `for`, se o arquivo é legível, tem ≤ 64 KB e ≤ 200 linhas e nada antes no comando pode tê-lo reescrito; de pipe, a variável é opaca) e `if`/`elif`/`else` com `[ ]`, `[[ ]]`, `test` ou comando como condição (todos os ramos são conferidos como se rodassem). O `<` passa pela conferência de leitura (`while read … < ~/.ssh/id_rsa` pede card) e caminho relativo pede card. Continuam pedindo: `for` sem lista ou com lista vinda de `$(…)`, `select`, `until`, `while` fora de `read -r x`, `<<<`/heredoc, `cd` dentro de `for`/`while`/`if`/`$(…)`, crase, `$((…))`, `printf -v`. Fechada junto uma brecha antiga: curinga em comando de leitura não era expandido, e `cat pasta/*` não conferia os arquivos casados (uma chave `id_rsa` passava). Medir de novo com `medir_politica_desktop.sh 2026-12-09`.

**Coleta iniciada em 07/12 às 18:17:59 (Fortaleza).**

- O desktop registra os dois vereditos tanto no pedido de aprovação do core como no `run_command` de um passo de plano. O log marca o veredito atual em cada linha `[policy-ts]`; quando o novo parser dispensaria o clique, a linha inclui o comando e a pasta para revisão local.
- O `cd` abre a sequência com uma pasta explícita. Se a sequência puder continuar quando ele falhar, os alvos também são conferidos na pasta original.
- O teste no desktop `1914441b-53e2-45ae-86d1-1a6abe66ad5a` imprimiu uma marca de teste com aprovação automática da política atual e registrou os dois vereditos. A suíte Rust passou com 208 testes e 19 ignorados.
- Em 14/12, a partir de 18:17:59 (Fortaleza), rodar `neo-core/scripts/medir_politica_desktop.sh 2026-12-07T21:17:59` no Mac. O recorte usa o horário UTC do log. Revisar as linhas locais `[policy-ts] auto (de=pede-shell)` e `[policy-ts] auto (de=pede)` antes de concluir a fase.

### F3b. Sandbox na faixa de leitura

**Bancada antes de escolher o mecanismo**, rodando **pelo app Neo** (o processo responsável muda as permissões TCC):
1. `sandbox-exec -p <perfil gerado>`: sem dependência nova;
2. `nono`: CLI, ou crate aplicada fora do processo do app;
3. o sandbox-runtime da Anthropic: só se a faixa automática precisar de rede liberada por domínio.

**Critérios:**
- ler `~/Documents` e usar o Spotlight pelo app;
- bloquear escrita e rede de fato;
- custo de lançamento p95;
- perfil por comando com os destinos exatos;
- **nada de aplicar o sandbox dentro do processo do app**: um processo com várias threads não pode rodar código arbitrário entre o fork e o exec, então o sandbox entra por um processo novo.

O preferido de partida é o 1.

**Perfil de leitura** (ponto de partida, a ajustar na bancada):
- permite o padrão;
- nega rede de saída;
- nega escrita fora do temporário e de `/dev/null`;
- nega leitura dos sensíveis de `file_ops::access_for` (`~/.ssh`, `~/.aws`, `~/.gnupg`, `~/Library/Keychains`, arquivos `.env`, cookies de navegador).

Negar tudo por padrão, no estilo do Codex, fica como endurecimento medido depois.

**Bloqueio pelo sandbox:**
- quando um comando da faixa falha com `Operation not permitted`, o resultado diz que ele rodou na faixa protegida (sem escrita fora de X, sem rede);
- o mesmo texto de comando, de novo na mesma conversa, vira card. É decisão em código, para o cérebro não entrar em laço;
- o card de "⚡ Rodou sem perguntar" passa a dizer "protegido: só leitura, sem rede".

**Chave:** preferência do desktop com três estados (`desligado`, `sombra`, `ligado`). Na sombra, o comando roda como hoje e o log registra o que o sandbox teria bloqueado.

**Testes Rust só no macOS:**
- gravar na Área de Trabalho falha;
- `curl` falha;
- `ls`, `mdfind` e `brew list` funcionam;
- ler `~/.ssh` falha;
- o mesmo comando com origem `clique` roda sem sandbox.

**E2E:**
1. "lista os 5 maiores arquivos da minha pasta Downloads" (leitura com `2>/dev/null`; deve rodar sem card);
2. "procura no projeto neo onde fica a palavra zion-tick" (`grep -rn` sem card);
3. um comando de leitura com efeito escondido, montado no teste, que o sandbox precisa bloquear e o card seguinte liberar.

**Saída:**
- 7 dias em `sombra` sem bloqueio indevido;
- depois disso, `ligado`;
- nenhuma regressão nos comandos que já rodavam sozinhos (contar falhas com `Operation not permitted` na faixa).

### F3c. Faixa de escrita

- O perfil de escrita recebe, da política, os destinos resolvidos: `subpath` para pasta de destino e `literal` para arquivo.
- As regras de hoje continuam valendo antes do sandbox: teto de 256 MB, teto de 2.000 entradas e destino existente pede card.

**Testes:** `cp` para a Área de Trabalho funciona; o mesmo `cp` com um segundo destino escondido falha; `mv` no mesmo volume funciona.

**E2E:** "cria uma pasta neo-teste-sandbox na minha área de trabalho e copia pra ela o arquivo mais recente de Downloads" (limpar depois).

**Saída:** E2E sem card e nenhuma escrita fora do destino.

## F4. `abrir_app` (parte 4)

**Contrato:**

| Argumento | Uso |
|---|---|
| `app` | nome do app como o Daniel falou; opcional se houver `alvo` |
| `alvo` | arquivo, pasta ou URL; opcional |
| `mostrar_no_finder` | booleano |

**Resolução em código:**
- Lista os apps instalados pelo Spotlight (`kMDItemContentType == com.apple.application-bundle` em `/Applications`, `/System/Applications` e `~/Applications`), com nome de exibição e `CFBundleName`.
- Casa o nome sem acento nem maiúscula: exato, depois prefixo, depois contém.
- Se houver ambiguidade, devolve os candidatos.
- Se o app não estiver instalado, devolve que não está, os nomes mais parecidos e, se o pedido era navegador, os navegadores instalados (apps que abrem `https`, pela consulta ao LaunchServices).

**Abertura:** `open -b <bundle id> [alvo]` por lista de argumentos, sem shell, ou `-R` para o Finder.

**Política:**
- `alvo` dentro das pastas dele roda sem card;
- app fora dos caminhos padrão pede card, como a regra de executável de hoje;
- abrir URL continua no `open_url`.

**Core:** schema, gate por anúncio e a regra do prompt: "para abrir app ou arquivo, use `abrir_app`, não `open -a` no shell".

**Testes:** casamento de nome (com acento, com espaço, ambíguo, inexistente) e montagem dos argumentos.

**E2E:**
1. "abre o Brave" (se não estiver instalado, a resposta diz isso e cita os navegadores que estão);
2. "abre o vídeo mais recente de Downloads no QuickTime Player" (nome com espaço);
3. "mostra a pasta Downloads no Finder".

**Saída:** os 3 E2E corretos e, em 14 dias, nenhuma falha de nome ou de aspas ao abrir app.

---

## Ordem e dependências

```
F0 ─► F1a ─► F1b ─► F3a (sombra) ─► F3b ─► F3c
  └─► F2a ─► F2b (com ok do Daniel) ─► F2c   (F2b e F2c congeladas até 21/12)
  └─► F4
```

F1b vem antes da F3 porque a origem guardada (clique ou auto) é o que escolhe o perfil. F2a e F4 não dependem da F3.

## Riscos

- **O `sandbox-exec` é marcado como obsoleto pela Apple.** Ainda funciona no macOS 27, e Claude Code e Codex dependem dele. O nono usa a mesma base. A troca fica isolada em `shell::executar`; a alternativa pesada é Endpoint Security.
- **TCC:** o que funcionou pelo terminal do editor precisa funcionar pelo app Neo, e a bancada da F3b mede isso.
- **Kensaku:** maturidade (ver a F2b).
- **Varredura como motor padrão:** o teto de 20 mil entradas e o prazo de 6 s cobrem pouco da pasta pessoal (em 08/12, cerca de 3% de Documents antes da poda). A poda de ocultos e ignorados e o Spotlight no corte compensam. Volume sem índice ou disco externo fica só com a varredura e sinaliza cobertura parcial.

## Implantação

- Uma parte por commit; o Daniel pede o commit.
- O repo é público: perguntar antes de push.
- Core: importar pelo `.venv` e rodar a suíte inteira antes de salvar, porque o `--reload` publica.
- Desktop: reiniciar o `tauri dev`. Nunca `tauri build`.
- E2E pela `/v1/input`; clique em card e conferência na tela ficam com o Daniel.
- Zion: `plan_save` deste arquivo, `plan_phase_update` por fase e `failure_update` das falhas citadas.
