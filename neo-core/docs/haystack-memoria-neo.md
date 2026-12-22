# Haystack na memória de conversas do Neo

**Proposta de integração · 2 de dezembro de 2026**

O primeiro piloto deve usar o **reranker do Haystack** para reordenar trechos de conversas antigas entre a busca híbrida e o seletor do prompt. A busca continua trazendo os candidatos do usuário, e o Neo continua decidindo quando a memória ajuda a responder. A primeira comparação roda em replay sobre os mesmos candidatos.

![Dois fluxos e dois gráficos. Hoje, o pedido passa pela busca híbrida, pelo seletor e chega ao prompt. A proposta insere o reranker do Haystack entre a busca e o seletor. Na medição histórica, 338 de 703 turnos receberam contexto antigo. Na amostra manual, um de 25 trouxe contexto útil.](assets/haystack-memoria-neo.svg)

Os gráficos mostram **duas bases distintas**. Nos 14 dias da régua do Neo, 338 de 703 turnos receberam trechos de outras conversas (48,1%). Na amostra manual de 25 turnos, um trouxe informação útil (4%). A amostra manual sinaliza o problema que o piloto precisa investigar. [Medição de memória antiga](contexto-antigo-plan.md#2-o-que-está-errado-medido-em-0212-diários-de-14-dias)

## Fluxo atual

1. **Pedido.** Quando o classificador marca `needs_memory`, o Neo usa o texto original do usuário, restringe a busca ao dono da conversa e exclui a sessão atual. [Entrada do chat](../modules/desktop/ai_service.py#L7692)
2. **Busca híbrida.** O Neo reúne mensagens por texto e por vetor, além de resumos de sessões. Combina as listas por posição, aplica recência e diversifica os resultados. [Recuperação](../core/session/session_manager.py#L891) · [Busca híbrida](../core/memory/hybrid_search.py#L69)
3. **Seletor.** A camada de conversas antigas examina os cinco primeiros candidatos e aplica um limiar de relevância e um orçamento de tokens. O filtro de contexto antigo está configurado em sombra e registra o que excluiria, como ecos, avisos e trechos para pedidos sem referência ao passado. Os trechos aceitos pelo fluxo atual entram no prompt da resposta. [Seletor](../core/agent/context_selector.py#L375) · [Configuração](../config/neo.toml#L1399)

## Integração proposta

O `SentenceTransformersSimilarityRanker` do Haystack pode rodar como componente independente dentro do processo Python. Ele recebe o pedido e os textos candidatos com seus IDs. Um modelo multilíngue, como `BAAI/bge-reranker-v2-m3`, pontua cada par de pedido e trecho. A ordem resultante volta ao Neo, que usa os IDs para recuperar os objetos originais com sua origem, papel e nota de recuperação. [Componente Haystack](https://docs.haystack.deepset.ai/docs/sentencetransformerssimilarityranker) · [Modelo BGE](https://huggingface.co/BAAI/bge-reranker-v2-m3)

**A posição do reranker precisa chegar ao seletor.** Hoje o seletor usa a nota original para ordenar a camada e aplicar o limiar. No piloto, manter a posição nova em um campo separado permite medir se ela melhora a escolha dos cinco candidatos. Numa futura ativação, a camada de memória deve usar essa ordem explicitamente e conservar o limiar sobre a nota original até que a régua indique se ele precisa de calibração. Se o componente falhar, o Neo segue com a ordem atual. [Recorte dos cinco candidatos](../core/agent/context_selector.py#L375) · [Ordenação e limiar](../core/agent/context_selector.py#L687)

## Como decidir se vale ativar

| O que medir em replay | O que o resultado indica |
| --- | --- |
| Presença da evidência certa no conjunto inicial | Se o trecho útil estiver fora do conjunto, investigar a busca que traz os candidatos. |
| Presença e posição do trecho útil entre os cinco primeiros | Se a evidência subir com frequência, o reranker melhora a ordenação. |
| Turnos com contexto inútil e casos úteis que seriam descartados | Avalia o filtro de admissão em separado, com e sem a ordem nova. |
| Latência p95 e falhas ou estouros de prazo do ranker | Mostra o custo que a etapa acrescentaria ao turno. |

Anotar exemplos em português com referência explícita ao passado, pedidos sem referência e candidatos que repetem o pedido. Comparar a ordem atual e a proposta sobre o mesmo conjunto em cada turno. Se a evidência já faltar entre os cinco recuperados por padrão, medir um conjunto inicial maior como variante explícita do experimento. [Régua existente](../scripts/regua_contexto_antigo.py) · [Comparativo com LlamaIndex e Vane](neo-llamaindex-haystack-vane-2026-12-02.md)
