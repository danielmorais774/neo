# Oficina · Etapa de planejamento · P1 · Estado e aprovação

15/12/2026. Plano Zion `pln_20261216_wqba` (P1). Em produção, sem commit.

## O que entrou

- **Tabelas** (migration `st1a2b3c4d5e`, aplicada em produção em 15/12):
  - `crew_stage`: status, revisão atual e hash, hash da carta aprovada, pareceres obrigatórios e `version`;
  - `crew_stage_revision`: imutável, com a carta e a proposta de cada revisão;
  - `crew_stage_write`: uma linha por escrita de passo, com chave e hash do conteúdo;
  - `crew_stage_item`: proposta, réplica, achado, resposta e conferência, com estado, motivo fechado de recusa, prova e `version`;
  - `crew_stage_approval`: aprovação da carta e aprovação final, pelo hash.
- **Regras** ([stage.py](../core/crew/stage.py)):
  - toda transição trava a etapa (`FOR UPDATE`) e roda numa transação só;
  - a mesma chave de escrita com o mesmo conteúdo devolve o resultado anterior, e com outro conteúdo devolve `409`;
  - fechar um item exige o `version` esperado;
  - a aprovação confere o hash atual na mesma transação;
  - os bloqueios são decididos em código: carta sem critérios, critério sem verificação, carta da revisão sem aprovação, etapa bloqueada, parecer obrigatório ausente e achado bloqueante aberto;
  - carta mudada volta ao status `carta` e pede nova aprovação;
  - sem carta aprovada, nenhum passo grava itens;
  - recusa exige motivo (`falso_positivo`, `risco_aceito`, `duplicata`, `fora_do_escopo`). Risco aceito e falso positivo entram nas decisões da aprovação;
  - a prova só vai para achado aceito e pode chegar depois da aprovação.
- **Rotas** ([crew_stage.py](../api/routes/crew_stage.py)), sob `/api/v1/crew`:
  - `GET` e `POST` em `/rooms/{sala}/stages`;
  - `GET /stages/{id}` e `GET /stages/{id}/diff?from=&to=`;
  - `POST` em `/stages/{id}/revisions`, `/carta/approve`, `/items`, `/approve` e `/cancel`;
  - `PATCH /stages/{id}/items/{item}`.
- **Constantes:** `[crew_stage]` no `neo.toml`.
- **Desktop:**
  - botão **Etapas** no cabeçalho da sala, ao lado do Zion ([CrewStageDrawer.tsx](../../neo-desktop-tauri/src/components/CrewStageDrawer.tsx)), com a lista, a criação com a carta, a aprovação da carta, a proposta como nova revisão, a diferença entre revisões, os itens com aceitar e recusar com motivo, os bloqueios e o botão de aprovar;
  - as operações `stage*` no `crew_request` ([crew.rs](../../neo-desktop-tauri/src-tauri/src/commands/crew.rs)).

## Verificação

[tests/crew/test_stage.py](../tests/crew/test_stage.py) roda num Postgres 16 descartável (`CREW_STAGE_TEST_DSN`). Resultado: 5 testes passam.

| Aceite da P1 | Teste |
|---|---|
| Aprovar a revisão anterior falha | `test_aprovacao_atrasada_falha_e_bloqueante_impede`: depois da revisão 2, o hash da revisão 1 recebe `409` ("a revisão mudou") |
| Fechar um item com `version` errado dá conflito | mesmo teste: `409` com `version + 1`; recusar sem motivo dá `422` |
| Um reinício no meio de uma transição não perde nem duplica nada | `test_reinicio_no_meio_da_transicao_nao_perde_nem_duplica`: uma queda (`CancelledError`) antes do commit da escrita e da aprovação não deixa nada; o reenvio grava uma vez, e o terceiro envio devolve `200` com os mesmos itens |

Também cobertos:
- duas escritas simultâneas com a mesma chave (`201` e `200`, um item só);
- achado sem alvo recusado (`422`);
- parecer obrigatório ausente;
- carta sem verificação;
- carta mudada pedindo nova aprovação;
- diferença entre revisões;
- prova só em achado aceito, depois da aprovação.

**Produção:**
- a migration foi aplicada, e era a única pendente;
- a rota responde `403` sem dono, e uma rota inexistente dá `404`;
- `StageStore.stages()` leu uma sala real no Postgres 15 e voltou vazio;
- a suíte inteira tem 6 falhas: 2 eram minhas e foram corrigidas (parâmetro sem tipo em `IS NULL` e a seção no `neo.toml`), e as outras 4 já existiam, em `auth/test_route_coverage`, no juiz do navegador, no juiz de canais e no `cognitive_fim_das_rodadas`.

## Falta

- **E2E da tela no Desktop**, roteiro abaixo.
- **Commit** (o repositório é público, e o push está suspenso).

### Roteiro de E2E

1. Abra uma sala da Oficina e clique em **Etapas** e depois em **Nova etapa**. Use o título "Teste da etapa", qualquer objetivo, e nos critérios escreva duas linhas: `Nada entra depois do cancelamento | teste que grava depois do cancel` e `Recibo parcial não conta`, sem verificação.
2. Abra a etapa. Ela deve mostrar o bloqueio "O critério C2 não diz como será verificado", e **Aprovar a carta** deve falhar com esse motivo.
3. A etapa nova não tem como editar a carta pela tela. Crie outra com as duas linhas verificadas e aprove a carta: o status vai para "Em curso".
4. Escreva uma proposta e salve: a revisão sobe para 2. **Comparar** r1 → r2 mostra as linhas novas em verde.
5. **Aprovar a revisão 2**: o status vai para "Aprovada", e a proposta fica travada.
6. Limpeza: cancele ou deixe as duas etapas, que ficam só nas tabelas `crew_stage*`.
