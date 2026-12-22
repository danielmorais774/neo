# Multimodelo: mesma pergunta para N modelos, um principal junta

> Status (21/11/2026): **SÓ PLANO.** Nada implementado. Objetivo deste documento:
> saber o impacto e o custo antes de escrever código.
> Protótipo da tela (aprovado em 19/11):
> https://claude.ai/artifact/Gh1HYEzmxSBhnK84gUDKXH (seção "Modelos" na coluna
> esquerda, abas Unificada / por modelo, botão "Usar só esta resposta").
> Vem do §8 de `desktop-chat-tres-colunas-plan.md`, que deixou o multimodelo fora.

## 1. O que o protótipo promete

- A seção "Modelos" tem um interruptor geral ("cada mensagem vai para N modelos").
- Um modelo é o **principal** (hoje `minimax-m3.1-flash`). Ele sempre responde e
  é quem **junta** as respostas dos outros.
- Cada resposta mostra o tempo (38 s, 52 s, 1 min 04 s) e o modelo.
- No balão: aba **Unificada** (o texto do principal) e uma aba por modelo.
- "Usar só esta resposta" fixa a resposta de um modelo como a da conversa.

## 2. O que existe hoje no core (verificado no código)

| Fato | Onde | Consequência |
|---|---|---|
| O turno tem UM caminho de texto puro: `provider.stream_complete(...)` sem tools | `modules/desktop/ai_service.py` ~6903 (ramo `else` do cognitivo) | É o único lugar onde disparar N modelos é seguro e simples. |
| Turno com tools passa por `_run_cognitive_tool_loop` / `_drive_cognitive_loop` | `ai_service.py` 8323, 8562 | Fan-out aqui repetiria efeito colateral (e-mail, `run_command`, jobs). **Fora.** |
| `AgentResponse` tem UMA `message` (e `segments`) | `proto/neo_desktop.proto` 144 | Precisa de um campo novo `repeated ModelVariant`. |
| Provedor e modelo do cérebro são um slot só (`cognitive`), resolvido uma vez por turno | `AgentExecutor._resolve_brain` | N modelos pede N slots (lista) além do principal. |
| **Não há failover entre provedores** | [[neo-llm-slots-and-wallets]] | Um modelo caído NÃO pode derrubar o turno: o fan-out precisa tolerar falha por conta própria. |
| `DeepSeek` devolve `content` vazio em ~1 de 4 chamadas | [[deepseek-empty-response-reasoning]] | Variante vazia = "sem resposta", nunca erro do turno. |
| **Nenhum token nem custo é registrado** (`grep` de `usage`/`prompt_tokens` no core: zero) | `core/llm/*` | Hoje o custo por turno é desconhecido. Sem isso o plano não fecha a conta. É a F0. |
| 97% do tempo do turno é chamada de LLM | [[neo-cognitive-turn-latency]] | Fan-out mexe exatamente no que domina. |

## 3. Desenho

```
mensagem ─► roteador ─► (turno com tools?) ──sim──► fluxo de hoje, SÓ o principal
                  │
                  └─ não (texto puro) ─► fanout.habilitado? ─não─► fluxo de hoje
                                              │ sim
                      ┌───────────────────────┼───────────────────────┐
                      ▼                       ▼                       ▼
                 variante A              variante B              variante C
                 (principal)             (Grok)                  (DeepSeek)
                      └──────── prazo (neo.toml) ────────┘
                                      ▼
                       principal junta: recebe o contexto + as N rascunhos
                                      ▼
                  resposta unificada ─► desktop (aba Unificada + abas por modelo)
```

Decisões (todas em código, não no LLM — regra [[feedback-decisao-em-codigo-nao-no-llm]]):

1. **Quando dispara:** só turno de texto puro, por código (destino do roteador +
   ausência de tools). Nunca no modo Live (latência), nunca em turno de job,
   plano, navegador ou skill com tool.
