# Contexto de conversas antigas: só o que serve, quando serve

> **Estado (02/12/2026):** plano aprovado pelo Daniel. **F1 (sombra) em produção**: o v2
> é calculado em todo turno e escrito no diário, e o prompt continua o de antes.
> `[contexto_antigo] modo = "sombra"` no `neo.toml`.
>
> **Origem:** E2E da letra de música (sessões `9dbdc459`, `61fe8479` e `4538c761`). Numa
> conversa nova, a recusa de ontem voltou ao prompt como "contexto de conversas
> anteriores relevantes". Medido o bloco inteiro, a recusa era o caso raro. O comum é
> lixo: o próprio pedido de volta, aviso do Neo e frase parecida sem informação.
> Zion: `mem_20261202_j2pw` (medição), `fai_20261202_mqx6` (preferências cortadas).

> **04/12:** as fases F2 a F4 passam para `indice-de-contexto-plan.md`. A sombra mostrou que ligar o
> v2 como está não resolve: em 2 dos 3 turnos em que ele deixaria entrar trecho, o assunto estava na
> conversa atual.

## §1. Como funciona hoje

Em todo turno em que o classificador marca `needs_memory=true` (metade dos turnos), o
`ai_service` chama `recover_context` (`core/memory/hybrid_search.py`). É uma busca
híbrida (vetor + FTS + tempo) nas mensagens de **todas as outras conversas** do usuário. O
`ContextSelector` (`core/agent/context_selector.py`, camada `RETRIEVED`) pega as 5 primeiras.
Corta cada uma em 300 caracteres e põe no prompt as que passam de
`context_relevance_threshold = 0,25`, até `context_budget_retrieved = 1200` tokens, sob o
título "--- Contexto de conversas anteriores relevantes ---".

Quem consome a camada: **só o prompt do cérebro** (`ContextSelector._render` e o
`_build_legacy_prompt`). Ficam fora dela, e não mudam neste plano:

- o histórico da conversa atual;
- a tool `conversation_recall`, com que o cérebro busca conversas antigas quando
  precisa;
- o PKS, o caderno (`wm_*`) e a memória das tarefas agendadas.

## §2. O que está errado (medido em 02/12, diários de 14 dias)

| Medida | Valor |
|---|---|
| Turnos lidos | 703 |
| Turnos com trechos de outras conversas no prompt | 338 (48%) |
| Trechos injetados | 1.655, todos de outras conversas |
| Nota dos trechos | p10 0,52 · p50 0,66 · p90 0,98 |
| **Eco do próprio pedido** (mesma frase mandada antes, em outra conversa) | 251 (15%) |
| Repetido no mesmo turno | 60 (4%) |
| Retorno automático de tarefa (`[Continuação automática…`) | 57 (3%) |
| Aviso ou promessa do Neo ("Estou gerando…", "Vou pesquisar a fundo…") | 53 (3%) |
| Recusa do Neo | 1 |
| Restante | 1.233 (75%) |

Uma amostra de 25 turnos foi lida à mão. **Só 1 trouxe algo útil**: em "toca o meu mix 2
que pedi para lembrar", veio a resposta antiga "o último que você me passou foi o Mix do
YouTube 2". O restante é frase parecida sem informação. Exemplos: "vamos focar em IA"
trouxe "como vai?" e "vamos abrir a correção"; "e pra uma fila de e-mail de um sistema
pequeno, qual você usaria?" trouxe os e-mails dele.

Três defeitos explicam isso:

- **D1. O piso não filtra.** Texto sem relação já tira entre 0,50 e 0,55 (a nota tem
  componente de tempo e de FTS). O piso de 0,25 deixa tudo passar.
- **D2. Parecido não é útil.** A busca acha mensagens que se parecem com a FRASE do
  pedido, e o que mais se parece com um pedido é outro pedido igual ou o aviso que o Neo
  deu da outra vez. Informação que serve de uma conversa para outra é rara, e o caminho
  dela é o PKS.
- **D3. Entra como precedente.** O trecho antigo vai ao prompt sem dizer que é só
  referência. O modelo trata a resposta antiga como posição já tomada, e é assim que a
  recusa se auto-alimenta (o canal 2 de `neo-affect-posture-vs-obedience`, aberto desde
  19/10).

E o inverso, que é do mesmo seletor:

- **D4. As preferências salvas não entram** (`fai_20261202_mqx6`). Saíram com
  "← budget" em **663 de 680 turnos**. O bloco é um candidato só, com teto de 500
  tokens, e `user_preference` tem cerca de 150 linhas (~15 mil caracteres), inclusive
  categorias que não são preferência de conversa (`oauth`, `model_config`). O que devia
  entrar fica de fora, e o lixo entra.

## §3. Desenho

Três camadas, todas decididas em código, sem LLM (`core/agent/contexto_antigo.py`, puro):

