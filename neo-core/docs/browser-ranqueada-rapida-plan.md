# Busca ranqueada no navegador: 3 itens em ~30 s, sem laço e com prova do que está na tela

**Status:** especificação revisada em 29/11/2026. Primeira entrega de F0 implementada: cenas, gabaritos e régua. F0 em andamento. F1 implementada, com calibração E2E pendente. F5 publicada, com aceite E2E pendente após teste na Amazon. F2 e F4 em andamento. F3 e F6 pendentes. [Medidas e implementação](browser-ranqueada-rapida-implementacao.md). [Review R1–R6](browser-ranqueada-rapida-review.md).

**Base:** as revisões das sessões abaixo e as falhas registradas no Zion. Continua o
[resposta-final-rica-plan.md](resposta-final-rica-plan.md) e usa o conserto da
[cd34a86c](resposta-final-rica-revisao-cd34a86c.md), que já está no ar sem commit.

| Sessão | Job | Pedido | Fim | Tempo | Rodadas |
|---|---|---|---|---:|---:|
| cd34a86c | 193f37ff | KaBuM, 3 SSDs NVMe 1 TB | `failed` (3 itens provados) | 175 s | 38 |
| b18c1e05 | fe0248c3 | KaBuM, 3 SSDs NVMe 1 TB | PARE do Daniel, 0 itens | 121 s | 23 |
| 813e78d2 | 8dae054d | KaBuM, 3 DDR5 32 GB | `failed` (erro interno), 2 itens | 284 s | 56 |
| c7ead0e9 | b23717c4 | KaBuM, 3 SSDs NVMe 1 TB | `failed` (limite de ações), 0 itens | 443 s | 89 |
| c98eb40a | dc2dc873 | Amazon, 3 SSDs NVMe 1 TB | `failed` (4 recusas), 0 itens | 161 s | 24 |

Revisões: [b18c1e05](browser-revisao-b18c1e05.md), [c98eb40a](browser-revisao-c98eb40a.md),
[cd34a86c](resposta-final-rica-revisao-cd34a86c.md). A revisão das duas sessões de 29/11 à
tarde (813e78d2, c7ead0e9) está no Zion (checkpoints da `ses_20261129_3ntw`).

---

## 1. Meta

Metas de implementação para buscas de três itens: até 6 rodadas na KaBuM e até 8 na Amazon. O livro só encerra como `complete` quando os campos e a cobertura exigidos estão comprovados.

O custo de uma rodada foi medido nos 5 diários (mediana do intervalo entre rodadas):

| Parte | Mediana |
|---|---:|
| Rodada inteira | 4,4–5,0 s |
| Modelo (`deepseek-v4.1-flash`) | 2,6 s (p90 4,2–7,0 s) |
| Ação no navegador | 0,6 s |
| Visão na página nova (G7) | ~1 s |

O percurso de referência usa quatro decisões quando há três candidatos inequívocos. O agente abre a busca, aplica a ordenação, descarta acessórios em lote e chama `ler_paginas`. Uma quinta decisão pode completar campos por `note` em lote.

**30 s na KaBuM e 45 s na Amazon são metas experimentais para a mediana do pedido até a entrega visível.** Comparar base e versão nova na mesma cena, modelo e superfície. Medir fila, execução, redação e latência total. No lote, cronometrar abertura, carregamento, leitura e fechamento de cada candidato. Separar cache frio de quente e registrar tamanho da amostra, p50, p90, resultados completos e parciais por grupo. Registrar falhas na mesma amostra. A previsão de rodadas e o tempo medido têm aceites separados.

---|---|---|---:|
| 1 | `navigate` para a busca | modelo | ~4,7 s |
| 2 | `select` "Preço crescente" | modelo | ~4,7 s |
| — | censo da lista ordenada e preços da lista no livro | código | 0 |
| 3 | `descartar {"chaves": [...]}` dos acessórios do topo | modelo | ~4,7 s |
| 4 | `ler_paginas {"chaves": [3 candidatos]}` (§F3) | modelo decide; código abre, lê e fecha | ~4,7 s + ~4 s |
| — | pré-registro de nome, preço Pix e imagem; esgotado vira descarte | código | 0 |
| — | contrato cumprido encerra o job | código | 0 |
| (5) | `note` em lote, só se o pré-registro ficar ambíguo | modelo | ~4,7 s |

São **4 rodadas, ~23 s**, ou 5 rodadas e ~28 s quando o modelo precisa anotar. A redação da
entrega roda fora do job e leva ~3 s.

---

## 2. Decisões fechadas