2. **Variantes não usam tools.** Respondem do mesmo contexto que o principal
   recebeu. Se o assunto pedia tool, o roteador já mandou para o outro trilho.
3. **Prazo por variante** (`[multimodelo] prazo_variante_s`). Quem não terminou
   até o prazo é cortado e aparece "não respondeu a tempo". O principal junta
   o que chegou. Com 1 rascunho só, devolve o dele sem chamada de junção.
4. **A junção é uma chamada a mais** do principal: contexto + N rascunhos, com a
   persona do Neo. Ela escreve a resposta final, não faz votação.
5. **O que entra no histórico da conversa:** só a resposta unificada (ou a que o
   Daniel fixou em "Usar só esta resposta"). As variantes ficam em metadado da
   mensagem, fora do contexto dos turnos seguintes. **Why:** senão o contexto
   cresce N+1 vezes por turno e a janela estoura (ver
   [[neo-context-window-silent-truncation]]).
6. **Afeto e PKS** só leem a resposta unificada. As variantes não alimentam o
   límbico nem a memória.
7. **Constantes no `config/neo.toml`** (regra [[feedback-constantes-no-neo-toml]]):
   `habilitado`, `max_modelos`, `prazo_variante_s`, `teto_diario_usd`,
   `modelos = [...]`, `principal`.

## 4. Impacto

**Latência.** As variantes rodam em paralelo; o turno espera a mais lenta (ou o
prazo) e depois paga a junção. Com os tempos do protótipo (38 s, 52 s, 64 s) e uma
junção de uns 20 s, a resposta unificada sai em torno de **~85 s** contra **38 s**
de hoje, ou seja, **2 a 2,5 vezes mais devagar**. O primeiro token da resposta
unificada só aparece depois da última variante. Mitigações possíveis (a decidir):
mostrar a resposta do principal ao vivo na aba dele enquanto os outros terminam, e
a unificada chega depois.

**Qualidade.** Não é garantida. Junção de rascunhos pode tirar o erro de um modelo,
mas também pode diluir a resposta certa do principal. Só dá para afirmar com
medição (§6, F1).

**Privacidade.** A mensagem **e o contexto recuperado (PKS, histórico, memória)**
passam a ir para N provedores em vez de 1. É uma exposição maior do conteúdo das
conversas dele. Pede decisão explícita: lista de provedores permitidos no
`neo.toml`, e o interruptor desligado por padrão.

**Robustez.** N provedores = N chaves, N carteiras, N limites de taxa. Sem
failover, cada falha precisa virar "variante ausente" sem derrubar o turno. Provedor
com saldo zerado (caso da DeepSeek) vira ruído constante se não for filtrado.

**Mudanças no código** (estimativa de tamanho, sem tocar o trilho de tools):

| Peça | Arquivo | Tamanho |
|---|---|---|
| medição de tokens e custo por chamada | `core/llm/*`, nova tabela `llm_call` | média |
| `FanoutRunner` (N tasks, prazo, tolerância a falha) | `core/llm/fanout.py` novo | média |
| passo de junção | `core/llm/fanout.py` | pequena |
| ramo do texto puro chama o runner | `ai_service.py` ~6903 | pequena |
| `ModelVariant` no proto + regenerar (gotcha mem_20261120_2cbu: o Rust inclui `grpc_gen/neo_desktop.rs` versionado) | `.proto`, `src-tauri/` | média |
| variantes no histórico (`/desktop/session/{id}/history`) | `session_manager.py` | pequena |
| seção "Modelos" e abas no balão | `neo-desktop-tauri` | média |
| interruptor e lista de modelos (hoje a UI só tem o slot `cognitive`) | painel Settings › Modelos | pequena |

## 5. Custo

**Fórmula por turno de texto puro com N modelos** (principal incluso):

```
tokens de entrada  ≈ N × C  +  (C + (N) × R)      C = contexto do turno, R = tamanho de um rascunho
tokens de saída    ≈ N × R  +  F                   F = resposta final da junção
```