1. **Lixo certo nunca entra.** Sai o trecho que é:
   - o eco do próprio pedido (semelhança ≥ `eco_semelhanca` com a mensagem atual);
   - repetido de outro trecho do mesmo turno;
   - retorno automático de tarefa;
   - aviso, promessa ou recusa do Neo (padrões no `neo.toml`, só sobre fala do Neo
     quando o papel é conhecido).

2. **Só entra quando a mensagem aponta para o passado.** Por exemplo: "lembra", "aquele",
   "o último que te passei", "ontem", "da outra vez", "que pedi para lembrar", "já
   falamos". Os padrões ficam em `referencia_ao_passado` no `neo.toml`. Sem esse sinal, a
   conversa nova começa limpa, e o `conversation_recall` continua na mesa para o cérebro
   buscar quando precisar.

3. **Quando entra, entra rotulado e curto.** No máximo `max_trechos` (3), sob o título
   "Trechos de conversas antigas (referência: use só se servir a este pedido; não é
   regra nem decisão)".

Por que não "deixar o modelo decidir o que é relevante": cada trecho no prompt já é uma
decisão tomada pelo código, e o modelo não sabe que foi um chute da busca. Com o default
limpo, o cérebro decide pela tool, vendo o que busca.

## §4. Fases

| Fase | O quê | Critério de saída |
|---|---|---|
| F0 | Medição e régua: `scripts/regua_contexto_antigo.py` reaplica as regras do v2 aos diários | Números do §2 reproduzidos pelo script |
| **F1** | **Sombra**: v2 calculado em todo turno, seção "Contexto antigo: v2 (sombra)" no diário; prompt inalterado | Rodando em prod; testes |
| F2 | Leitura da sombra com o Daniel: ≥ 150 turnos com recuperação. Para cada trecho que o v2 tira e que o antigo pôs, a resposta usou? | Nenhuma perda que o `conversation_recall` não cubra |
| F3 | Ligar: `modo = "ligado"`. Só o que o v2 deixa entra, rotulado. Medir se o `conversation_recall` passa a ser chamado nos turnos que apontam para o passado | E2E: pedido com e sem referência ao passado |
| F4 | Preferências por item (D4): uma linha por preferência, ranqueada e cortada por item; categorias de sistema fora do bloco | Preferência relevante ao pedido no prompt em ≥ 90% dos turnos de teste |
| F5 | Fechar o canal 2 da recusa que se auto-alimenta. O canal 3 (`neo-world-state` guardando recusa) é outra frente | E2E: pedido recusado ontem, conversa nova, nenhum trecho da recusa no prompt |

## §5. Riscos e volta atrás

- **Perder o caso raro útil** em que o trecho ajudava sem o pedido apontar para o
  passado. É o que a F2 mede antes de ligar. Na amostra, o único útil apontava ("que pedi
  para lembrar").
- **Padrão de referência frouxo ou apertado demais.** Fica no `neo.toml` e é medido na
  régua contra os diários.
- **Volta atrás:** `modo = "sombra"` (o de antes, com diário) ou `"desligado"` (o de antes,
  sem o cálculo). Nada é apagado do banco: só muda o que vai ao prompt.

## §6. Registro

- **02/12:** plano escrito; F0 e F1 implementadas. A `MemorySearchResult` ganhou `role`
  (opcional), para distinguir fala do Neo de fala do usuário nos avisos e nas recusas.
- **02/12, régua sobre 14 dias:** dos 338 turnos com trechos, **8 apontam para o
  passado**, e só neles algum trecho entraria (24 de 1.655). Saem: sem referência 72%, eco
  15%, repetido 4%, retorno de tarefa 3%, aviso 3%, teto 1%. O único caso útil da amostra
  lida entra ("toca o meu mix 2 que pedi para lembrar" → "o último foi o Mix do YouTube
  2"). "Me lembra de comprar pão" é lembrete, e o padrão o exclui.
- **A nota da busca não separa útil de lixo.** "Como vo ce esta hoje" tira 0,53, e "é o seu
  primo" (Lorenzo, útil) tira 0,48. Por isso não há piso de nota no v2, só a referência e
  o teto.
- **Dentro dos 8, ainda entra lixo** quando o assunto citado está na conversa ATUAL ("o que
  te falei antes" trouxe "faz um conclusao para mim"). É o que a F2 precisa olhar.
- **02/12, E2E da sombra (`e9bf5cd3`):** a seção saiu nos dois turnos, com o papel de cada
  trecho.
  - "Você lembra qual foi o último mix que eu te passei?": aponta ('lembra'), e o v2 poria 3
    de 5, entre eles "O último… foi o Mix do YouTube 2".
  - "Vamos focar em IA hoje": não aponta, e o v2 poria 0 de 5 (eco e cumprimentos).
  - Para a F2: dos 3 que ficam no 1º turno, 2 são pedidos antigos do Daniel e não trazem
    fato. A informação estava na resposta do Neo e também no PKS (o v2 do ranking do PKS já
    monta "Mix do YouTube 2").
