# Bateria de sombra F8c pelo desktop

A bateria envia cinco pedidos identificados como teste pelo desktop para a conta aberta. O servidor, o índice, o diário e as configurações são os reais: gera custo dos turnos e pode gerar chamadas pagas das funções normais do Neo. Não altera a configuração da compactação. As sessões de teste podem entrar na recuperação de sessões posteriores; portanto, os casos não são independentes nem representam a incidência natural. O script registra os IDs em um manifesto novo e não apaga as conversas.

Com o desktop aberto e pareado, e sem turno do usuário em andamento:

```sh
python3 neo-core/scripts/bateria_sombra_desktop.py --manifesto /private/tmp/f8c-bateria-nova.jsonl
```

O script cria uma sessão por caso e espera quando o desktop retorna 409, por até 240 segundos. O recebimento 202 não é a resposta final; confira o diário e a conclusão da última sessão antes de limpar. Uma interrupção deixa no manifesto as sessões já aceitas. Use outro nome de manifesto a cada execução. Remova as conversas sintéticas pela API do desktop quando autorizado; o diário deve permanecer para medição. Exclua os IDs dos relatórios de tráfego natural e também da medição CP1b da F3b.

## Execução de 06/12/2026

Seis sessões de teste iniciadas às 15h08–15h10 UTC: uma sonda ampla seguida dos cinco casos da bateria. Todas ficaram em sombra.

| Sessão | Cenário | Tokens antigos | Resultado |
|---|---|---:|---|
| 9e7054c6-863a-4ef6-9408-aa35702cb666 | sonda ampla de contexto | 11810 | fallback_teto_entrada, sem chamada |
| 04bf4525-e64c-4435-95fc-a9a50e9f9931 | controle aritmético | 0 | sem chamada |
| a8ee4ac3-94e2-458c-9bd0-388e33b1856a | índice de contexto | 11155 | fallback_teto_entrada, sem chamada |
| 62de8bcb-39fe-4c55-94dd-986c86e8a145 | consolidador e compactação | 11383 | fallback_teto_entrada, sem chamada |
| 83dd2891-741e-4f4e-bff1-340239f27b1c | quatro assuntos | 8481 | fallback_teto_entrada, sem chamada |
| 2c591884-6148-4b4c-a023-190da6f990de | contexto, preferências e fontes | 5968 | fallback_teto_entrada, sem chamada |

Os diários mostram que sessões sintéticas anteriores apareceram na recuperação do último caso. Nenhum caso chamou o modelo; a cobertura de itens retornou listas vazias, portanto não se pode concluir sobre relevância ou perda. O tempo dos fallbacks é do processamento local, não latência do modelo. A régua anterior `scripts/calibrar_compactacao.py` tem oito exemplos fictícios com gabarito e usa chamadas pagas; sua execução nesta sessão foi bloqueada pela revisão automática por falta de autorização específica de provedor, modelo e limite de gasto.

Para a medição natural iniciada em 2026-12-06T14:27:17+00:00, acrescente às exclusões anteriores (`f76a0b45`, `fc86c8ee`) os seis prefixos acima: `9e7054c6`, `04bf4525`, `a8ee4ac3`, `62de8bcb`, `83dd2891`, `2c591884`. As seis conversas foram removidas pela API após autorização; o histórico retornou zero mensagens em todas, e os seis diários continuam presentes. O relatório `medir_compactacao.py` inclui o tempo de fallback sem chamada no p50/p95 de compactação: para latência do provedor, filtre explicitamente `provedor_chamado=true`.


## Régua autorizada

Após autorização para até oito chamadas e US$ 0,05, foi executada a régua em produção. Foram oito tentativas, todas `fallback_falha`; não houve resposta nem custo reportado. A execução usou por erro o identificador `openrouter/google/gemini-3.1-flash-lite`, enquanto o modelo configurado é `google/gemini-3.1-flash-lite` e o provedor é informado separadamente como `openrouter`. O erro foi absorvido pelo fallback, portanto não há mensagem que comprove a causa exata. O 0/8 e o p95 da rodada não medem a qualidade nem a latência do modelo. São necessárias novas chamadas autorizadas para refazer com o identificador correto.

## Correção de 06/12 e próxima rodada

Por eliminação, a causa provável do 0/8 da régua é o prefixo no ID. A mesma configuração com o ID correto chamou o modelo em produção às 14:27 UTC (`f76a0b45`, `extraida`, 928 ms). A chave do roteador avulso era a do servidor, e a chave tinha saldo. A bateria tinha outro defeito: o teto de entrada mandava ao fallback, sem chamar o modelo, quase todo turno acima do disparo.

O que mudou está no plano (`docs/indice-de-contexto-plan.md`, F8c, "Teto de entrada, diagnóstico do fallback e régua"). A régua agora barra o ID com prefixo antes de chamar e, sem argumentos, usa o par do `neo.toml`. Para refazer com o teto autorizado:

```sh
docker exec -w /app neo-core python scripts/calibrar_compactacao.py --teto-usd 0.05
```

Pré-checagem conferida no container, sem chamada paga: pior caso de US$ 0,0309 com `--tamanho acima` (padrão) e US$ 0,0260 com `--tamanho janela`. Cada tamanho é uma rodada de 8 chamadas.

## Régua paga de 06/12 (tamanho acima, par do neo.toml, teto US$ 0,05)

8 casos de ~10,8 mil tokens, pré-cortados a ~5,9 mil antes da chamada. Catálogo do banco, endpoints elegíveis: 4.

- **Acertos 7/8.** Os 7 que responderam acertaram, mantendo só a(s) frase(s) esperada(s) (23 a 45 tokens) e descartando o distrator. O caso 1 caiu em `fallback_prazo` (2.817 ms no total), sem resposta: é falha de prazo, não de seleção.
- **Latência.** Total por caso de 1.378 a 2.044 ms, p95 2.044 ms. O total inclui o processamento local, que ocorre fora do prazo de 2 s. A chamada leva cerca de 1,2 a 1,8 s com 5,3 mil tokens de prompt, perto do limite. O caso 1 foi a primeira chamada do processo e pode incluir conexão a frio. A amostra não separa isso.
- **Custo.** US$ 0,009281 reportado em 7 respostas: ~5,25 mil tokens de entrada cada, a US$ 0,25/M, ou seja, faixa padrão e não "flex", cerca de US$ 0,0013 por chamada. O caso do prazo não reportou uso.
- **Endpoint.** "Google" nas 7 respostas.
- **Limite da régua.** Ruído repetitivo e gabarito bem distinto do ruído: mede o prazo e a seleção fácil, não relevância em conversa real.
