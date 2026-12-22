# Arquivos do pedido e liberações no desktop

Plano de 06/12/2026, reescrito na ordem da [revisão](arquivos-do-pedido-e-liberacoes-revisao.md) com as decisões D1–D3 do Daniel. Substitui a proposta anterior do mesmo nome.

Dois problemas independentes, implantados separadamente: **entrega de arquivo** (F1) e **liberação** (F2). Cada fase tem arquivos, testes e critério de saída.

## Decisões

| | Decisão |
|---|---|
| D1 | Corrigir primeiro a causa no código, com **sha256** como identidade do conteúdo. O registro persistente novo só entra se a medição depois da F1 pedir. |
| D2 | O card de liberação **pode furar** silêncio, janela e ausência, por uma classe de notificação própria (não `awaits_owner`). |
| D3 | O código decide parar. Depois, **uma última rodada do modelo sem ferramentas** escreve a resposta; o texto fixo do código fica só como reserva. |

## Diagnóstico (resumo)

Sessão `6d398b86-5f26-475c-90f0-f4c2de909e4f`, interação 2: o pedido era salvar um único anexo de e-mail na Área de Trabalho. A primeira gravação voltou `saved`. A interação seguiu: 20 buscas de e-mail, 4 extrações do mesmo anexo, 8 pedidos de gravação (2 `saved`, 6 `conflict`) e, no fim, a resposta mandou o usuário baixar à mão um arquivo já salvo.

Mecanismo, conferido no código e no diário:

- Em `modules/desktop/ai_service.py::_confirm_file_delivery`, os ramos `saved` e `conflict` chamam `_reenter_cognitive` sem acrescentar o resultado a `pend.steps`. São as duas únicas retomadas sem `steps=`. Efeitos: a seção "O que você JÁ FEZ neste turno" não existe nessa interação; `_actuation_counts` não conta a gravação, então o teto `_MAX_WRITE_ACTUATIONS = 8` nunca age; a lista "Já entregues neste turno" fica vazia.
- A nota `ENTREGUE AGORA` empurra para continuar ("entregue o PRÓXIMO agora").
- **Causa empilhada (F0):** na rota `cx/` do 9router só a primeira mensagem de sistema chegava ao modelo; o bloco "JÁ LEU", o file_link e a nota `ENTREGUE AGORA` não eram vistos, e o modelo buscava de novo. O conserto (`6cb5379`) entrou em produção depois da sessão. Com ele e sem o passo no histórico, o modelo regrava com `overwrite=true`; com o passo no histórico, conclui (A/B em [medição](arquivos-do-pedido-e-liberacoes-medicao.md)).
- O registro de vínculos (file_link) **já** guarda `delivered` com caminho, `file_id` e sha256 e vai em toda retomada. Não é preciso registro novo para isto.
- As gravações seguintes usaram `file_id`s novos (cada um de nova extração, `cp` no sandbox e `file_save`) com os mesmos bytes do anexo. O catálogo deduplica o blob por sha256, mas cria uma linha por ingestão, então o código via "versões" que eram cópias idênticas.
- O `conflict` do desktop (`commands/mod.rs::save_generated_file_to_path`) devolve só nome, tamanho e datas. Não há como dizer "idêntico".

Liberações, mesma sessão (tabela `release_request`): 4 pedidos `pks:cpf` em 2 min 08 s, cada um com destino e finalidade redigidos de outro jeito pelo modelo. `ReleaseService._find_pendente_igual` compara texto exato e nunca casou. Os 4 cards saíram "entregue a 1 aparelho": o portão de atenção não reteve nenhum. Três expiraram; o quarto foi aprovado 4 s depois de criado. O turno não parou no primeiro pedido. O payload do card não leva `session_id`, então `delivery._awaited` nunca reconhece a conversa.

Registros: `fai_20261206_gqpc` (laço do anexo), `fai_20261206_yzjh` (deduplicação das liberações). A exposição de CPF em comandos e no diário tem ocorrência própria (`fai_20261206_24sq`) e fica fora deste plano.

## F0. Medição ✅ (06/12)

Feita: ver [medição](arquivos-do-pedido-e-liberacoes-medicao.md). Resumo do que foi pedido, mantido como registro.

- Linha de base da interação 2, só com ids e contagens, sem conteúdo: buscas, extrações, gravações, rodadas depois da primeira entrega, `file_id`s distintos com o mesmo sha, cards de liberação por pedido e como cada um foi entregue.
- A/B reenviando o request da rodada 9 (procedimento de reenvio do request do log, chave de PROD): (a) como está; (b) com o passo da gravação incluído em `steps`. Separa o efeito do histórico do efeito das guardas da F1.
- Conferir `release_request` aprovado que ficou `aprovada` e não `usada` ("turno disparado") e relacionar com `fai_20261206_24sq`.
- Critério de saída: números da linha de base e resultado do A/B anotados em `neo-core/docs/arquivos-do-pedido-e-liberacoes-medicao.md`.

