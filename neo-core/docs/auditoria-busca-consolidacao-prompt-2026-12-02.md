# Auditoria da busca e da montagem de contexto do Neo

**02/12/2026 · checkout `playlist-ext`**

O primeiro piloto deve corrigir a recuperação textual, carregar o trecho exato que deu match e refazer a seleção por item. O Haystack entra em seguida, para medir e melhorar a ordem das evidências. A montagem do prompt precisa receber evidência verificável e ter orçamento para o contexto final que de fato vai ao modelo.

## Evidência perdida antes de chegar ao modelo

| Etapa | Comportamento encontrado | Efeito |
| --- | --- | --- |
| Busca textual de conversas | `DISTINCT ON (id)` com `ORDER BY id, rank DESC` e `LIMIT`. A melhor nota desempata dentro de cada ID. O limite global corta em ordem de ID, e o RRF usa essa ordem como se fosse relevância. | Um resultado textual forte pode ficar fora. Mesmo quando entra, sua posição na fusão pode estar errada. [SQL](../db/async_client.py#L720) · [PostgreSQL](https://www.postgresql.org/docs/current/sql-select.html) |
| Exclusão da sessão atual | A busca híbrida exclui a sessão após receber listas já limitadas no banco. O caminho FTS também limita antes da exclusão. | A sessão atual pode ocupar vagas de recuperação. Mover o filtro para o SQL preserva as vagas para conversas anteriores. [Busca híbrida](../core/memory/hybrid_search.py#L115) · [Fallback](../core/memory/hybrid_search.py#L316) |
| Busca vetorial por chunk | A consulta reduz os acertos a ID e maior similaridade por mensagem. O seletor recebe a mensagem e envia os primeiros 300 caracteres. | Se o acerto estiver depois do início, o vetor encontra a evidência e o prompt recebe outro trecho. [Busca vetorial](../db/async_client.py#L624) · [Recorte do seletor](../core/agent/context_selector.py#L375) |
| Seleção e preferências | O seletor usa um bloco único de preferências e aplica o orçamento por camada. Na memória antiga, limita a lista antes do filtro. Em modo ligado, o v2 exclui depois de gastar o orçamento, sem repor automaticamente a vaga. | Uma preferência útil pode cair junto com o bloco. A memória pode descartar um item depois de ocupar uma vaga ou consumir orçamento, mesmo com outro candidato disponível. [Preferências](../core/agent/context_selector.py#L330) · [Seleção e orçamento](../core/agent/context_selector.py#L375) |
| Montagem do prompt | `build_prompt` devolve o texto de sistema e a trilha de seleção. A rota acrescenta também instruções de turno em outras mensagens. | A régua deve observar o pacote real de mensagens que chega ao modelo, incluindo instruções, histórico e resultados de ferramentas quando houver. A nota do seletor explica apenas uma parte desse pacote. [Renderização](../core/agent/context_selector.py#L729) · [Mensagens da rota](../modules/desktop/ai_service.py#L7984) |
| Pesquisa web | No caso de uma página acima do limite, `trecho_relevante` prioriza o primeiro bloco. Se ele exceder o limite, devolve só o prefixo dele. O GPT Researcher ainda usa `CONTEXT_FILTER=keyword` e recebe o texto preparado pelo Neo. | O redator pode receber introduções com a resposta em outra seção. A checagem atual valida URLs e presença textual de números, mas um número na fonte pode pertencer a outro período ou indicador. [Recorte](../core/pesquisa/leitura.py#L69) · [Filtro do serviço](../../docker/neo-research/servico/app.py#L102) · [Conferência](../core/pesquisa/conferencia.py#L223) |

O teste sintético da ordem SQL mostrou que o limite pelo ID escolhe o item de menor nota. Um teste executado na função de recorte web mostrou que um parágrafo inicial grande pode excluir a seção que contém a resposta. Na medição histórica de 14 dias, 338 de 703 turnos receberam memória antiga. Na amostra manual, só 1 de 25 turnos trouxe informação útil. As preferências foram cortadas por orçamento em 663 de 680 turnos com a medição registrada. A régua local executada nesta revisão encontrou zero turnos elegíveis para replay, então a prevalência atual dos defeitos e os ganhos propostos seguem por medir. [Régua de contexto antigo](contexto-antigo-plan.md) · [Régua de busca web](analise-busca-neo-2026-12-02.md)

## Fluxo proposto para busca, consolidação e prompt

```mermaid
flowchart LR
    U[Pedido original e intenção] --> Q[Consultas por assunto ou item]
    Q --> T[Texto e nomes exatos]
    Q --> V[Vetores e chunks]
    Q --> W[Web e fontes oficiais quando aplicável]
    T --> H[Fusão e reranking]
    V --> H
    W --> H
    H --> E[Janela do trecho com origem]
    E --> C[Cobertura, duplicatas e conflitos]
    P[Preferências ativas por item] --> B[Orçamento e composição]
    C --> B
    C --> L[Lacunas e itens pendentes]
    L --> B
    B --> F[Mensagens prontas para o modelo]
    F --> R[Resposta com referências]
```

### Recuperar a evidência certa

1. **Corrigir a ordenação e a exclusão no Postgres.** Deduplicar, ordenar pela nota e só então limitar. Excluir a sessão atual antes do limite, inclusive no fallback. Aproveitar o extrator de termos e a lógica de excertos de `conversation_recall` onde os contratos coincidirem. A ferramenta explícita já tem FTS, trigramas e vetores. [SQL da via automática](../db/async_client.py#L672) · [Busca explícita](../core/memory/conversation_recall.py#L302)
2. **Preservar a identidade do trecho.** Retornar ID da mensagem e do chunk ou posição encontrada, e buscar os vizinhos depois de ranquear. Para web, dividir por parágrafos e cabeçalhos, mantendo associados título e URL. O `SentenceWindowRetriever` do Haystack faz expansão por vizinhança em um `DocumentStore` com metadados de posição. Com as tabelas atuais, usar a lógica de excertos do Neo ou um adaptador e comparar o resultado. [SentenceWindowRetriever](https://docs.haystack.deepset.ai/docs/sentencewindowretriever)
3. **Testar consultas adicionais sob demanda.** Manter a pergunta original e usar termos de assunto ou uma consulta por item quando o pedido justificar. Comparar a fusão do Neo com `DocumentJoiner` em RRF e testar `BAAI/bge-reranker-v2-m3` sobre o mesmo conjunto. O `MultiQueryTextRetriever` é uma opção para a via textual se o retriever do Postgres tiver um adaptador adequado. [MultiQueryTextRetriever](https://docs.haystack.deepset.ai/docs/multiquerytextretriever) · [DocumentJoiner](https://docs.haystack.deepset.ai/docs/documentjoiner) · [BGE multilíngue](https://huggingface.co/BAAI/bge-reranker-v2-m3)

### Consolidar antes de renderizar

Representar cada evidência com origem, ID, trecho, data ou versão quando disponível, consulta que encontrou o trecho e posição no ranking. Agrupar por pergunta ou item. No Neo, o código decide cobertura e lacunas, descarta ecos, evita duplicatas e conserva fontes divergentes junto dos respectivos trechos. Para web, cada afirmação verificável liga a evidência por ID. Números exigem a relação com indicador, período e unidade. O Neo já usa padrões semelhantes no diário de pesquisa e na conferência de citações do `deep_read`. [Diário](../core/pesquisa/diario.py) · [Conferência de documentos](../core/documents/grounding.py)

Passar para o compositor apenas os itens elegíveis com origem. Preferências são selecionadas por item e escopo. O orçamento conta o texto renderizado e reserva espaço para instruções, histórico, evidências e resposta. Um `ChatPromptBuilder` pode renderizar o bloco já validado e exigir os campos esperados. Relevância, precedência, orçamento e critérios de evidência pertencem à política do Neo. [ChatPromptBuilder](https://docs.haystack.deepset.ai/docs/chatpromptbuilder)

## Ordem de implementação e medição

| Fase | Mudança | Medida de aceite |
| --- | --- | --- |
| 1 | Replay rotulado e correção da ordenação FTS, do escopo antes do limite e do trecho de origem. Incluir fatos no fim de mensagens, nomes exatos, continuações, preferências, fontes que divergem e consultas sem evidência. | Evidência certa no conjunto inicial (`Recall@k`) e presença do trecho correspondente no texto efetivo do prompt. |
| 2 | Consolidar por pergunta ou item, selecionar preferências individualmente e aplicar o orçamento após filtrar. Preservar referências ao renderizar. | Cobertura por item, proporção de turnos com contexto inútil, preferências aplicáveis incluídas, afirmações sustentadas e tokens finais por camada. |
| 3 | Medir RRF e reranking em variantes isoladas. Primeiro replay com os mesmos candidatos, depois sombra com diário e latência. | Posição da primeira evidência correta (MRR), evidência útil no prompt, acerto da resposta, p95 e falhas por etapa. Avaliadores automatizados complementam amostra humana e regras exatas para valores e datas. |
| 4 | Aplicar recorte por evidência à web e alimentar o redator com cobertura e IDs. Comparar o texto entregue pelo Neo com a seleção feita no serviço de pesquisa. | Cobertura de afirmações por fonte, precisão de número com unidade e período e tempo para obter e consolidar evidências. |

O replay precisa registrar o conjunto antes do corte, o resultado de cada etapa e os IDs presentes nas mensagens finais. A régua existente relê memória recuperada do diário e ajuda a avaliar a admissão, mas o formato atual do script não reconstrói a lista anterior ao corte nem repõe a informação de papel ao criar `Trecho`. Os avaliadores do Haystack podem medir recall, MRR e fidelidade sobre o material rotulado. [Replay atual](../scripts/regua_contexto_antigo.py#L37) · [Avaliadores Haystack](https://docs.haystack.deepset.ai/docs/evaluators)