| # | Decisão | Origem |
|---|---|---|
| D1 | **Preço Pix é o valor que a página atribui ao Pix.** Os sites costumam destacar o Pix porque é o menor: "R$ X no Pix", "por R$ X no Pix com Y% de desconto", "R$ X à vista no Pix". Com o cartão como preço principal, vale o "por R$ X no Pix" logo abaixo. **O código não calcula desconto.** "5% off no Pix" sem valor não é preço Pix: o item fica sem preço Pix e a lacuna diz isso. | Daniel, 29/11 |
| D2 | **Estoque não é campo de contrato.** Produto esgotado se vê na página ("Esgotado", "Indisponível", "Avise-me"); quem estiver lá registra como descarte `esgotado`. | Daniel, 29/11 |
| D3 | **Restrição é só critério do item.** Instrução ("não comprar", "somente leitura", "conferir na página"), nome da loja e disponibilidade saem das `restricoes` no código. | corpus §F5 |
| D4 | **Com contrato, avançar é o livro crescer.** Nota do caderno não compra passo nem zera o freio. | revisões b18, 813e |
| D5 | **Contrato cumprido encerra o job.** O código não espera o modelo dizer `done`. | cd34a86c |
| D6 | **Nenhuma regra por site, por nome de tool ou por palavra do pedido.** O mecanismo fica no código, e o caso que falhou vira teste. | regra permanente |

---

## 3. Defeito → onde → onde mais morde

| Falha | Defeito | Onde está | Sessões onde mordeu |
|---|---|---|---|
| `fai_20261129_99x6` | Nota do caderno conta como produção: compra passo e zera `_sem_ganho`; a guarda de giro só vale com o caderno vazio | `driver._contabilizar_producao`, `_teto_de_passos`, `_sem_ganho`, `_motivo_para_parar` | b18 (teto 25→39), 813e (40→69), c7ea (25→58) |
| `fai_20261129_bmrk` | Vai e volta entre duas URLs, sem detecção | `driver` (guardas só pegam repetição consecutiva e mesma tela) | b18 (6), 813e (34 rodadas), c7ea (15) |
| `fai_20261129_ici8` | Acessórios no topo da lista ordenada: o agente abandona a lista e inventa URL de filtro | decisão do modelo, sem saída dada pelo código | b18, 813e, c7ea |
| `fai_20261129_y6av` | Freio de recusas contornado por releitura intercalada; releitura igual conta como passo bom | `driver` (4 falhas seguidas), `adapter.read` | c7ea (16 releituras), c98e (5 com o mesmo ID) |
| `fai_20261129_q95j` | Leitor de evidência gasta o orçamento em menus e URLs antes do produto; busca por termo devolve prova genérica | `reader.js` `__neoReadEvidence`, `browser_local.rs` `js_buscar`/`ler_abas` | c98e (nome e preço fora da prova) |
| `fai_20261129_aduu` | Nota sem chave na página do produto é recusada | `livro.observe` (o `server.py` já preenche; o local não) | c7ea (6), c98e (2 ausentes e 1 URL abreviada) |
| `fai_20261129_xkq5` | Descarte em lote: o motivo exige o texto exato de UMA restrição; candidato de lista anterior não pode ser descartado | `livro.discard`/`discard_many` | b18 (2), 813e (2), c7ea (7) |
| `fai_20261129_96sk` | Campo `estoque` sem prova literal; o cérebro pôs no contrato sem o usuário pedir | `contrato.parse_contract`, `evidencia.prove` | c7ea (entrega vazia) |
| `fai_20261129_xagu` | "R$ X com N% de desconto no Pix" aceito como Pix = X; centavos colados no número seguinte (`949,90 5%` → `949,905%`) | `evidencia.prove` (CASH por proximidade), `normalize` | c98e (risco medido) |
| `fai_20261129_g7u4` | Headless reinicia por RAM e reaproveita o número das abas; fechar a última aba viva derruba o job | `headless.rs` (`next_tab_id: 1` por instância), `driver._destino_depois_de` | 813e (queda) |

Cada linha tem uma situação de outro site ou pedido. Nenhuma correção abaixo vale só para a
KaBuM.

---

## 4. Fases

Ordem: **F0 → F1 → F5 → F2 → F4 → F3**, com o **F6** em paralelo (é Rust). Cada fase é
publicada sozinha, com régua antes e depois (§5).

### F0. Cenas e régua (base de tudo)

**Cenas DOM S1–S3**, servidas por `scripts/serve_delivery_fixture.py`, que já existe, e conferidas pelo
`scripts/check_delivery_reader.py` no Chromium:

| Cena | Conteúdo | Mede |
|---|---|---|
| S1 lista mista | 3 patrocinados fora de ordem; 6 acessórios orgânicos baratos; 5 SSDs válidos depois; "R$ X no PIX" em cada cartão; controle de ordenação; link para categoria vazia | descarte em lote, ausência de vai e volta, censo ordenado |
| S2 páginas de item | (a) "R$ 1.118,89 à vista no PIX" colado por `​`; (b) cartão principal "R$ 1.299,00 em 10x" + "por R$ 1.169,10 no Pix (10% de desconto)"; (c) "R$ 949,90" + "5% off à vista no Pix", sem valor; (d) "Esgotado" + "Avise-me"; (e) preço riscado + vigente; (f) vitrine de relacionados com preços | pré-registro, D1, D2, riscado, dono do preço |
| S3 página pesada | 9 KB de menu com URLs de 300 caracteres antes do produto; URL do item com query; título só no `h1` | leitor (F4), chave pela leitura |
| S4 aba reiniciada | teste de unidade no Rust: reinício do headless com abas abertas | F6 |

**Primeira entrega de F0.** Ampliar as cenas existentes e declarar resultados esperados independentes do modelo e do validador. Usar esta matriz também para aceitar as fases correspondentes.

| Review | Entrada de teste | Resultado esperado |
|---|---|---|
| R1 | Instrução isolada e restrições mistas de capacidade, compatibilidade e exclusão | F5 preserva cada critério e sua polaridade |
| R2 | Valor final e rótulo em elementos irmãos, desconto já aplicado, percentual só anunciado e preços de vendedores distintos | Só o valor explicitamente atribuído ao Pix da mesma oferta é aceito |
| R3 | S3 com preço principal só em `aside`, menu de URLs longas e vitrine mais barata | Região da oferta contém título, pagamento e imagem com origem verificável |
| R4 | Lote com primeiro candidato ambíguo e outro válido, abas fechadas/reutilizadas e prova expirada | Recuperar o primeiro ou registrar a lacuna, preservando os campos aceitos do outro |
| R5 | S1 com patrocinado que reaparece organicamente, variante com página seguinte e percurso válido longo antes da próxima prova | Ler mais cartões, conservar identidade e chegar ao resultado esperado sem parada prematura |
| R6 | Mesmas cenas com gabarito de campos, lacunas, ordem e descarte | Medir acerto, rodadas e latência conforme §1 |

**Validação em três níveis.** Guardar recortes mínimos desidentificados dos cinco diários em `tests/replay/`. Criar `scripts/regua_ranqueada.py` para contar decisões, ações executadas, recusas, revisitas, ganho e tempo até o primeiro item comprovado. Registrar dados ausentes como desconhecidos. O replay identifica a primeira intervenção da guarda. Depois dessa decisão, a trajetória depende da resposta seguinte do modelo. Exercitar S1–S3 com o DOM e o leitor real no Chromium. Exercitar S4 no Rust. Usar novas sessões E2E para medir resultado final, rodadas e tempo.

**Aceite de F0.** Reproduzir as cinco linhas da tabela inicial com os contadores discriminados. Cada cena tem entrada reproduzível e gabarito. Registrar a falha observada na base e os controles positivos que já passam. Em `neo-core`, usar `.venv/bin/python scripts/serve_delivery_fixture.py --port 8765` e `.venv/bin/python scripts/check_delivery_reader.py --cdp-url <ws-do-Chromium>`.

### F1. Avanço medido pelo livro (`99x6`, `y6av`, D4, D5)

1. Em `DeliverySession`, manter por job os ganhos já vistos por candidato/oferta, campo, valor, fonte, descarte justificado e extensão da cobertura. Contabilizar a primeira prova ou melhoria efetiva uma vez por rodada. Mudança de timestamp, releitura idêntica e oscilação A→B→A da cobertura não compram passos. Continuar recalculando a cobertura atual para a entrega.
2. Usar esse avanço em `_contabilizar_producao` para a busca ranqueada. Manter a contagem própria de formulários, downloads e tarefas livres.
3. Contar rodadas sem avanço desde o início do job. Calibrar `[entrega] rodadas_sem_avanco_max` (proposta inicial 6) contra laços históricos e o percurso válido longo da F0. Se o limite interromper paginação ou seleção legítima de filtros, ajustar antes de ativar. Ao parar, registrar `sem_avanco`, o resultado do livro e a pendência.

4. A guarda de giro (`_motivo_para_parar`, `repetidas >= _CICLO_TELA_MAX`) troca a condição
   `not self.notes` por "o livro não avançou desde a 1ª visita a esta tela".
5. **Releitura idêntica:** `adapter.read` devolve o mesmo `reading_id` de uma leitura já
   vista. O `ler_abas`/`extract` que só devolve IDs já vistos responde: "mesma leitura de
   antes (ID X): nada novo nesta região; mude de região, de ferramenta ou de candidato". A
   rodada conta como sem avanço.