## F1. Causa da entrega (D1 + D3)

Sinalizador `[arquivos_pedido]` no `neo.toml`, cada peça com chave própria para voltar atrás sem levar as outras.

0. ✅ (06/12, sem commit) **Regressão do gateway.** Teste que garante que mensagens de sistema do meio do turno chegam ao modelo na rota `cx/` (`_um_so_sistema`); sem isso o E2E desta fase não vale.
1. ✅ (06/12, em prod, sem commit; chave `[cerebro].passos_da_entrega`) **Histórico (peça de maior efeito comprovado na F0: 6 de 6 concluem contra 6 de 6 regravando).** `saved`, `conflict` e `identical` entram em `pend.steps` (com `tool`, `path`, `file_id`, `sha256`, `ok`). Corrige o contador de escritas e a lista "Já entregues".
2. ✅ (06/12, em prod, sem commit; chave `[cerebro].guarda_por_sha`) **Guarda por sha antes de despachar.** Se este **turno** já gravou o mesmo conteúdo (mesmo `file_id` ou mesmo sha256 do catálogo) no mesmo caminho do aparelho, o core não despacha `save_generated_file`; registra o passo como `identical` (`nao_despachado`) e devolve ao modelo o fato. Decisão de desenho: vale só dentro do turno (`pend.steps`), não pelo file_link, porque uma entrega antiga pode ter sido apagada fora do Neo e "salva de novo" é ordem nova. O `identical` vindo do desktop (item 3) cobre o caso entre turnos.
3. ✅ (06/12, sem commit; Rust + core, `cargo test` 5 ok, sem E2E) **Desktop confere o conteúdo.** O core manda sha256 e tamanho esperados (do catálogo) no despacho. O desktop compara o tamanho; se bater, calcula o sha256 do arquivo existente. Igual → `{"status":"identical"}`, sem sobrescrever. Diferente → `conflict` como hoje, agora com o sha256 do existente. O `saved` passa a devolver o sha256 dos bytes gravados (o core já lê `payload.get("sha256")`). Só build de dev do Rust, nunca `tauri build`.
4. ✅ (06/12, em prod, sem commit; chave `[cerebro].file_save_reaproveita_igual`) **Identidade no `file_save`.** Um `file_save` com bytes idênticos a um arquivo do catálogo nesta conversa devolve o id existente (ou liga por `versao_de`), em vez de criar outra "versão atual". Implementado em `FileStore.find_equivalente` (mesmo dono, conversa, nome e sha256; a linha mais antiga) e `FilesExecutor._arquivo_ja_no_catalogo`: a linha nova é descartada, o anexo `temp` reaproveitado vira `perm` e o resultado traz `reaproveitado: true`. Conferido por SELECT nas linhas da sessão 6d398b86: as seis linhas do mesmo PDF casariam com a mais antiga (o anexo do e-mail).
5. ✅ (06/12, em prod, sem commit; chaves `[cerebro].rodadas_sem_entrega_nova` e `atuacao_max_*`) **Freio depois da entrega.** Depois de `saved` ou `identical`, o turno só continua enquanto aparecer entrega nova e distinta (sha ainda não entregue naquele destino). Passadas `rodadas_sem_entrega_nova` rodadas sem isso, o código encerra. Os tetos de escrita e leitura hoje no código (`_MAX_WRITE_ACTUATIONS`, `_MAX_READ_ACTUATIONS`, `_MAX_ACTUATION_DEPTH`) passam para o `neo.toml`. Implementado em `_tentativas_sem_entrega_nova`: a conta só zera com `saved` de conteúdo ainda não visto, então "põe os 6 PDFs" não é freado. Por ora o encerramento é o texto fixo do código; a última rodada (item 6) o substitui.
6. ✅ (06/12, em prod, sem commit; chaves `[cerebro].ultima_rodada_*`) **Última rodada sem ferramentas.** Só o freio a chama (nenhum outro fluxo gasta chamada extra); uma chamada curta pelo slot `cognitive`, com só os recibos, e o código valida a saída (cita o arquivo entregue, não nega a entrega, não manda baixar à mão). Ao encerrar pelo freio, uma chamada do modelo escreve a resposta:
   - sem o array `tools` (não usar `tool_choice=none`: o OpenRouter já o ignorou);
   - entrada: fatos do file_link (o que foi entregue, onde, o que falhou);
   - só afirma o que tem recibo `saved`/`identical`; nunca manda baixar à mão um arquivo já entregue;
   - se falhar, vier vazia (`sem_conteudo`) ou contradisser o recibo, sai o texto fixo do código.
