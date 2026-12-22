# Oficina · Etapa de planejamento · P2 · Carta, propostas, réplica e auditoria

15/12/2026. Plano Zion `pln_20261216_wqba` (P2). Em produção, sem commit.

## O que entrou

- **Receita `planejamento`** ([planning.py](../core/crew/planning.py)):
  - cada passo despachado (E0 a E3) é uma raiz `planejamento` no TaskGraph, validada por `validate_graph`, com um filho `panel_answer` por papel. O teto de 8 vale por passo;
  - os filhos vão ao Mac pelo caminho dos pareceres de leitura, com `answer_max_chars` por passo e `zion_read` desligado. Só os papéis de `papeis_com_zion` (o Arqueólogo) leem o Zion do domínio da sala;
  - o laço `crew-planning` lê o resultado de cada papel, valida em código e grava na etapa. A escrita é idempotente pela chave `r{revisão}:{passo}:{papel}`.
- **Papéis:**
  - a etapa nasce com `papeis` (papel → bot da sala), e os pareceres obrigatórios saem deles. Os passos têm o nome `E1:proponente_a`, `E3:concorrencia` e assim por diante;
  - o código recusa papel obrigatório faltando (`[crew_stage] papeis_obrigatorios`), bot fora da sala e proponentes iguais;
  - os papéis de E0 a E3 precisam ser Claude ou Codex. O bot com cérebro Neo entra só como Relator, até a F1 do `pln_20261215_23ws`;
  - E4 (Relator) e E5 (Guardião) já contam como pareceres obrigatórios. Uma etapa com receita só aprova depois da P3.
- **Validadores** (no molde de `recipes.verdict`: JSON estrito, chave repetida recusada, conjunto exato de campos):
  - **carta (E0):** schema da `Carta`, com critérios numerados e verificação em todos eles;
  - **proposta (E1):** desenho, janela de corrida, custo, modo de falha e reversão, mais `criterios_atendidos` dizendo uma vez, para cada critério da carta, se atende ou não;
  - **réplica (E2):** objeções com alvo e "o que mudou na minha proposta". O item aponta (`responde_a`) para a proposta do outro proponente;
  - **auditoria (E3):** o escopo vira um item `parecer`, para a auditoria sem achado também contar. Os achados vão com `padrao`, `alvo`, `gravidade`, `evidencia` e `criterio`. Achado sem alvo ou sem evidência faz a resposta inteira ser recusada;
  - resposta fora do formato fica como `recusado`, com o motivo, e o papel volta a ficar pendente para rodar de novo.
- **Contexto de cada bot**, montado das tabelas da etapa:
  - a carta vai inteira, junto com o material do passo: em E2 as duas propostas inteiras, em E3 as propostas e as réplicas;
  - os achados abertos vão inteiros, nunca resumidos;
  - as instruções da sala e as do bot são material opcional. Se não couberem, saem da conta e ficam registradas em `omitido` na raiz.
- **Tetos (P8):**
  - carta e achados acima de `prompt_reserva_obrigatoria_bytes`, ou material obrigatório acima de `prompt_max_bytes`: o despacho para e a etapa fica `bloqueada` com o motivo;
  - resposta acima do teto do passo: o `verify_answer` recusa sem cortar (`teto`), e a etapa fica bloqueada;
  - papel rodando além de `prazo_passo_min`, contado do início do papel: o papel é parado e a etapa fica bloqueada. Papel esperando a vez na fila (`max_running_per_account = 1`) não perde o prazo;
  - **Desbloquear** volta a etapa para `em_curso`, ou para `carta` se a carta atual não foi aprovada.
- **Parecer sobre carta anterior não conta:** `blockers` só aceita itens nascidos na revisão da última aprovação da carta ou depois dela. O teste da P1 que dava a conferência da r1 como válida na r2 mudou junto.
- **Mac** ([crew-host panel.rs](../../neo-desktop-tauri/src-tauri/crates/crew-host/src/panel.rs)):
  - com `answer_max_chars`, o preâmbulo pede "no formato pedido abaixo, em até N caracteres", em vez de "até 1.500";
  - a resposta deixa de ser cortada em 4.000 caracteres;
  - acima de 64.000 bytes, o ponto em que o `collect_answer` para de juntar pedaços, a resposta é recusada.
- **Rotas** ([crew_stage.py](../api/routes/crew_stage.py)):
  - `POST /stages/{id}/steps`, com `step`, `submission_id`, `repo` e `papeis`;
  - `POST /stages/{id}/unblock`;
  - `papeis` em `POST /rooms/{sala}/stages`;
  - todo detalhe de etapa traz `steps` (se o passo pode rodar, por que não e o estado de cada papel), decidido em código.
- **Migration `st2b3c4d5e6f`**, aplicada em produção em 15/12: coluna `crew_stage.papeis` e o tipo de item `parecer`.
- **Constantes novas em `[crew_stage]`:** `prompt_max_bytes`, `resposta_folga_chars` e `papeis_com_zion`.
- **Desktop** ([CrewStageDrawer.tsx](../../neo-desktop-tauri/src/components/CrewStageDrawer.tsx)):
  - papéis na criação, com padrão por cérebro;
  - a seção **Passos**, com Rodar e Rodar de novo e o estado de cada papel. A tela relê a etapa a cada 4 s enquanto há papel na fila;
  - **Editar a carta**, para conceitos, regras, exclusões, critérios e dúvidas;
  - **Desbloquear**;
  - item de carta anterior aparece esmaecido.
