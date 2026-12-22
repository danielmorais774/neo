# Composição de imagens como tool do cérebro

**Status: concluído em 30/11** (ver [§11](#11-encerramento-3011)).

Substitui a **entrada** do [plano da composição verificada](composicao-imagens-verificada-plan.md). Valem do plano anterior o contrato, a coleta com prova de vínculo, o recibo, a validação dos bytes e a fronteira de publicação. Este plano muda só quem conversa com o usuário e quem decide a identidade de cada item.

Incidente `5b166e92-7fbb-4bc5-8f6f-bebda0abe5cd` · Zion `fai_20261130_uxg9` (mais `h78a`, `emrm`, `r23z`, `rw8e`, `k4dc`, todos do mesmo dia) · análise `ses_20261130_s9iu`

## 1. Estado de partida

- O código do Codex (`core/composition/`, migração `ic3d4e5f6a7b`, ganchos no `ai_service.py`, `image_composition` no classificador) **não tem commit**. Mesmo assim roda em produção pelo Mutagen e pelo `--reload`.
- Em 30/11 a entrada foi desligada: `[composicao] enabled = false`. `resume_existing = true` mantém o desfecho e o download das composições já aceitas. Os turnos do Daniel voltaram ao cérebro normal.

## 2. Problema medido

Na sessão 5b166e92, o pedido trazia os cinco itens, o layout e o pedido de aprovação. Os dois turnos foram para o interceptador, voltaram `invalid_proposal` e pediram "os detalhes que devo usar". Nenhuma linha foi gravada em `image_composition`.

Replay de `propose_interpretation` no container, com o mesmo modelo (`deepseek/deepseek-v4.1-flash-1017`) e o mesmo prompt:

| Medida | Resultado |
| --- | ---: |
| 2ª chamada (depois da busca) com `finish=length`, `reasoning_tokens=4096` e conteúdo vazio | **3 de 7** |
| Rodadas boas que devolveram `question` junto com os itens (o `prepare` descarta os itens) | 2 de 2 |
| QIDs propostos pelo modelo que apontavam para a seleção certa | **3 de 10** (Q170 = Pirate Parties International, Q184 = Belarus) |
| QID top-1 de `wbsearchentities` pelo nome, resolvido em código | **5 de 5** |
| Logo no Wikidata (P154) para as cinco seleções | 1 de 5 (só Brasil) |
| Imagem principal do artigo da Wikipédia (sitelink do QID, `pageimages`, `pilicense=any`), enwiki e ptwiki | **5 de 5** emblemas |
| P31 comum às cinco entidades | 5 de 5 (`Q135408445`) |

Postgres, 15 versões em 7 sessões: só saíram completas as composições com dados curados (bandeiras, `rosters/fifa-club-world-cup-2025.json` e `media_bindings.json`, que traz a API da ESPN para o Urawa e uma XPath para o logo do Sundowns). O único pedido livre que chegou à coleta (b5b9087b v7, seleções) ficou em 1/5.

## 3. Classe do defeito

| Defeito | Onde ocorre hoje | Onde mais morde |
| --- | --- | --- |
| Caminho paralelo ao cérebro chama o LLM sem as proteções do laço principal: raciocínio ligado, sem retentativa quando vem vazio, sem `sem_conteudo`, sem request no diário | `proposal.py` `propose_interpretation` | ~20 chamadores diretos de `provider.complete` (juiz, triagem, brief, research). Não existe ajudante comum para "JSON estruturado" |
| Falha interna vira pergunta ao usuário | `chat.py` `error_reply` (padrão), `reference_unavailable`, `selection_not_requested` | h78a e k4dc: pedem referência que ele nunca citou |
| O fio da conversa só existe se o código chegar a uma linha | `composition_clarification` montado depois da proposta. Exceção apaga o fio | uxg9, h78a. Qualquer resposta curta depois de uma falha |
| Pergunta descarta o trabalho resolvido | `prepare`: `if proposal.question: return` antes de gravar os itens | rw8e, r23z: o "pode" não tem a que se ligar |
| Regex interpreta linguagem natural | `_APPROVAL`, `_PARTIAL_APPROVAL`, `allows_inheritance` (três frases) | Toda confirmação e revisão fora das frases previstas |
| Turno capturado antes do cérebro, sem volta | `ai_service`: gancho antes do classificador e `prepare` depois dele, que capturam qualquer `DIRECT_RESPONSE` depois de uma pergunta da composição | Mudança de assunto depois da pergunta. Falha da composição não cai no cérebro |
| Identidade do item escolhida pelo modelo de memória | `Item.id` = QID que o modelo escreve | Todo item fora dos dados curados |
| Dado do incidente embutido como fonte | `media_bindings.json`, `bindings.py`, `rosters/` no pacote | Os E2E "complete" passam por causa deles. Regra por site |

## 4. Desenho

O cérebro conversa, pesquisa em várias rodadas e entende "pode", "troca o fundo" e "deixa pra lá". O código resolve a identidade, fixa as versões, coleta, valida, publica e escreve o desfecho.

```text
cérebro (histórico, memória, busca, laço endurecido)
  → composicao_propor(itens por NOME, mídia, layout)
      servidor: nome → entidade (Wikidata), tipo coerente, mídia disponível por item
      grava versão pending e devolve a lista resolvida com as lacunas
  → cérebro mostra a lista e conversa
  → composicao_ajustar(operation_id, mudanças) → nova versão, anterior superseded
  → composicao_montar(operation_id) → coleta, compõe, recibo, publica
      servidor escreve o estado (complete / partial / blocked) e as contagens
```

### 4.1 As três tools

Todas são server-side e por requisição, com `user_id` e `session_id` do turno (padrão do `JobToolExecutor` em `_with_job_tools`). Ficam com o prefixo `composicao_` em `_SKILL_OWNED_TOOL_PREFIXES`: o classificador nunca roteia para elas. Os esquemas são curtos, porque cada esquema na mesa paga contexto em toda rodada (47% do fixo, medido em 28/11).

- **`composicao_propor`** recebe `itens` (nome e, opcionalmente, o que o item é), `midia` (`logo`, `bandeira`, `foto`), `layout` (colunas, largura, altura, fundo, título), `anexos` e `referencia_file_id`. Opcionais: `lista_fonte` (URL da lista quando o pedido é "todos de X") e `aguardar_aprovacao`. Devolve `operation_id`, a versão e cada item com rótulo, descrição, QID e se a mídia foi achada e onde. Devolve também `ambiguos` (candidatos reais) e `sem_midia`.
- **`composicao_ajustar`** recebe `operation_id` mais as mudanças: trocar, tirar ou pôr item, escolher candidato de um ambíguo, layout, `aceitar_parcial`. Cria a versão N+1 e marca a anterior como `superseded`.
- **`composicao_montar`** recebe `operation_id`. Executa **a versão vigente** com o `CompositionService` atual (`_execute` e `_publish`). Devolve estado, presentes, faltantes, `file_id` e `texto_do_estado`.

Erro de tool sempre traz `motivo` e `precisa_do_usuario` (verdadeiro ou falso). Falha interna (rede, 429, timeout) volta como `precisa_do_usuario=false`: o cérebro retenta ou explica, sem pedir detalhes que o usuário já deu.

### 4.2 Decisões em código

- **Identidade.** O modelo manda nomes, e o servidor resolve com `wbsearchentities` no idioma do pedido. O QID gravado é sempre um candidato que a própria busca devolveu. Uma escolha do modelo em `ajustar` só vale se estiver entre os candidatos guardados na versão. Quando a maioria dos itens compartilha um P31 e algum diverge, o divergente vira `ambiguo` com os candidatos. Isso mede coerência da lista, não categoria por palavra.
- **Cadeia de mídia por item.** Todas as etapas ficam presas ao QID: propriedade do Wikidata (P154, P41 ou P18; P94 para brasão) → imagem principal do artigo ligado por sitelink (`pageimages`, wikis em ordem configurável, miniatura PNG para SVG) → site oficial (P856), com o `associated_image` que já existe → anexo atribuído pelo usuário. Cada passo grava a evidência no contrato. Sem tabela de site.
- **Versão e aprovação.** `montar` executa só a versão vigente; versão `superseded` é recusada. Em turno posterior ao da proposta, a mensagem do usuário desse turno vira `approved_by`. `aguardar_aprovacao=true` faz o servidor recusar `montar` no mesmo turno de `propor`. O modelo só consegue acrescentar a trava, nunca tirá-la.
- **Estado da conversa vem do banco.** Enquanto a sessão tiver composição `pending` ou `partial`, um bloco de sistema montado do `image_composition` entra no turno: `operation_id`, versão, itens, faltantes, estado. O cérebro não precisa lembrar o id; `montar` e `ajustar` sem id usam a versão vigente da sessão.
- **Retomada barata.** Ativo já verificado (QID, URL de origem e sha256) é reaproveitado dentro da operação. "Tenta de novo os que faltaram" coleta só os faltantes (emrm).
- **Desfecho.** `texto_do_estado` é escrito pelo `outcome_reply` a partir do recibo. Se a resposta final do turno não contiver esse texto, o servidor o anexa. O marcador `[[IMAGE:file:id]]` só passa pelo `screen_catalog_delivery` se o recibo estiver válido.
- **Lista "todos de X".** O cérebro pesquisa a lista e manda os itens com a `lista_fonte`. O servidor confere que cada item aparece na fonte. Quando a fonte é um artigo da Wikipédia, resolve os links da página para QIDs (`pageprops`) e devolve como `possivelmente_faltando` as entidades com o mesmo P31 que não estão na lista. Esse era o defeito de seleção do incidente original (3 de 6).
  - **Filtro.** O cérebro manda só os nomes do que restringe (`filtro`: "Brasil", "Ásia", "Campeonato Brasileiro de Futebol - Série A"). A relação **sai dos próprios itens**, nunca de uma tabela de propriedades:
    - o código procura a propriedade que liga a maioria dos itens a um candidato do filtro; a direta vem primeiro;
    - se a direta não cobre `filtro_min_fracao` da lista, entra o salto por uma entidade no meio (seleção → país → continente);
    - cada nome do filtro fica com o candidato a que os itens chegam (o "Série A" dos clubes listados, não o italiano).
  - **Saídas:** `fora_do_filtro` (item da lista sem a relação) e `possivelmente_faltando`. Abaixo da fração, nada é apontado e a nota diz que não foi conferido.
  - **Conferência é aviso:** se ela falhar (429, prazo), a proposta segue e a nota diz por quê.

### 4.3 Como o cérebro chega às tools

Skill `skills/composicao-imagens/SKILL.md` do tipo `tool_backed`, com `tools: [composicao_propor, composicao_ajustar, composicao_montar, web_search, web_fetch]`. Ela entra no catálogo do prompt (o cérebro pode ler com `skill_read`) e tem keywords estreitas ("lado a lado", "emblemas", "escudos", "bandeiras", "logos", "grade de imagens", "montagem de imagens"). Como acontece com toda skill, as tools só pagam contexto depois da leitura. O corpo da skill diz quando usar e o que não usar: imagem única, arte livre e reapresentação de arquivo seguem pelo fluxo comum.

### 4.4 O que sai

- Os ganchos do `ai_service.py`: confirmação antes do classificador, `_composition_router_context`, `prepare` depois do classificador, `_composition_message` e `_composition_outcome`.
- `ROUTING_HINT` e o campo `image_composition` em `intent_router.py` e `RoutingDecision`.
- `chat.prepare`, `chat.legacy_reference` (a referência passa a ser `referencia_file_id`, resolvida pelo `FileLedger`), `proposal.propose_interpretation`, `allows_inheritance`, `confirms` e `permits_partial`.
- `bindings.py` e `media_bindings.json`. `rosters/` vai para `tests/replay/composition/` como fixture.
- Constantes órfãs do `neo.toml`: `proposal_max_tokens`, `proposal_history_*`, `clarification_history_messages`, `search_budget`, `search_max_chars`.

Fica: `contract.py`, `collect.py` (`PublicSources`, `wikidata_image`, `associated_image`), `png.py`, `pipeline.py`, `publication.py`, `service.py` (sem os caminhos de confirmação por regex), a migração e a tabela `image_composition`, o 403 do download de composição alheia.

## 5. Fases e critérios de aceite

| Fase | Entrega | Evidência para concluir |
| --- | --- | --- |
| **F0. Corpus e régua** | Corpus com os pedidos reais (5b166e92, 96f87923, b5b9087b, 2905041a, 7d2c4e35) e de outras categorias: bandeiras, logos de empresas, fotos de variantes do catálogo anexado, "todos os X da página Y". Respostas HTTP gravadas para os testes. Régua: QID certo, mídia achada por item, chamadas de tool, tempo até a entrega | Tabela por categoria com o top-1 do resolvedor e a cobertura da cadeia, mais a linha de base do fluxo antigo (2905041a: 46 tools, 233,6 s, 1/3) |
| **F1. Resolvedor e cadeia de mídia** | `core/composition/resolver.py`: busca em lote, coerência de P31, cadeia de mídia com evidência, `retry-after` respeitado, consultas agrupadas (`wbgetentities` até 50 ids, `pageimages` com vários títulos). Sai `bindings.py` | No corpus da F0: ≥ 95% de QID certo e ≥ 90% de mídia achada fora dos dados curados. As cinco seleções de 5b166e92 saem 5/5 sem dado embutido |
| **F2. Tools, skill e bloco de estado** | As três tools, o executor por requisição, o prefixo `composicao_`, a skill e o bloco de estado lido do banco | Testes: versão superseded recusada, `aguardar_aprovacao` recusa `montar` no mesmo turno, escolha fora dos candidatos recusada, falha interna com `precisa_do_usuario=false`, retomada coleta só os faltantes |
| **F3. Retirar o interceptador** | Remoções do §4.4. Classificador sem o campo novo | Suíte inteira pelo `.venv`. O `RoutingDecision` sem `image_composition`. Nenhum turno do corpus passa por `prepare` |
| **F4. Desfecho** | `texto_do_estado` garantido na resposta, marcador só com recibo válido (o recibo no ⓘ saiu: D5) | Zero `complete` sem cobertura integral. Mensagem que diz 4/5 para recibo 4/5. Um turno em que o modelo omite o estado recebe o texto anexado pelo servidor |
| **F5. E2E e ativação** | `enabled = true` para a conta do Daniel e depois para todas | IDs dos E2E do §6 com diário conferido. p50/p95 e chamadas de tool contra a linha de base da F0 |

Constantes novas no `neo.toml` via `shared/ajustes.py`, na mesma seção `[composicao]`: `wikis_preferidas`, `candidatos_por_item`, `wikimedia_lote`, `retry_after_max_s` e `mesmo_tipo_min_fracao`. O `tests/test_ajustes.py` cobra a linha de cada uma.

## 6. Roteiro de E2E (desktop, conversa nova em cada bloco)

**A. O caso do incidente.** Cole:

```text
Crie uma imagem sem título com os emblemas das seleções masculinas de futebol de Japão, Brasil, Suécia, Canadá e África do Sul, lado a lado. Mostre a lista antes de gerar.
```

Esperado: a lista com os cinco nomes e, para cada um, onde a imagem foi achada, sem gerar nada. Depois responda `sim, pode montar` (frase que a regex antiga recusava). Esperado: PNG 5/5 sem título e o texto de estado dizendo 5 itens. No diário: `composicao_propor` uma vez, `composicao_montar` uma vez, nenhum `invalid_proposal`.

**B. Revisão no mesmo chat.** Depois do A:

```text
Agora faz igual, mas com fundo preto e sem o Canadá.
```

Esperado: `composicao_ajustar` sobre a versão vigente (sem nova pesquisa), PNG com 4 itens e fundo preto.

**C. Mudança de assunto depois da lista.** Conversa nova: cole o prompt do A e, quando a lista aparecer, mande:

```text
Deixa isso pra depois. Me explica rapidinho o que é impedimento no futebol.
```

Esperado: explicação normal, sem tentativa de composição. A composição fica `pending`, e um "pode montar" mais tarde ainda a encontra.

**D. Outra categoria (prova de que não é regra de futebol).**

```text
Monta uma imagem com os logos da Petrobras, Vale, Itaú, Embraer e Natura numa fila só, fundo branco, sem título.
```

Esperado: monta direto (ninguém pediu aprovação), PNG 5/5 ou parcial com os faltantes nomeados e nenhum arquivo apresentado como completo se faltar item.

**E. Lista "todos de X" (opcional, prova do filtro genérico).** Conversa nova:

```text
Monta uma grade com as bandeiras de todos os países da América do Sul, sem título.
```

Esperado: `composicao_propor` com `lista=conjunto` e `filtro` ("América do Sul"), sem precisar de busca, e o resultado traz `filtro.conferido = true`. A grade sai com os 12 países, e a resposta diz "Conferi a lista pela Wikipédia: nenhum item de América do Sul ficou de fora." (ou quais podem faltar).

**F. Grupo que os itens não apontam (o caso do incidente original).** Conversa nova:

```text
Monta os escudos de todos os clubes brasileiros que jogaram o Mundial de Clubes de 2025, lado a lado, sem título.
```

Esperado: `filtro` com o torneio e "Brasil". O servidor confere pelo artigo do torneio, e a imagem sai com Flamengo, Palmeiras, Fluminense e Botafogo. Se o cérebro esquecer algum, a conferência aponta e a resposta diz quem pode faltar.

Mande os ids das sessões para a conferência no diário (`/app/logs/session-<id>.md`) e no `image_composition`. O roteiro não mede a latência p95 nem a lista "todos de X": essas ficam na régua da F0/F5.

## 7. Decisões

Decididas pelo Daniel em 30/11, todas como propostas:

- **D1. Aprovação.** Montar direto quando nada ficou ambíguo. Esperar só quando o pedido pede (`aguardar_aprovacao`) ou quando há `ambiguos`/`sem_midia`.
- **D2. Imagens não livres da Wikipédia.** Aceitar (uso pessoal) e registrar a licença no recibo.
- **D3. Commit do trabalho do Codex.** Feito em `bfe25d2`, com o plano em `31ae9e5`.

Decididas pelo Daniel em 30/11, depois do reteste:

- **D5. Recibo no ⓘ do desktop e do painel: fora do plano.** O ⓘ só existe para jobs; o turno do cérebro não leva `delivery`. A resposta já traz a imagem e a contagem conferidas pelo código, e o recibo (fonte e licença de cada item) fica no banco e no diário. Vira item futuro.
- **D6. Ativação para todas as contas depois do reteste das correções do §10.** Diário ok → `enabled_users = []` no commit que fecha o plano.

Em aberto:

- **D4. User-Agent com contato para a Wikimedia.** Ver o [§9 da F0](composicao-como-tool-do-cerebro-f0.md).

## 8. Andamento

- **F0 (30/11):** corpus, régua, retrato para testes e linha de base em [composicao-como-tool-do-cerebro-f0.md](composicao-como-tool-do-cerebro-f0.md). O §7 de lá muda a F1:
  - nome próprio na entrada;
  - coerência de tipo com P279 (40/41);
  - uma consulta SPARQL com busca `mwapi`;
  - cache por entidade no Postgres;
  - rank mais alto e ordem de logos;
  - filtro estruturado na seleção de lista.
- **F1 (30/11, commit `c3980b3`):** `core/composition/resolver.py` e `core/composition/cache.py`. Saíram `bindings.py` e `media_bindings.json`.
  - **Transporte:**
    - uma consulta SPARQL com busca `mwapi` para a lista inteira, mais uma de fatos;
    - se o SPARQL falhar ou não responder em `sparql_recurso_s` (3 s), a API do MediaWiki começa em paralelo e vale a primeira resposta;
    - erros com HTTP 200 e `Retry-After` tratados;
    - **trava por host** para o processo inteiro depois de um 429, porque insistir só prolonga o limite;
    - User-Agent com o contato de `NEO_WIKIMEDIA_CONTACT` (D4, vazio por padrão).
  - **Decisão:**
    - coerência de tipo com P31 e superclasse direta;
    - mídia vigente: rank mais alto, depois sem data de fim (P582), depois o início (P580) mais recente;
    - ordem de logos da F0;
    - `a_conferir` em toda imagem que não veio de fonte própria do tipo.
  - **Cache:** tabela `composition_cache` (busca, entidade e imagem do artigo), com validade em `cache_dias`. Sem a tabela, desliga sozinho.
  - **Contrato e coleta:** `Source.media` (`MediaRef`) só vale com a entidade do próprio item, e a coleta baixa a URL resolvida. GIF estático aceito, animado recusado. `CompositionError.retry_after` leva à F2 quanto esperar.
  - **Aceite no retrato da F0:** 40/41 QIDs e 39/41 primeiras fontes, sendo os erros a Natura &Co (entidade errada de propósito) e o Java (P154 é o mascote). As cinco seleções da 5b166e92 saem 5/5 sem dado embutido. `tests/files/test_composition_resolver.py` tem 22 testes.
  - **Ao vivo, antes do limite de taxa:** 6 de 7 categorias sem cache. QID certo em 35/36, primeira fonte certa em 34/36, **36/36 baixadas e decodificadas pela coleta real**, 7,6 a 15,5 s por lista. Com cache: 0 requisições.
  - **Achado ao vivo:** a Petrobras tem quatro logos "normal" que o SPARQL devolve em ordem arbitrária, e saiu o de 1958. A correção pelos qualificadores de data vale para todo histórico de logo e bandeira.
  - **Pendente:**
    - migração `jc4d5e6f7a8b` (o Daniel roda);
    - revalidar ao vivo com `scripts/regua_composicao.py resolvedor --baixar` quando o limite da API zerar. Depois das medições do dia, a API respondia 429 com `Retry-After` 18 s;
    - a seleção de lista com filtro estruturado foi para a F2, junto de `lista_fonte` na tool.
- **F2 (30/11, commit `150831e`):** as três tools em `core/composition/tools.py`, o fluxo no banco em `service.ToolFlow` e a skill `skills/composicao-imagens`.
  - **Entrada:**
    - registradas no registry global (`api/main.py`);
    - prefixo `composicao_` escondido do classificador e do SERVER_TOOL;
    - risco `{fonte_externa}` em propor e ajustar, `{fonte_externa, atuacao}` em montar;
    - executor por turno (`_with_composition_tools`) fora do `workbench_enabled`, como a agenda, com o portão;
    - skill `tool_backed` com `requires: [composicao]`, que fica fora do catálogo enquanto `[composicao] enabled = false`.
  - **Estado no banco:**
    - tabela nova `image_composition_meta` (migração `kd5e6f7a8b9c`), com turno de origem, aprovação pedida, pendentes (com os candidatos dos ambíguos), descrição dos itens, tipo da lista e conferência da lista-fonte;
    - tabela à parte, e não coluna nova em `image_composition`: o Mutagen e o `--reload` põem o modelo no ar antes da migração, e uma coluna nova quebraria a retomada das composições aceitas. Aconteceu aqui por um minuto, sem consulta no período, e foi revertido.
  - **Decisões em código:**
    - `montar` recusa no mesmo turno de uma proposta com `aguardar_aprovacao`; no turno seguinte, a mensagem do usuário vira `approved_by`. Quem entende "sim, pode montar" é o cérebro, não a regex;
    - versão substituída é recusada, e a vigente é a mais recente não substituída;
    - escolha de ambíguo só entre os candidatos guardados;
    - pendente trava a montagem;
    - falha de rede ou da Wikimedia volta com `precisa_do_usuario=false` e `tentar_em_s`.
  - **Retomada (`tentar_faltantes`) e parcial autorizado:** a versão nova prende cada item verificado à URL que venceu, e o faltante começa na primeira fonte não tentada (fai_20261130_emrm).
  - **Revisão (`composicao_ajustar`):**
    - remove, adiciona com a dica de tipo da lista, escolhe ambíguo e muda o layout;
    - quando a anterior tem arquivo, aponta `versao_de`;
    - as colunas automáticas acompanham a contagem.
  - **Lista-fonte:**
    - artigo da Wikipédia: as ligações da página dão `fora_da_fonte`;
    - com `filtro`, a relação é descoberta pelos itens (§4.2), sem lista fixa de propriedades. A primeira versão aceitava só P17 (país) e P30 (continente), o formato do incidente; foi generalizada em 30/11 depois da revisão de classe;
    - sem filtro, só `fora_da_fonte`;
    - fora da Wikipédia, `verificada=false`;
    - falha da conferência não derruba a proposta.
  - **Achados ao vivo (30/11).** A conferência da lista só tinha sido testada com o cliente falso, e a F0 media a seleção carregando as entidades pela API. Três defeitos, todos corrigidos:
    - `members` estourava o prazo: sem ordem forçada, o SPARQL começa pelo valor (todo P17 = Brasil). As consultas da lista agora usam `hint:Query hint:optimizer "None"` e partem das entidades ligadas;
    - o caminho de duas propriedades em sintaxe de caminho (`wdt:P1532/wdt:P30`) também estourava, porque o SPARQL o resolve sozinho para o banco inteiro. Vai em triplas explícitas;
    - as ligadas eram filtradas pelo tipo da coerência, que pode ser uma superclasse larga ("entidade territorial política"), e São Paulo e Curitiba entravam entre os países que faltavam. Agora o filtro usa os tipos diretos (P31) que cobrem `lista_tipo_min_fracao` dos itens, como a F0 media. Para os quatro países, isso deu estado soberano, país e nação;
    - a união com a superclasse (`?t wdt:P279 ?k`) no `members` também estourava. A consulta devolve o P31 de cada entidade alcançada, e o tipo é conferido no código.
  - **Falha do filtro não apaga o resto:** se a parte do filtro falhar (prazo, 429), o `fora_da_fonte` já conferido fica, e o `filtro` diz `conferido: false` com o motivo.
  - **Medido ao vivo com a versão final**, do container da VPS. Do Mac, a Wikimedia devolvia 429 em quase toda tentativa (espera de 38 a 120 s) e os prazos estouravam; da VPS, nenhum 429:

    | Caso | Relação achada | Possivelmente faltando | Tempo |
    | --- | --- | --- | ---: |
    | 3 clubes brasileiros do Mundial 2025, filtro "Brasil" | P17, 3/3 | Botafogo, o quarto | 2,3 s |
    | 3 seleções da Copa América 2024, filtro "América do Sul" | P1532 → P30 (salto), 3/3 | as outras 7 da CONMEBOL | 5,9 s |
    | 4 países, artigo "América do Sul" (1042 ligadas) | P30, 4/4 | os outros 8 estados soberanos, sem cidade | 2,9 s |

    O User-Agent ainda vai sem contato (D4).
  - **No laço do cérebro:**
    - bloco "Composição desta conversa" no `sys_context`, lido do banco a cada turno;
    - o PNG de `composicao_montar` vira arquivo produzido (cartão e download) e "saved" no registro de vínculos, como um `file_save`.
  - `reply.py` recebe o `outcome_reply`, que o `chat.py` reexporta até a F3.
  - **Testes:** `tests/files/test_composition_tools.py`, 19 testes (12 da F2 e 7 da lista-fonte). Suíte: 6829 passando e as 2 falhas antigas.
  - **Pendente na época:** as duas migrações (aplicadas: `alembic_version` = `kd5e6f7a8b9c`) e a F3.
- **F3 (30/11, commit `8447b2c`):** o interceptador saiu. Publicado da cópia no scratchpad em quatro passos, na ordem em que nenhum estado intermediário quebra o turno: `ai_service.py` e o classificador primeiro; depois `types.py`, `service.py` e as remoções; depois o `neo.toml`; por último o `ajustes.py`.
  - **Saiu do `ai_service.py`:**
    - a confirmação por regex antes do classificador;
    - a dica `ROUTING_HINT` no contexto do classificador;
    - o `prepare` depois dele;
    - `_composition_service`, `_composition_message` e `_composition_outcome`.

    O turno vai inteiro para o cérebro; a composição só entra pelas tools.
  - **Saiu do classificador:** o campo `image_composition` do `RoutingDecision` e o parse dele no `intent_router.py`.
  - **Saiu do pacote:**
    - `chat.py` e `proposal.py`;
    - no `service.py`, `confirms`, `permits_partial`, `propose`, `approve`, `allow_partial`, `confirmation_target`, `partial_target`, `clarification_context` e `invalidate_open_version`;
    - `rosters/` foi para `tests/replay/composition/` como fixture.
  - **Constantes órfãs fora do `neo.toml`:** `resume_existing`, `search_budget`, `proposal_max_tokens`, `proposal_history_messages`, `clarification_history_messages`, `proposal_history_chars` e `search_max_chars`. Com `enabled = false`, a skill fica fora do catálogo e as tools recusam.
  - **Testes:** `test_verified_composition.py` foi portado para o `ToolFlow`, sem perder as garantias:
    - transação e recibo;
    - versão substituída recusada;
    - bytes adulterados;
    - portão do blob;
    - versão em execução que impede versão nova, e prazo vencido que não publica;
    - parcial autorizado;
    - marcadores presos ao recibo.

    Saíram os 4 testes do interceptador e da lista embutida. O `test_interceptor_is_gone` confere que o `RoutingDecision` não tem o campo, que o `AIService` não tem os métodos e que os dois módulos não existem.
  - **Suíte pelo `.venv`:** 6824 passando e as 2 falhas antigas (`test_judge_on`, `test_resposta_so_com_espaco_volta_vazia`).
  - **Produção:** saudável (200) depois de cada passo. O `neo.toml` carregou sem aviso, e o `RoutingDecision` do container não tem o campo.
  - **Banco:** as migrações `jc4d5e6f7a8b` e `kd5e6f7a8b9c` já estão aplicadas (`alembic_version` = `kd5e6f7a8b9c`).
  - **Pendente:** a F4 (texto do estado garantido pelo servidor) e a F5 (flag ligada para a conta do Daniel e o E2E do §6).

- **F4 (30/11, commit `8447b2c`):** o desfecho escrito pelo código chega ao usuário. Feito como contrato de qualquer tool, não como caso da composição.
  - **Contrato (`core/entrega/turno.py`):**
    - a tool devolve `desfecho` (`{"texto", "chave"}`), um texto escrito a partir da evidência;
    - a última tool de cada chave vale (montar, ajustar e montar de novo no mesmo turno: fica a última);
    - resultado com erro não tem desfecho, porque quem explica o erro é o modelo.
  - **Os dois laços garantem o desfecho em toda saída:**
    - o cognitivo (`_fechar`) nas quatro: resposta normal, limite de recusas de validação, frase de entrega de job e recusa sem tools;
    - o do agente no `_build_result`, sua saída única.
  - **Sem repetição:**
    - por parágrafo, o que o modelo já disse (mesmo sem o negrito ou o escape dos nomes) não se repete;
    - um marcador `[[IMAGE:file:<id>]]` conta como dito se o id já está na resposta, com ou sem legenda;
    - sem texto do modelo, o desfecho vira a resposta, no lugar do "Parei sem conseguir fechar uma resposta".
  - **No diário:** cada anexo do código vira o evento "Desfecho garantido pelo código", com os trechos.
  - **Composição:** `composicao_montar` declara `desfecho` igual ao `texto_do_estado` (`outcome_reply`, escrito pelo recibo). Um recibo 4/5 sai "Conferi 4 de 5 itens" mesmo que o modelo diga 5.
  - **Marcador só com recibo válido:** o `screen_catalog_delivery` roda depois do laço, então o marcador anexado pelo desfecho passa por ele também.
  - **Furo achado no E2E (session-983aa6ba, 30/11) e corrigido.** O filtro só reconhecia marcador com id em forma de UUID. "A grade está pronta: `[[IMAGE:file:NA]]`" passou direto: o PNG estava no sandbox, o `file_save` nunca rodou e o Daniel perguntou "cade a imagem?". A guarda de alegação também deixou passar, porque confere se o arquivo existe, não se foi entregue. Agora:
    - **no laço** (`_marcadores_sem_arquivo`): marcador que não aponta para arquivo entregue no turno nem para arquivo disponível no catálogo ganha uma rodada para publicar com `file_save`. Vale para placeholder, nome, UUID inventado e imagem do sandbox não publicada;
    - **na saída** (`screen_catalog_delivery`, nos quatro caminhos: laço cognitivo, SERVER_TOOL, jobs e sessão filha): todo marcador `file:` sem arquivo do usuário sai, e a resposta ganha "O arquivo citado acima não chegou a ser entregue." O caminho SERVER_TOOL não passava pelo filtro;
    - **testes:** `tests/test_marcador_sem_arquivo.py` (3) e os casos novos em `test_relay_and_markers_follow_catalog_receipt`.
  - **Zero `complete` sem cobertura integral (banco de produção, 30/11):** as 9 composições `complete` têm arquivo, nenhum faltante e todos os itens do contrato presentes. Das 3 `partial`, só 1 tem arquivo, a parcial autorizada.
  - **Testes:**
    - `tests/test_desfecho_do_codigo.py` (8): omitido, copiado sem formatação, cópia parcial, sem texto, última por chave, os dois laços;
    - o `composicao_montar` declara o desfecho em `test_composition_tools.py`;
    - suíte: 6836 passando e as 2 falhas antigas, com a guarda do marcador.
  - **Fica para o E2E (F5):** conferir no desktop e no painel que a mensagem mostra a imagem e o texto do estado, e que o cartão de download aparece.
  - **Portão da skill por usuário (preparação da F5):** o `requires: [composicao]` olhava só o `enabled`. Ligada a flag, a skill apareceria para todo usuário, e as tools recusariam quem não está em `enabled_users`. Agora, num turno, o catálogo usa o mesmo `accepts_new` das tools (pela `current_authority()`). Fora de turno, como no painel, vale só o `enabled`.

- **F5 (30/11, ligada para a conta do Daniel):**
  - **1ª rodada** (dacb0d52, 2c4a7324, 0fef43ac, 983aa6ba): a flag estava desligada, e nenhuma `composicao_*` rodou. O cérebro improvisou:
    - SVG desenhado "crest-inspired" no lugar dos emblemas;
    - 379 s e 39 rodadas para os logos;
    - grade sem `file_save` e "`[[IMAGE:file:NA]]`" na resposta (o furo do marcador, corrigido na F4).
  - **2ª rodada, com a flag ligada:**

    | Bloco | Sessão | Resultado |
    | --- | --- | --- |
    | A + B | 3f332407 | Lista conferida e aprovação respeitada. "pode sim" montou 5/5 com os emblemas oficiais; a revisão montou 4/4 com fundo preto e `versao_de`. Imagens conferidas: grade regular, emblemas reais |
    | C | 15c7f337 | A lista ficou pendente e o impedimento foi explicado normalmente |
    | D | 7ec3a2d8 | **Não usou a composição.** O "fila" de "numa fila só" casou com a skill `playlists` (1 palavra-chave contra 0 da composição), e o cérebro desenhou os logos num SVG e os "conferiu" com `file_olhar` |
    | E | 97979dee | 12/12 bandeiras reais, mas pequenas: o modelo mandou `altura: 250` para 3 linhas (células de 375 × 83 px) |

  - **Corrigido depois da 2ª rodada:**
    - **geometria** (`_geometria_dita`): zero, negativo ou vazio é "não informado". O `altura: 0` custou uma rodada recusada em 3 de 3 sessões. Largura e altura só valem com o número escrito na mensagem do usuário; sem ele, o código calcula células quadradas. Colunas ficam com o modelo;
    - **contagem repetida:** "Os 5 emblemas estão na imagem" + o desfecho "Os 5 itens aprovados estão no PNG". A tool e a skill agora dizem que o servidor põe o `texto_do_estado` e que o modelo não reescreve a contagem nem o marcador;
    - **roteamento:** a skill ganhou "logos", "logomarcas", "numa fila so" e "uma fila so". "logos" (plural) é sempre a marca, e "numa fila só" é layout. O pedido D casa 2 contra 1 da `playlists`, e "o que tem na minha fila de música?" continua com a `playlists`.
  - **Testes:** 3 novos em `test_composition_tools.py`; suíte com 6839 passando e as 2 falhas antigas.
  - **3ª rodada (reteste, 18:07 a 18:10 UTC), diário, `image_composition` e PNG conferidos:**

    | Bloco | Sessão | Resultado |
    | --- | --- | --- |
    | A | 8bd115b9 | Lista antes de gerar; "pode sim" montou 5/5. Emblemas reais |
    | D | a243ee72 | Usou `composicao_propor` e `composicao_montar`; 5/5 logos reais numa fila |
    | E | 2fd97478 | 12/12 bandeiras em células quadradas (1500 × 1125, 4 colunas) |

    Nenhuma rodada recusada por `altura: 0`.

  - **Régua contra a F0** (um caso por linha; amostra pequena demais para p95):

    | Caso | Antes (tools, tempo) | Agora (tools, tempo) |
    | --- | --- | --- |
    | Países da América do Sul (1617df09 → 2fd97478) | 4, 21,4 s, 12/12 | 2, 13,7 s, 12/12 |
    | Emblemas e escudos (2905041a t3–t5 → 8bd115b9, dois turnos) | 46, 233,6 s, 1/3 | 2, 33,4 s, 5/5 (outra lista) |
    | Logos numa fila (sem linha de base → a243ee72) | — | 2, 24,3 s, 5/5 |

## 9. Frente de classe (fora da composição)

O §3 diz onde cada classe ainda morde. As fases F0 a F5 corrigem a composição, e esta frente corrige os outros lugares. Ela não trava a ativação (F5): são outras áreas do Neo. Saiu da revisão de 30/11 ("o plano está na classe ou no caso?").

| Item | Classe | Onde morde hoje | Evidência para concluir |
| --- | --- | --- | --- |
| **C1. Ajudante comum de chamada estruturada** | LLM chamado fora do laço, sem as proteções dele | ~23 arquivos chamam `provider.complete` direto, cada um com a própria proteção (o juiz dos canais desliga o raciocínio). Numa busca rápida, `context_compactor.py`, `runner_research.py` e `memory_planner.py` não mostram sinal de desligá-lo; falta ler para confirmar | Um ajudante com raciocínio desligado, nova tentativa quando vem vazio ou com `finish=length`, `sem_conteudo` e o request no diário. Chamadores diretos fora dele = 0, ou exceções justificadas uma a uma. Replay de um chamador com o modelo que devolveu vazio |
| **C2. Erro de tool diz se precisa do usuário** | Falha interna vira pergunta ao usuário | `precisa_do_usuario` só existe nas tools da composição. As outras devolvem `error: str` (`shared/types.py`, `ToolResult`) | Antes de mexer: medir nos diários quantas falhas de tool são seguidas de pergunta pedindo o que o usuário já deu. Depois: o campo decidido em código pelo tipo da falha (rede, prazo e 429 = falso) em toda tool do servidor, e a medida de novo |
| **C3. Bloco-ponte como hipótese** | Semelhança de palavras vira prova do assunto (k4dc) | O bloco-ponte entra dizendo "Esta mensagem fala de um assunto do #X… Responda a partir disso" (`modules/desktop/ai_service.py`, perto de `bridge_ctx`). Depois da F3 a composição não o lê mais, mas o cérebro ainda o recebe como fato | Texto de hipótese, ou ponte só depois do juiz confirmar. Replay do turno 1 de b5b9087b (a ponte falsa não muda o assunto) e das pontes boas de 26/11 (continuam respondendo) |
| **C4. Coluna nova antes da migração** | Modelo chega a produção antes do banco (Mutagen + `--reload`) | Hoje é nota na memória e no Zion, e a saída deste caso foi a tabela à parte. Nota não impede | Checagem na subida do serviço que compara as colunas dos modelos com as do banco e acusa a diferença antes da primeira consulta. Teste: coluna no modelo sem migração gera o aviso |
| **C5. Identidade escrita de memória** | O modelo escreve o identificador em vez de escolher entre os reais | Já corrigida aqui, na URL de memória e no `file_id` por nome. O `entity_id` inventado no Home Assistant é o mesmo defeito | Conferir em que pé está. Se aberto, o mesmo desenho do resolvedor: o código lista as entidades reais e o modelo escolhe entre elas |
| **C6. Outras tools declaram `desfecho`** | O efeito conferido pelo código só chega ao usuário se o modelo relatar | O contrato da F4 vale para qualquer tool, mas só a composição o declara. Candidatas a conferir: tools que confirmam um efeito e dependem do modelo para dizer (o `ha_call_service` do incidente do `entity_id` inventado é a primeira) | Lista das tools que confirmam efeito. Cada uma devolve `desfecho` a partir da evidência, com teste de que a resposta o traz |
| **C7. Campo opcional preenchido com zero** | O modelo preenche todo campo opcional, e o zero vira valor | Corrigido na composição. Toda tool com campo numérico opcional que recusa zero pode morder igual | Levantar as tools com campo opcional `> 0`. O executor das tools do servidor trata zero e vazio como "não informado" onde zero não é valor válido, com teste |
| **C8. Palavra-chave solta de uma skill vence o pedido de outra** | O autoload conta palavras-chave; uma palavra comum ("fila") ganha quando a skill certa não tem as dela | Corrigido para a composição. Qualquer skill com palavra-chave de uma palavra só e sentido comum pode morder | Corpus de pedidos reais por skill. Medir em quantos a skill errada vence por uma palavra solta, e decidir em código o desempate (frase vale mais que palavra; empate sem autoload) |
| **C9. Mídia inventada apresentada como real** | Sem a imagem, o cérebro desenha a marca e diz que é ela. O `file_olhar` "confere" o próprio desenho | Fora da composição (7ec3a2d8: logos num SVG "confirmados" pelo `file_olhar`). Entra no plano de busca de imagens do Daniel | A resposta nunca chama desenho de logo, bandeira ou foto real; o desenho só sai declarado como desenho |

## 10. O que ficou aberto depois do reteste (30/11)

| Item | Fase | Estado |
| --- | --- | --- |
| **P1. Contagem repetida.** O modelo reescreveu a contagem nos 3 retestes ("Os 5 emblemas estão lado a lado"), e o desfecho do código vinha logo abaixo com a mesma contagem. A instrução na tool e na skill não bastou | F4 | Corrigido (§10.1) |
| **P2. Lista "todos de X" sem conferência.** `lista_fonte` e `filtro` foram vazios nas duas rodadas do bloco E. O cérebro listou de memória, e `filtro.conferido` nunca apareceu num E2E. É o defeito de seleção do incidente original (3 de 6) | F2/F5 | Corrigido (§10.2) |
| **P3. Recibo no desktop e no painel** | F4 | Fora do plano (D5) |
| **P4. Ativação para todas as contas** | F5 | Depois do reteste (D6) |
| **D4.** User-Agent com contato para a Wikimedia (`NEO_WIKIMEDIA_CONTACT` vazio) | F1 | Decisão do Daniel |
| Frente de classe C1 a C9 (§9) | fora das fases | Aberta; não trava a ativação |

### 10.1 P1: o trecho conferido declara os seus fatos

A classe: o código só reconhecia a cópia do desfecho, e qualquer paráfrase com a mesma informação ganhava a frase repetida. Vale para toda tool que declara `desfecho`, não só para a composição.

- **Contrato (`core/entrega/turno.py`):** `desfecho` aceita `partes`, cada uma com `texto` e `fatos`. Um trecho conta como dito quando a resposta o copia ou quando traz todos os fatos dele. A conferência ignora acento, caixa e formatação, aceita número por extenso de 2 a 29 e exige que o número esteja isolado (o "5" de "1500 px" não conta).
- **Composição (`reply.outcome_parts`):**
  - a contagem tem como fatos os números ("5"; "4" e "5" num parcial);
  - "Faltam" e "Presentes" têm como fatos os nomes;
  - o marcador conta pelo id, como antes.

  Um recibo 4 de 5 com a resposta "os 5 itens" não tem o 4, e o trecho entra.
- **Instrução:** a tool e a skill não pedem mais "não reescreva a contagem". Dizem que o servidor confere a resposta e anexa o que faltar.
- **Testes:** as três respostas do reteste não ganham trecho repetido. Recibo 4 de 5 com "os 5 itens" ganha. Sem acento, por extenso e "1500 px" são conferidos (`tests/test_desfecho_do_codigo.py`).

### 10.2 P2: quem montou a lista declara isso, e o código confere

A classe: a conferência dependia de um campo opcional que o modelo deixava vazio.

- **`lista` obrigatório no `composicao_propor`:**
  - `nomeada`: o usuário escreveu cada item;
  - `conjunto`: ele pediu todos (ou os N) de um grupo e a lista é do modelo;
  - `livre`: ele deixou a escolha com o modelo.

  Quem entende o pedido é o cérebro. O que vem depois é do código: `conjunto` sem `filtro` é recusado (`conjunto_sem_filtro`, `precisa_do_usuario=false`).
- **Sem `lista_fonte`, o artigo é o do próprio grupo** (`resolver.group_article`, pelo sitelink):
  - o do nome do filtro que nenhum item alcança por relação: "Copa do Mundo de Clubes da FIFA de 2025" liga os clubes que disputaram;
  - senão, o do valor da relação: "América do Sul" liga os países.

  O cérebro não precisa mais pesquisar a URL da lista.
- **Grupo sem relação:** quando o artigo é o do grupo e nenhuma relação liga os itens ao filtro, vale o tipo dos itens entre as entidades ligadas pelo artigo (`members` sem caminho). Se a conferência achar mais de `lista_faltando_max` faltando (24), o artigo é largo demais para ser a lista do grupo, e nada é apontado.
- **Desfecho:** com `lista=conjunto`, o texto do estado diz uma de três coisas:
  - "Conferi a lista pela Wikipédia: nenhum item de X ficou de fora";
  - "A conferência da lista achou N que podem faltar: …", com os nomes como fatos;
  - "Não consegui conferir se a lista está completa".

  O que entrou num `ajustar` sai do "pode faltar", e o que o usuário tirou não volta como faltando. O `proximo` e o bloco "Composição desta conversa" mostram o estado da versão vigente.
- **`members`:** cai para o rótulo em inglês antes do QID, para o nome nunca sair "Q77" na resposta.
- **Testes:**
  - conjunto sem filtro recusado;
  - artigo do grupo pelo sitelink;
  - desfecho com o que pode faltar e, depois do ajuste, com a lista conferida;
  - item tirado pelo usuário não volta;
  - grupo sem relação conferido pelo tipo;
  - artigo largo demais;
  - lista nomeada sem conferência (`tests/files/test_composition_tools.py`).
- **Suíte pelo `.venv`:** 6850 passando e as 2 falhas antigas.
- **Ao vivo, do container da VPS (30/11, código novo numa cópia em `/tmp`, apagada depois):**

  | Caso | Artigo escolhido pelo código | Resultado | Tempo |
  | --- | --- | --- | ---: |
  | Flamengo, Palmeiras e Fluminense; filtro: o torneio e "Brasil" | Mundial de Clubes FIFA de 2025 (o nome sem relação) | P17 = Brasil, pode faltar: Botafogo | — |
  | 9 dos 12 países; filtro "América do Sul" | América do Sul (o valor da relação) | P30, 9/9, pode faltar: Venezuela, Suriname e Guiana (os 3 tirados) | 9,5 s |
  | 4 clubes do Mundial; filtro só o torneio (sem relação) | Mundial de Clubes FIFA de 2025 | 468 ligadas, 34 clubes: passa do teto e nada é apontado (32 não cabem em 24) | 5,4 s |
  | 12 países; filtro "América do Sul" | — | 429 da Wikimedia antes da conferência: "não conferida", a proposta segue | — |

  - A primeira versão de `members` sem relação pedia o tipo e o rótulo das 468 ligadas, e estourou o prazo uma vez. Com o tipo dentro da consulta, antes dos rótulos, levou 0,5 s.
  - Os 429 desta rodada vieram depois das rodadas do E2E do dia, na busca de imagens (etapa antiga). D4 (contato no User-Agent) pode aliviar.

### 10.3 Terceiro reteste (30/11): o que falhou e o que mudou

Sessões c7490d7a (bandeiras), dda50480 (clubes) e 9f115264 (logos), diário, `image_composition` e PNG conferidos. As três imagens saíram certas (12/12, 4/4 com os escudos oficiais, 5/5). A conferência da lista não aconteceu em nenhuma das duas listas.

| Achado | Classe | Correção em código |
| --- | --- | --- |
| "países soberanos da América do Sul" e "Mundial de Clubes **da** FIFA de 2025" não acharam artigo: a busca de entidades casa só o começo do rótulo | Nome escrito pelo modelo tratado como nome exato | Sem artigo pela entidade, busca de texto da Wikipédia (`resolver.group_articles`, até `lista_artigos_max` resultados). Vale o primeiro artigo que ligue `filtro_min_fracao` dos itens |
| `operation_id` copiado errado ("de6b…" → "6de8…"): montagem recusada com "não há composição" | Identificador escrito de memória (C5) | Id que não existe na conversa vale como omitido; versão substituída continua recusada, e id de outra conversa não é lido |
| Depois da recusa, o modelo repropôs como `nomeada` e a conferência sumiu | A declaração do modelo contorna a guarda | No mesmo turno, proposta com itens em comum com um `conjunto` continua `conjunto` e herda o filtro |
| `file_id` copiado errado no marcador ("7dbf0f0f" → "7dbf0f60"): rodada extra, e a resposta virou "o botão está aí" | Identificador escrito de memória (C5) | Id inexistente quase igual (`[entrega] id_copiado_min_semelhanca`) ao de um arquivo do turno é trocado pelo certo, sem rodada |
| "Não consegui verificar se a lista está completa" e a mesma frase do código embaixo | P1 nas linhas sem fatos | As linhas da conferência ganharam fatos, com alternativas `a|b` |

- **Ao vivo, do container da VPS, com os filtros do reteste:**

  | Caso | Resultado | Tempo |
  | --- | --- | ---: |
  | 4 clubes; "Mundial de Clubes da FIFA de 2025" + "Brasil" | conferida, nada faltando | 2,7 s |
  | 3 clubes, mesmo filtro | pode faltar: Botafogo | 13,6 s |
  | 9 países; "países soberanos da América do Sul" | conferida, pode faltar: Venezuela, Suriname, Guiana | 7,9 s |
  | 12 países, mesmo filtro | prazo estourado uma vez (`wikimedia_timeout`); nas repetições, 429. Saiu "não conferida" nas duas situações | 19,0 s |

- **Suíte pelo `.venv`:** 6857 passando e as 2 falhas antigas.
- **Pendente:** novo reteste dos três blocos. A Wikimedia limitou o IP depois das medições do dia (D4).

### 10.4 Quarto reteste (30/11): a declaração do modelo é conferida

Sessões dd214155 (bandeiras), b92184d3 (clubes) e c9494043 (logos), com diário, `image_composition` e PNG conferidos. As três imagens saíram certas: 12/12, os 4 escudos oficiais e 5/5.

- **Bandeiras:** `lista=conjunto`, filtro "América do Sul", P30 12/12. O desfecho disse "Conferi a lista pela Wikipédia: nenhum item de América do Sul ficou de fora." Uma rodada foi perdida com `itens` vazio, e a mensagem da recusa agora diz que o servidor não monta a lista sozinho.
- **Logos:** sem contagem repetida e sem marcador errado.
- **Clubes:** o modelo declarou `lista=nomeada` para "todos os clubes brasileiros que jogaram o Mundial de Clubes de 2025", e a conferência não rodou. No reteste anterior, o mesmo pedido saiu como `conjunto`. A declaração do modelo variava, e nada a conferia.

Correção (`d8bbca0`):

- **`nomeada` conferida em código:** só vale se `nomeada_min_fracao` dos itens tem uma palavra própria nas últimas `nomeada_mensagens` mensagens do usuário. Palavra própria é a que nenhum outro item da lista tem, comparada pelo começo: "Sueca" ↔ "Suécia"; "Seleção" e "Clube", comuns a todos, não contam. Senão, a tool recusa (`lista_nao_nomeada`, `precisa_do_usuario=false`) e pede `conjunto` com filtro ou `livre`.
- **Medido nos pedidos reais:**
  - bloco A, as seleções: 4 de 5 ("Japonesa" ↔ "Japão" não casa), passa;
  - bloco F, os clubes: 0 de 4, recusa;
  - bloco D, os logos: 5 de 5, passa.
- **`livre`:** a resposta diz "Os itens foram escolhidos por mim; a lista não foi conferida." Declarar `livre` não esconde a falta de conferência.
- **Limite conhecido:** itens vindos de um anexo (planilha, lista colada como arquivo) não estão nas mensagens. O modelo teria de usar `livre`, e a resposta diria que a escolha foi dele.
- **Suíte pelo `.venv`:** 6857 passando na cópia, mais as falhas antigas.

## 11. Encerramento (30/11)

Plano concluído. Reteste final, com diário, `image_composition` e PNG conferidos:

| Bloco | Sessão | Resultado |
| --- | --- | --- |
| F, clubes | d798c3f0 | `lista=conjunto` direto; conferida pelo artigo do torneio (P17 = Brasil, 4/4, nada faltando); 4 escudos |
| A, seleções com aprovação | f9010054 | `nomeada` aceita; lista mostrada antes; "pode sim" montou 5/5; sem linha de conferência e sem contagem repetida |

- **Banco de produção:** 23 composições `complete`, todas com arquivo e sem faltante; a única `partial` com arquivo é parcial autorizada.
- **Tempo por turno** (16 turnos de composição das rodadas com a flag ligada, `Total (neo-core)` do diário): mediana 21,7 s, p95 49,3 s (com 16 amostras o p95 é o próprio máximo). Os turnos de montagem pesada ficam em 2 a 4 chamadas de tool, contra 46 e 233,6 s da linha de base de escudos.
- **Ativação (D6):** `enabled_users = []`, todas as contas.

Fica fora deste plano:

- recibo por item no ⓘ do desktop e do painel (D5);
- D4, contato no User-Agent da Wikimedia (a API limitou o IP nos dias de medição pesada);
- itens vindos de anexo caem em `livre` (§10.4);
- um conjunto grande demais para caber na composição não é conferido (§10.2);
- a frente de classe C1 a C9 (§9);
- a resposta às vezes diz que nada ficou de fora e a linha do código repete a informação, com a fonte.