6. **D5:** depois de qualquer `note`, `descartar` ou leitura que zere `gaps(ledger)`, o laço
   chama `_encerrar_se_cumprido("contrato cumprido")` na hora, sem nova chamada ao modelo.
7. O freio de 4 recusas seguidas continua valendo como está.

Arquivos: `core/browser_local/driver.py`, `core/entrega/adapter.py`, `shared/ajustes.py`
(primeiro), depois `config/neo.toml`.

Aceite:
- no replay de 813e e c7ea, localizar a rodada e a causa da primeira intervenção. Na cd34a86c, testar o estado do livro no passo 22 contra D5;
- em E2E, conferir o percurso válido longo e a parada por repetição sem ganho. Testar a oscilação A→B→A e executar a suíte existente.

### F5. Contrato, descarte e preço Pix (`96sk`, `xkq5`, `xagu`, D1–D3)

Implementar F5 sobre as leituras já disponíveis e validar a integração por bloco de oferta novamente após F4.

**Contrato** (`contrato.parse_contract`), regra medida nos 27 contratos de produção dos
últimos 10 dias:
- `estoque` e `disponibilidade` saem de `campos` e viram uma nota do contrato ("estoque não é
  campo; esgotado sai por descarte"). `estoque` deixa de existir em `allowed`.
- Na normalização de entrada, remover apenas instruções operacionais inteiras reconhecidas, disponibilidade isolada ou o nome isolado da loja já representada em `onde`. Comparar a frase completa após normalizar acentos e espaços. Conservar a instrução operacional na tarefa. Fazer a transformação antes da validação estrita e cobrir contratos já salvos.
- Preservar integralmente frases mistas ou desconhecidas. Cobrir “somente leitura de 7000 MB/s”, “verificar compatibilidade com AM5” e “não comprar SSD SATA”. A exclusão de SATA precisa sobreviver até a seleção. A instrução isolada “não comprar” continua valendo durante a execução. Conferir o resultado contra os 27 contratos históricos e esses três casos novos.

**Descarte** (`livro.discard`, `discard_many`):
- O motivo `fora_do_criterio:<texto>` vale se `<texto>` contém ao menos uma restrição
  (comparação sem espaço e sem acento, `evidencia.contains`). Valem `SSD NVMe 1 TB` e
  `não é SSD NVMe de 1 TB (acessório…)`, que apareceram em b18, 813e e c7ea.
- O erro lista os motivos válidos: "use `esgotado` ou `fora_do_criterio:` + uma de: SSD NVMe; 1 TB".
- Candidato que não está na leitura atual usa a prova guardada da lista
  (`Candidate.prices`, `source="lista"`, trecho do próprio link). O descarte fica com a
  origem daquela leitura.

**Esgotado (D2):** na página do item, texto do próprio item com
`\b(esgotad[oa]|indisponivel|sem estoque|avise-me)\b`, sem negação (a regex do
`discard` atual), vira **descarte `esgotado` feito pelo código**, com o trecho como prova e
aviso no recibo. Vitrine de relacionados não conta, porque o dono é outro link.

**Preço Pix (D1)**, em `evidencia.prove` e `normalize`:
- Preservar no contrato o meio de pagamento solicitado. Para um pedido Pix, boleto sozinho não comprova o campo. Conservar o significado de à vista genérico nos contratos anteriores.
- Validar valor final e rótulo dentro do bloco da mesma oferta, permitindo quebras de apresentação entre elementos irmãos. Aceitar “por R$ 90,00, com 10% de desconto já aplicado, no Pix”. Em “R$ 949,90” seguido apenas do anúncio “5% off no Pix”, falta o valor atribuído ao meio de pagamento. Manter separados preço riscado, parcelas e ofertas distintas. Na ambiguidade, registrar a lacuna.
- Preservar os centavos de dígitos renderizados em partes sem juntar o percentual seguinte. Cobrir `1 . 1 1 8 , 8 9` e `949,90 5%`. Em `tests/test_delivery_v31.py`, separar o teste de caracteres invisíveis do teste de significado do desconto. A recusa precisa decorrer do vínculo com Pix.

- Página só com percentual (cena S2c): o preço fica sem prova Pix, e a lacuna para o
  usuário diz "a página anuncia 5% off no Pix sem mostrar o valor".

Arquivos: `core/entrega/contrato.py`, `livro.py`, `evidencia.py`, `redacao.py` (frase da
lacuna) e `core/jobs/dispatcher.py`, se a frase do contrato mudar.

Aceite:
- S2a, S2b e S2e passam e S2c fica parcial com a lacuna certa;
- na réplica da c7ea, Kingston e WD fecham sem estoque;
- os 3 motivos reais de descarte passam;
- o motivo inventado `fora_do_criterio:barato demais` continua recusado.

### F2. Saída do laço de navegação (`bmrk`, `ici8`)

1. **Registro de destinos** no driver: URL canônica (`evidencia.canonical`, query
   ordenada) → visitas, rodada de cada uma, se o livro avançou depois e o que a página deu
   (candidatos novos, "lista vazia", "lista sem candidato do critério").
2. **Revisita sem avanço é recusada:** `navigate` para um destino com
   `revisitas_sem_avanco_max = 2` visitas e sem avanço desde a última é recusado **antes de
   tocar na página**. A resposta traz:
   - o que cada visita deu, por exemplo "categoria filtrada: 0 produtos (rodadas 3, 5, 9)";
   - as saídas concretas desta tarefa:
     - os N candidatos ainda abertos da lista ordenada já lida, com chave curta;
     - `descartar {"chaves": [...]}` para os acessórios;
     - os controles de filtro e ordenação vistos na página, com `ref`;
     - ler mais da lista ordenada (`extract {"de": …}`).
3. **Lista ordenada com acessórios no topo** é tratada como lista boa. O livro já sabe que a
   lista está ordenada (`coverage.ordered`). Enquanto houver candidatos não abertos nela, a
   recusa da revisita e a pendência agrupada dizem "a lista ordenada já tem os candidatos:
   descarte os que não atendem e abra os primeiros que atendem".
   Assim que a ordenação estiver selecionada, percorrer os cartões orgânicos restantes da página 1 por leitura adicional ou rolagem. Se faltarem candidatos, seguir a paginação observada. Registrar o alcance efetivo. O estado do seletor sozinho não comprova a ordem por preço Pix nem a cobertura do catálogo.
4. **Patrocinados** ficam fora do censo da ordem e da lista `lista_sem_pagina` do estado,
   como o `__neoReadCatalog` e o `list_read` já fazem. O item continua aceito se também
   aparecer como orgânico.

Arquivos: `core/browser_local/driver.py`, `core/entrega/adapter.py` (estado e pendência) e
`config/neo.toml`.

Aceite:
- na cena S1 não há revisita;
- na réplica do 813e, a 3ª ida à categoria vazia é recusada com a saída;
- no prefixo histórico da b18, identificar o primeiro destino repetido que a guarda recusaria;
- uma tarefa que precisa voltar à lista depois de abrir itens (lista → item → lista) não é
  recusada, porque o livro avançou entre as visitas.

#### F2.1. Retomar a lista após verificar um painel de pagamento

Incidente `fai_20261129_uf8u`, sessão `4d718050-9229-4cbb-8751-2c9281f059c5`.
A busca tinha candidatos ainda por abrir. A proteção do painel vetou o botão
de fechar e o freio da mesma tela encerrou o job. A recuperação existente
procura abas com páginas de produto já lidas. A lista de origem precisa de um
caminho de retomada próprio. As medidas e os controles estão no
[registro da implementação](browser-ranqueada-rapida-implementacao.md#29112026--evidência-da-retomada-da-lista-após-o-painel).

1. **Recuperar a lista (F2).** Antes da parada local por tela repetida, tentar
   a recuperação de produto já lido. Se ela não encontrar trabalho, usar a aba
   de origem registrada em `Aba.aberta_por` e a lista do livro. Validar que a
   aba ainda está viva, que a URL canônica ainda corresponde à lista e que
   há candidato ainda não aberto. Reutilizar a seleção de rotas do catálogo
   e as validações de domínio, destino e capacidade de abas. Atualizar o
   inventário da lista antes de usar refs. Preservar a ordem do catálogo
   observado e deduplicar o destino entre retomadas. Se a lista mudou ou o
   próximo destino não está disponível, a tentativa limitada termina com a
   pendência existente. Com o teto de abas cheio, só liberar uma aba criada
   pelo job depois de preservar suas provas e verificar que ela não tem
   outra pendência recuperável. Confirmar o fechamento antes de contar a
   vaga. A aba inicial e as abas do usuário continuam protegidas.
2. **Usar prova da região correta (F4/F5).** Reaproveitar a lacuna Pix já
   existente no livro e distinguir o anúncio percentual da verificação
   concluída. A caixa de compra pode anunciar um desconto enquanto um painel
   separado mostra o total. Ler a região do painel pelo ref quando o texto
   da oferta não a contém. Vincular a observação ao candidato, à oferta, à
   região e à leitura. Só registrar o campo como sem confirmação depois da
   leitura suficiente das regiões de preço e pagamento disponíveis. Se a
   leitura estiver cortada, se o vínculo for incerto ou se houver mais de um
   valor plausível, manter a pendência correspondente e admitir uma leitura
   adicional quando houver outra região identificada. Prova nova, inequívoca
   e da mesma oferta pode resolver a lacuna. O candidato continua no livro
   com os campos aceitos e a lacuna continua visível quando afeta o ranking.
3. **Consumir o painel uma vez.** Em busca ranqueada, a guarda identifica a
   tentativa de saída com `_fecharia_painel` e consulta o estado de verificação
   antes de vetá-la.
   Um painel com evidência útil ainda por registrar mantém a proteção.
   Um painel já verificado e sem prova adicional pode ser fechado ou deixado
   inativo ao voltar à lista. A condição depende da identidade da aba, da
   oferta e da leitura. Trocar de aba, mudar ref ou repetir nota não compra
   uma nova tentativa. Aplicar a mesma decisão ao botão de fechar e ao
   Escape. Com vários painéis ou alvo incerto, manter a proteção. A guarda
   de formulários e downloads continua ativa.
4. **Aplicar os limites e registrar o desfecho.** A retomada é uma ação
   contabilizada no orçamento existente. O limite global, PARE e bloqueios
   de acesso têm precedência. A abertura do painel, a troca de aba e a
   repetição de leitura não renovam orçamento. Registrar no diário qual
   região foi verificada, por que o campo ficou pendente, qual rota foi
   retomada e quantos candidatos inéditos foram examinados. Diferenciar
   falta de prova, leitura incompleta e falta de rota ao compor o resultado
   parcial. Se faltarem três resultados comprovados ou cobertura para
   declarar os três mais baratos, deixar isso explícito.

**Ordem de integração.** Primeiro conectar a retomada da lista ao freio e
validar os controles de navegação. Depois propagar a leitura completa da
região ao adaptador e usar esse estado na proteção do painel. Integrar a
mesma transição à leitura em lote da F3 quando ela estiver disponível.
Arquivos centrais: `core/browser_local/driver.py`, `core/entrega/adapter.py`
e `core/entrega/livro.py`. Usar `reader.js` e o canal de leitura por ref do
desktop para validar origem e truncamento. Alterar o canal se o teste de
integração confirmar que esses metadados se perdem no caminho.

**Aceite antes de publicar.**

| Cena | Resultado exigido |
|---|---|
| Painel genérico, lista com produto inédito | A lacuna Pix e nome, link e imagem do primeiro produto são preservados. A lista é retomada uma vez e o preço Pix explícito do segundo é confirmado. O resultado fica parcial se o primeiro ainda puder afetar a ordem. |
| Preço Pix só no painel da oferta | A leitura pelo ref comprova o valor. A proteção impede fechar antes de registrar a prova. |
| Painel cortado ou preço de outro vendedor | O resultado preserva a incerteza. Nenhum valor sem vínculo entra no ranking. |
| Lista sem rota, URL mudou, destino bloqueado ou teto global atingido | A execução termina de forma limitada, com a pendência e as provas já aceitas. |
| Teto de abas e cancelamento | O teto é respeitado. PARE encerra antes de abrir outro candidato. |

Executar primeiro `tests/test_ranked_payment_panel.py` com `--runxfail` na
versão de correção. Remover a marca de falha esperada quando o caso passar.
Completar as cenas de truncamento, vendedor, lista alterada e teto de abas
com integração de leitor e driver. Repetir os controles de Pix, painel,
recuperação e freio, e então a suíte do core. Para o aceite em loja real,
usar os prompts Amazon e KaBuM do §6 e medir da solicitação à notificação
separadamente da duração do job. Registrar candidatos distintos examinados,
provas aceitas, recusas ao sair do painel e razão da parada. A sessão nova
confirma o percurso em loja real. A réplica controlada confirma o resultado
esperado mesmo se o catálogo real mudar.

### F4. Prova do que está na tela (`q95j`, `aduu`)

1. **Leitor** (`core/entrega/reader.js`, `__neoReadEvidence`):
   - dar prioridade ao título e à caixa de compra vinculada ao item e à oferta selecionada, inclusive quando a caixa é um `aside` ou `[role=complementary]`. Manter o censo da grade separado. Registrar origem por bloco e conservar a ambiguidade se faltar vínculo com a oferta;
   - limitar texto útil compactado e bytes de transporte separadamente. Reservar espaço para a região solicitada, emitir segmentos com marcadores íntegros e indicar região e truncamento. Aplicar o mesmo contrato no adaptador que envia a leitura ao modelo;

   - devolve `evidence_title` (texto do `h1` ou de `[itemprop=name]`) para o pré-registro (F3).
2. **Busca por termo** (`js_buscar` em `browser_local.rs` e `ler_abas` com `busca`):
   devolve a evidência **da região encontrada**, o bloco ancestral do termo com o dono dos
   links, com `reading_id` próprio (`region="busca:<termo>"`). Sem isso, buscar "Pix" acha o
   texto e anexa a prova dos menus.
3. **Chave pela leitura.** Resolver o `reading_id` e usar a URL real com parâmetros de oferta quando a página identifica positivamente o candidato, por exemplo pela navegação conhecida ao item e pelo bloco de oferta correspondente. Alinhar local e servidor. Lista, página desconhecida ou redirecionamento ambíguo exigem alvo explícito e verificável. Ausência de censo, sozinha, é inconclusiva.

4. Distribuição do leitor:
   - desktop: `include_str!`, com rebuild e reinício do `tauri dev`;
   - extensão: `neo-browser-local/scripts/gerar-mapa.py` e reload **manual**;
   - servidor: `server.py`, com restart do `neo-browser-agent`.

   O teste `test_mapa_da_extensao_esta_em_dia_com_o_rust` precisa passar.

Aceite:
- S3: nome, preço e imagem dentro da evidência com 9 KB de menu antes;
- no DOM que reproduz a c98e, a busca por Pix retorna o bloco de pagamento com origem própria. O título e a imagem ficam comprovados. Na S2c, recuperar o valor principal e o anúncio de desconto, mantendo o preço Pix pendente;
- a nota sem chave numa página de item passa;
- numa lista, a nota sem chave é recusada com a explicação.

### F3. Rota rápida (meta de tempo)

Depende do F1 (D5), do F5 (Pix e esgotado) e do F4 (leitor com título).

1. **`ler_paginas {"chaves": [...]}`**, ação nova no driver, até
   `[entrega] ler_paginas_max = 5`. Para cada chave, em sequência e respeitando o teto de
   abas do headless (`_MAX_ABAS_HEADLESS = 3`, lista + 2): abre em segundo plano, espera
   carregar, lê com o leitor de evidência, registra a leitura no livro e **fecha a aba**. Respeitar PARE entre itens e durante a espera, fechar a aba temporária em caso de erro e devolver o progresso por candidato. É
   uma rodada do modelo para N itens. Fechar depois de ler também tira a pressão de RAM que
   reiniciou o headless no 813e.
2. **Pré-registro pelo código**, `[entrega] pre_registro_modo = "sombra"`, depois `"ligado"`.
   Para cada leitura de item:
   - nome = `evidence_title` presente no texto do próprio item;
   - preço = o único valor final atribuído ao meio de pagamento solicitado (D1) que é do item, não riscado e não
     parcelado;
   - imagem = a imagem principal da oferta, com dono comprovado. Havendo apenas logo, banner ou atribuição ambígua, deixar o campo pendente;
   - esgotado vira descarte (F5).

   Só registra o que for **inequívoco**: dois valores Pix diferentes, nenhum, ou nome
   ausente, e o campo fica para o modelo. Em `sombra`, só anota no diário o que registraria,
   para comparar com o gabarito de F0. Ativar depois de comprovar os campos inequívocos esperados e zero aceitações indevidas nas cenas, incluindo negativos de oferta, Pix e imagem. Usar também as notas históricas aceitas para verificar regressão.
3. **Recibo e recuperação por item.** `ler_paginas` retorna chave real, `reading_id`, região, campos aceitos, pendências e motivo para cada candidato. Antes de fechar a aba, guardar a prova imutável no escopo do job e do lote até consumo ou expiração. Reutilizar a aba preserva o vínculo da leitura anterior com o candidato original.
   `note {"itens":[{"chave":"…","reading_id":"…","campos":{…}}]}` valida cada origem individualmente. Uma falha mantém os campos aceitos dos demais. Reenviar a mesma prova é idempotente. Para leitura expirada ou campo ambíguo, permitir reabrir o candidato pela pendência e ler a região necessária, respeitando o teto de abas e o freio de revisitas sem ganho.

4. **Orientação no `INSTRUCTIONS`** do adapter: "na lista ordenada, descarte em lote e use
   `ler_paginas` com os candidatos que atendem; não abra aba por aba". O código garante o
   resto: sem pré-registro ambíguo, o contrato fecha sozinho (D5).

Arquivos: `core/browser_local/driver.py` (ação, `ACTIONS`, validação), `adapter.py`,
`livro.py` (pré-registro), `shared/ajustes.py`, `config/neo.toml`, e a ação de leitura no
desktop, se `ler_abas` não servir para isso sem `trocar_aba`.

Aceite:
- E2E com três candidatos comprováveis em S1 + S2 termina `complete` em **≤ 6 rodadas**. Na variante ambígua, recuperar o primeiro item após o fechamento ou declarar a lacuna, preservando os demais;
- na réplica da cd34a86c, o pré-registro em sombra concorda com as 3 notas aceitas;
- o pré-registro só liga depois da medida.

### F6. Abas estáveis no headless (`g7u4`), em paralelo

1. `headless.rs`: `next_tab_id` vira um contador **global** (`static AtomicI64`) que não volta
   a 1 no reinício. Uma aba nova nunca recebe o número de uma que morreu.
2. Driver: depois do reinício, as abas antigas aparecem como mortas no `_conferir_abas` (isso
   já existe). Se não sobrar aba viva, o driver reabre a URL da aba A, ou encerra com o
   desfecho do livro. **Nunca** tira snapshot de aba inexistente.
3. `fechar_aba` da última aba viva é recusado ("é a única aba; use `navigate`").
4. RAM: medir o pico com 3 abas da KaBuM. Com o `ler_paginas` (F3) as abas de item fecham
   depois de lidas, e o teto de 1500 MB só muda se a medida pedir.

Exige `cargo test --lib` (receita em `neo-dev-em-copia-no-scratchpad`) e **reinício do
`tauri dev`**. Nunca `tauri build`.

Aceite:
- S4: o reinício com 3 abas não repete número e o driver segue ou encerra com desfecho;
- em teste de integração, induzir o reinício observado em 813e e verificar a próxima ação do driver em uma aba válida ou a entrega do resultado parcial.

---

## 5. Como publicar cada fase

1. Cópia `dev` + `base` no scratchpad (rsync, sem `.venv`, `logs`, `.git`); testes na
   cópia, com `PYTHONPATH` apontando para a cópia em scripts avulsos.
2. Rodar as mesmas cenas na base e na versão nova. Registrar a falha reproduzida, a mudança esperada e os controles positivos que passam nas duas versões.
3. Régua antes e depois sobre os 5 diários. O número vai para a seção da fase no doc de
   implementação.
4. `cmp` da `base` × repositório; sem job rodando (`agent_job` running/queued); cópia num
   comando só; `ajustes.py` antes do `neo.toml`.
5. Suíte inteira no repositório; import no container; restart do `neo-browser-agent` quando
   `core/entrega` mudar; `tauri dev` quando o Rust ou o `reader.js` mudar; reload da
   extensão quando o mapa mudar.
6. E2E (§6) com o id da sessão; diário conferido com a régua.

Documentar por fase o ajuste de rollback ou a versão anterior a restaurar. Mudanças no leitor, na validação e no Rust exigem repetir o teste de compatibilidade ao restaurar o componente.

| Fase | Ajuste de rollback |
|---|---|
| F1 | `rodadas_sem_avanco_max = 0` desliga |
| F2 | `revisitas_sem_avanco_max = 0` desliga |
| F2.1 | Restaurar a versão anterior do driver e dos componentes de prova alterados na fase |
| F3 | `pre_registro_modo = "off"`; `ler_paginas` sai do `ACTIONS` |
| F5 | `limpar_restricoes = false` desliga a limpeza |

---

## 6. E2E (prompts com menos de 240 caracteres)

```
Usando meu navegador local, na KaBuM procure os 3 SSDs NVMe de 1 TB mais baratos. Confira preço PIX, link e miniatura na página de cada produto. Não compre.
```
```
Usando meu navegador local, na KaBuM procure as 3 memórias DDR5 de 32 GB mais baratas. Confira preço PIX, link e miniatura na página de cada produto. Não compre.
```
```
Usando meu navegador local, na Amazon Brasil procure os 3 SSDs NVMe de 1 TB mais baratos. Confira o preço Pix, link e miniatura na página de cada produto. Não compre.
```

| Prompt | Esperado depois de F1+F5+F2 | Esperado depois de F3+F4 |
|---|---|---|
| KaBuM SSD | `completed`; ≤ 12 rodadas; nenhuma revisita | `complete`; ≤ 6 rodadas; ~30 s |
| KaBuM DDR5 | sem vai e volta; ≤ 15 rodadas; parcial honesto, se for o caso | ≤ 8 rodadas |
| Amazon | sem laço de recusa; lacunas certas | nome e imagem provados, preço Pix explícito ou lacuna justificada, ≤ 8 rodadas |

Não medem: catálogo além da 1ª página (a cobertura continua "limitada aos itens lidos" sem
censo ordenado com corte), site com antibot e qualidade do modelo em lojas sem cena.

---

## 7. Fora do escopo

- Calcular o preço Pix a partir de percentual (D1).
- Aumentar tetos de passos, abas ou RAM para mascarar laço.
- Regra por site (KaBuM, Amazon) em código ou prompt.
- Trocar o modelo do agente. É outra variável; medir depois, com a régua.
- Commit e push: só com autorização do Daniel (repositório público).