Ou seja, o turno passa a consumir cerca de **N + 1 vezes o contexto** na entrada e
**N + 1 respostas** na saída. Com N = 3, **~4× os tokens de um turno de texto puro
de hoje**. O preço real depende de quais modelos entram: o gasto não é só o
multiplicador, é a soma de cada modelo ao seu preço.

**O que NÃO multiplica:** turnos com tools (o trilho de hoje, onde está a maior parte
do gasto: 6 a 16 chamadas por turno, jobs com 50). O fan-out só vale para o ramo de
texto puro, então o custo total sobe proporcionalmente à fatia dos turnos que
são texto puro. **Essa fatia eu ainda não medi** (é a primeira coisa da F0).

**Números reais:** não dá para dar hoje, e não vou chutar preço por modelo. O
OpenRouter devolve `usage` (com custo) em cada resposta e dá `/generation?id=` por
chamada ([[glm-5-3-flash-reasoning-mandatory-browser-cut]]); a F0 grava isso e a
conta passa a sair do banco, não de estimativa.

**Teto de gasto** (código, não LLM): `teto_diario_usd` no `neo.toml`. Passou do teto,
o fan-out se desliga sozinho e o turno cai no principal, com um aviso na seção
"Modelos". Folga das chaves de PROD é pequena ([[reference-ab-reenviando-request-do-log]]),
então o teto vem antes do primeiro uso real.

## 6. Fases

- **F0 — Medir (sem mudar comportamento).** Gravar `usage` e custo por chamada de
  LLM (tabela `llm_call`: turno, papel, modelo, tokens, custo, ms). Rodar uns dias.
  Saída: custo médio por turno, e **qual fatia dos turnos é texto puro**.
  Isto sozinho já responde "quanto custa hoje".
- **F1 — Valer a pena? (sem tela).** Reenviar uns 30 pedidos reais de texto puro,
  tirados do log, para os N modelos + junção (A/B com o request do log). Comparar
  principal sozinho × unificada × melhor variante, com custo e tempo ao lado.
  **Se a unificada não ganhar, o plano para aqui.** Roteiro e juiz a definir com
  ele antes (quem julga? ele em cego, ou um modelo?).
- **F2 — Núcleo atrás de flag.** `FanoutRunner`, prazo, teto de gasto, junção, tudo
  no `neo.toml`, desligado. Só testes e replay.
- **F3 — Proto e histórico.** `ModelVariant`, persistir as variantes na mensagem,
  endpoint de histórico devolvendo.
- **F4 — Tela.** Seção "Modelos", abas no balão, "Usar só esta resposta" (que grava
  a escolha e troca o que vai para o contexto).
- **F5 — Liga com teto.** Primeiro na sessão dele, com N = 2, olhando o painel de
  custo da F0 por uns dias.

## 7. Perguntas abertas (para ele decidir)

1. **Quais modelos** entram além do principal? O protótipo mostra Grok 4.5,
   DeepSeek V4 e GLM-5.3 (todos via OpenRouter). Um deles (DeepSeek direto) tem
   carteira própria e já esteve zerada.
2. **Privacidade:** ok mandar contexto e memória para N provedores, ou o fan-out
   deve receber um contexto reduzido (só a conversa, sem PKS)?
3. **Latência:** aceita ~2× mais lento no texto puro, ou o fan-out só liga por
   pedido ("pergunta para os vários")?
4. **Junção:** o principal reescreve (padrão do protótipo) ou só escolhe a melhor
   variante e a cita? Reescrever gasta mais e pode piorar.
5. **Teto diário** inicial em dólar.

## 8. Fora deste plano

- Fan-out em turno com tools, jobs, navegador e Live.
- Votação, ranking automático ou "modelo juiz" em produção.
- Trocar o principal por turno (decisão em código; o principal é do `neo.toml`).
