# Registro do turno anterior: o que o turno fez, inclusive no Mac

Falha: `fai_20261210_q4kn` (origem: `fai_20261210_az97`, diário 299bb824). Em produção desde 10/12/2026.

## O defeito

O turno seguinte só sabe o que as tools fizeram pelo `tool_trace` salvo com a resposta
(`conversation_message.msg_metadata`). `session_manager._render_tool_trace_note` transforma
esse registro numa mensagem `system` logo depois da resposta (`tool_note.expand_tool_notes`).

Três lugares gravavam a resposta sem o turno inteiro:

| Onde | O que se perdia |
|---|---|
| `_handle_direct_response`, resposta final na retomada | A retomada começa com `tool_trace = []`. Os passos do Mac (`_actuation_steps`) e as tools do servidor de antes da pausa nunca entravam |
| `_handle_direct_response`, pergunta de esclarecimento | Gravada sem metadata nenhuma |
| `_emit_client_actuation`, `_answer_from_steps`, `_resume_after_user_file`, `_confirm_file_delivery` | Paradas no meio da ida ao Mac: orçamento esgotado, guarda de repetição, caminho de sandbox, upload cancelado |

Medido em 10/12: nenhuma entrada de `tool_trace` no banco tinha tool do Mac
(`buscar_arquivos`, `run_command`, `read_user_file`…). Isso apesar de 175 diários com ida ao Mac.

No diário 299bb824, a busca no Mac achou 1 PDF numa varredura parcial. No turno seguinte o
cérebro só tinha a prosa da resposta: chamou `conversation_recall` três vezes e encerrou sem resolver.

## A correção

- **Tool do servidor:** o resumo de `_summarize_tool_call` vai junto do passo da retomada
  (`passo["registro"]`), sem o `note_detail`. Assim ele sobrevive à ida ao Mac.
- **Passo do Mac:** `_registro_dos_passos` converte cada passo em entrada do trace, com
  `no_mac: true`, `chamada`, `argumentos`, `saida` e `error`. A saída passa por
  `_compactar_saida`. Num JSON, ela põe primeiro os campos simples (`status`, `total`,
  `parcial`, `cortes`) e depois cada lista com a contagem e os campos de cada item. Texto vai como veio.
- **Gravação:** `_metadata_do_registro(steps, tool_trace)` junta o turno inteiro, na ordem.
  Toda resposta que encerra turno com passos usa esse helper. O `_final_text_reply` exige
  `steps=` (keyword obrigatório): quem não tem passo passa `None`.
- **Nota:** `_render_tool_trace_note` mostra os passos **mais recentes** que cabem no teto. Os
  anteriores viram a linha `(+N passo(s) antes destes…)`, com espaço reservado no orçamento.
  O ramo `no_mac` escreve `- <tool> no Mac: `<chamada>` <argumentos> → <saída>`.

## Ajustes (`[cerebro]` no neo.toml)

| Chave | Padrão | O que faz |
|---|---|---|
| `nota_turno_passos` | 8 | Quantos passos, os mais recentes |
| `nota_turno_chars` | 1600 | Teto da nota inteira (antes, 800 fixos no código) |
| `nota_passo_mac_chars` | 500 | Quanto da saída de cada passo do Mac |

## Testes

`tests/test_registro_do_turno_com_mac.py` (10 testes):
- compactação da saída real da busca;
- a nota com os passos recentes e o teto;
- o ciclo inteiro com o `_handle_direct_response` de verdade: tool do servidor, ida ao Mac,
  retomada, resposta salva e a nota no `_render_history` do turno seguinte;
- a pergunta de esclarecimento e o `_answer_from_steps`.

Os testes do ciclo e do esclarecimento falham no código anterior (`KeyError: 'registro'` e `'metadata'`).

## E2E (10/12, injetado pela entrada externa do desktop)

- **be1681be:** o caso do diário 299bb824. No turno 2 ("qual a diferença entre esses dois
  arquivos?"), a nota estava no prompt. O cérebro buscou `ExibirDAS` por nome em
  `~/Downloads`, puxou o DAS de 08/2026 e o de 09/2026 e comparou. Os valores conferem com os
  PDFs. Antes: 3 `conversation_recall` e "não consigo identificar".
  As cópias que o teste levou para a VPS foram apagadas: sandbox, blobs, trechos do índice,
  `file_link` e `stored_file` marcado `deleted`.
- **f960b3a4:** revelou o `_answer_from_steps` gravando sem registro. Corrigido em seguida.
- **b4b71ada:** `run_command` com `find` e depois "me passa o comando exato que rodou". O
  registro foi salvo, a nota estava no prompt, o turno 2 respondeu o comando exato e nenhuma tool rodou.

## Fora daqui (achado no E2E)

A contagem de PDFs veio errada nas duas execuções (92 e 99; o real é 94). O modelo contou as
linhas da saída por conta própria. Na f960b3a4, a guarda de comando quase repetido barrou o
`find … | awk 'END {print NR}'`, que contaria certo. Defeitos à parte, registrados no Zion.