7. ✅ (06/12) **Texto da ferramenta.** A descrição e o resultado de `email_anexo` indicam `save_generated_file` com o próprio `file_id` para salvar o anexo intacto.
8. ✅ (06/12) **Ruído do bloco file_link.** O bloco indica a origem de e-mail, inclusive nos vínculos antigos cujo catálogo conserva a origem. A adoção reutiliza o `doc_key` que o registro já conhece. Referências órfãs são descartadas antes do limite da consulta e a renderização exige um identificador válido para mostrar uma versão do catálogo. Diagnóstico e verificação na [medição](arquivos-do-pedido-e-liberacoes-medicao.md#6-ajustes-finais-da-f1-e-limpeza).

Arquivos: `modules/desktop/ai_service.py`, `core/files/` (identidade do `file_save`), `core/mailbox/tools.py`, `config/neo.toml`, `shared/ajustes.py`, `neo-desktop-tauri/src-tauri/src/commands/mod.rs`.

Testes:
- um arquivo: 1 gravação e fim;
- seis arquivos de sha distintos: 6 gravações (caso da sessão 8c449cb8);
- mesmo sha já entregue no mesmo caminho: nenhum despacho;
- conflito com conteúdo diferente: `conflict` mantido, sem sobrescrita;
- `identical` conta como entrega;
- freio dispara com N rodadas sem entrega nova;
- última rodada sem `tools`; falha, vazia e contradição caem no texto fixo;
- `file_save` com bytes idênticos reaproveita a identidade.

Critério de saída: pelo desktop, com dados fictícios e prompt injetado por mim, um anexo intacto dá 1 extração, 1 gravação, nenhuma busca nova e resposta com o caminho; dois arquivos entregam ambos uma vez; revisão de mesmo nome entrega a versão pedida; conflito real não sobrescreve.

## F2. Liberações (D2)

Sinalizador próprio, independente da F1.

1. **`session_id` no payload** do card (`core/release/notify.py`), para o `delivery._awaited` reconhecer a conversa.
2. **Classe própria `liberacao`** no portão (`core/attention/gate.py`), tratada como `realtime`: passa por janela, `stealth` e `away`/`busy`. As demais classes (`awaits_owner` de jobs e WhatsApp) ficam como estão. `notify.py` passa a usá-la.
3. **Chave de deduplicação gerada pelo código:** campo + sessão/pedido + alvo técnico (`file_id`/sha do arquivo ou o domínio). O texto do modelo fica só para exibição. Ajusta `_find_pendente_igual`.
4. **Reenviar o card** quando já existe pedido igual pendente (hoje devolve o mesmo e não notifica de novo).
5. **Parar a execução até a decisão** no primeiro pedido por dado pessoal; reapresentar o mesmo pedido só quando campo, finalidade, destino e operação coincidirem. O card diz qual dado e para quê, sem o valor.
6. **Cliente do `GET /release/minhas`** no desktop: card em "Pendências" na lateral, vinculado à conversa, com aprovar/recusar, recarregado ao abrir e ao reconectar. Fechar o aviso flutuante não decide o pedido. A posição exata no Sidecar fica para revisão de interface.

Arquivos: `core/release/notify.py`, `core/release/service.py`, `core/attention/gate.py`, `core/notifications/delivery.py`, `api/routes/release.py`, `neo-desktop-tauri/src` (lateral e `NotificationWindow.tsx`).

Testes:
- dois pedidos com redação diferente e mesmo alvo viram um só, com o card reenviado;
- `liberacao` sai com janela, `stealth` e `away` ativos; `awaits_owner` continua retido;
- payload com `session_id`;
- decisão duplicada e fora de ordem preserva o estado confirmado;
- pedido expirado não retoma.

Critério de saída: E2E com silêncio e janela ativos, app fechado e reaberto, aparelho offline e reconexão, recusa, expiração e decisão em outro aparelho. Todo pedido válido visível e acionável, sem duplicata nem retomada após expiração; nenhum valor sensível na seção, nas métricas ou nos logs de teste.

## F3. Registro persistente por pedido (condicional)

Só se, depois da F1, a medição mostrar perda do progresso por **reinício do core** (o estado da retomada vive em RAM) ou **entre aparelhos**. Nesse caso, uma relação pequena item solicitado → origem → versão no catálogo → entrega, reaproveitando o file_link e o catálogo, sem corpo de e-mail, conteúdo de arquivo, CPF, senha nem comandos. Escopo e desenho serão escritos então, com a evidência.

Fora do plano até uma medição pedir: reconciliação por identificador de operação (API nova no Rust), os quatro estados de entrega do aviso (inclui "exibido pela interface") e seção nova no Sidecar.

## Implantação

1. F0 → F1 → F2, cada fase em conta de teste antes de ligar para todos.
2. F1 e F2 são liberadas de forma independente. Se houver regressão, desativar a chave da peça afetada preservando recibos e pendências para reconciliação.
3. F3 só abre com evidência da F0/F1.