- A raiz `planejamento` não aparece na lista de tarefas da sala (`store.tasks`).

## Por que não reaproveitar o painel como estava

A resposta de um bot passava por três cortes: o Mac pedia "até 1.500 caracteres", o Mac cortava em 4.000 e o core cortava em 2.000 (`event_text_max_chars`). Uma proposta de até 12.000 caracteres seria cortada sem aviso. O passo da etapa agora leva o próprio teto, e acima dele a resposta é recusada.

## Verificação

[tests/crew/test_planning.py](../tests/crew/test_planning.py), com 13 testes. Seis são de validadores, sem banco. Sete passam pelas rotas reais, pelo despacho real (`execution.cycle`), pela verificação real (`verify_answer`) e pelo avanço real (`planning.advance`), num Postgres 16 descartável. Só o Mac e o Zion são falsos.

| Aceite da P2 | Teste |
|---|---|
| Uma proposta sem os campos é recusada | `test_receita_e0_a_e3_pelas_rotas`: B sem `reversao` fica `recusado` com o motivo, A grava, e E2 fica bloqueado até B rodar de novo. Também `test_proposta_sem_campo_e_recusada_e_criterios_sao_conferidos` (critério faltando, texto antes do JSON, chave repetida) |
| A réplica recebe a proposta inteira do outro | mesmo teste: as propostas têm marcas depois do caractere 1.300 (`FIM-A`, `FIM-B`). O pedido de A traz a marca de B depois de "Proposta do outro proponente", e vice-versa. A réplica aponta a proposta do outro |
| Os achados chegam estruturados, e um achado sem alvo é recusado | mesmo teste: o achado da Concorrência é gravado com alvo, gravidade, critério e passo. A Idempotência, com achado sem alvo, fica `recusado`. O Desempenho, sem achados, conta pelo `parecer` |

Também cobertos:
- resposta acima do teto: recusada sem cortar, etapa bloqueada, Desbloquear;
- material que não cabe: 409 no despacho, etapa bloqueada e nada vai ao Mac;
- despacho duplo: o mesmo `submission_id` dá 201 e depois 200, e outro id para o mesmo papel dá 409;
- cancelar a etapa descarta o passo em curso e para as atribuições;
- reaplicar o resultado de E0 e de E1 não duplica revisão nem item;
- prazo contado do início do papel;
- parecer sobre carta anterior não conta.

**Suíte:**
- `tests/crew` com banco: 43 passam. As 6 falhas de `test_bot_access` e `test_bot_routines` com `CREW_F2_TEST_DSN` são de tabelas que faltam no banco descartável (`agent_job`, File Store, Agenda). As mesmas 6 falham na base;
- suíte inteira na cópia: as falhas são idênticas às da base (6 falhas e 10 erros que já existiam), e nenhuma é nova;
- crew-host: 3 testes passam, 1 deles novo (`stage_step_carries_its_answer_ceiling_and_old_steps_still_parse`);
- `cargo check` do app e `tsc` passam.

**Produção:**
- `alembic current` em `st2b3c4d5e6f`;
- o reload do core saiu limpo, com o laço `crew-planning` no ar e health 200;
- as duas etapas da P1 leram pelo código novo e mostram "criada sem papéis";
- o Desktop reiniciou com o binário novo (inode do processo conferido).

## Falta

- **E2E com bots reais no Desktop**, roteiro abaixo. Esse teste mede o que a bancada não mede: se Claude e Codex respeitam o formato, quanto tempo cada passo leva e o custo.
- **Commit** (o repositório é público, e o push está suspenso).

### Roteiro de E2E

Use uma sala com Git e pelo menos um bot Claude, um Codex e um Neo. Escolha o repositório de leitura no chat da sala antes de abrir as Etapas.

1. Clique em **Etapas** e depois em **Nova etapa**. Preencha o título "Piloto P2" e o objetivo "Cancelar a tarefa no navegador do servidor para de verdade (fai_20261211_tucp)". Deixe os critérios vazios. Confira os papéis sugeridos (A e B em bots diferentes) e crie a etapa.
2. Em **Passos**, clique em **E0 · Rodar**. O Guardião passa por "na fila" e "rodando" e termina em "gravado", e a carta ganha critérios com verificação (revisão 2). Se ficar "recusado", o motivo diz o que faltou; clique em **Rodar de novo**.
3. Confira a carta, edite se quiser e aprove a carta.
4. **E1 · Rodar**: as duas propostas devem chegar com as seções Desenho, Janela de corrida, Custo, Modo de falha, Reversão e Critérios atendidos.
5. **E2 · Rodar**: cada réplica aparece como item, apontando a proposta do outro.
6. **E3 · Rodar**: os achados chegam com alvo, gravidade e evidência, e cada auditor deixa um parecer. Em "O que impede a aprovação" ficam o E4 do Relator e o E5 do Guardião (chegam na P3), além dos achados bloqueantes abertos.
7. Diga quanto tempo cada passo levou e quantos papéis foram recusados por formato. Isso vai para a P5.
