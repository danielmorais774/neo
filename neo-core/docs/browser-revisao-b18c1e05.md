# Revisão da sessão b18c1e05: listagem mista, filtros e repetição

Análise em 29/11/2026. Job `fe0248c3-4d72-4e26-84e7-57bad6c4b98b`.
Escopo: diagnóstico, sem alteração do executor.

## Evidência consultada

- Log integral da sessão na VPS: `/app/logs/session-b18c1e05-1420-4d5e-b259-76f85cfdbb79.md`.
- Diário integral: `/app/logs/browser_local/fe0248c3-4d72-4e26-84e7-57bad6c4b98b/trace.md`.
- Print real `03-G7.jpg`, conferido visualmente, e imagens fornecidas pelo usuário.
- Cópias locais temporárias: `/private/tmp/neo-b18c1e05-session.md`, `/private/tmp/neo-fe0248c3-trace.md`, `/private/tmp/neo-fe0248c3-03.jpg`.
- Código atual: `core/browser_local/driver.py`, `core/entrega/reader.js`, `core/entrega/livro.py`.

O diário mostra o texto da página recebido pelo modelo e suas decisões, mas não
serializa todo o estado interno do catálogo. A existência do filtro de publicidade
no código atual não prova que cada cartão foi excluído corretamente nesta execução.

## Resultado e contagem

Estado final `stopped`: o usuário apertou PARE. Duração registrada: 121,1 s.
O diário tem 23 decisões; a decisão 23 não executou a navegação após a parada.
Foram executadas 22 ações:

| Ação | Quantidade |
| --- | ---: |
| navigate | 13 |
| click | 6 |
| descartar | 2 |
| select | 1 |

Não houve abertura de página de produto, `extract`, rolagem ou produto conferido.
Os 60 registros do trecho colado são eventos de interface, não 60 ações do agente.
No recorte colado, passos 12–22: 11 ações executadas; passo 23: decisão interrompida.

Há um piso conservador de **8/22 ações desperdiçadas (36,4%)**:

- Seis navegações repetem URLs já visitadas sem mudar parâmetros nem estratégia:
  passos 16, 17, 18, 19, 20 e 21. São dois retornos à categoria filtrada já vazia,
  um retorno à categoria sem filtro já vazia e três retornos à mesma busca.
- Dois descartes falham: passos 4 e 5, por motivo inválido.

Essa contagem não classifica automaticamente todos os primeiros testes de filtro
como desperdício. Após a ordenação, os **20 passos executados de 3 a 22** não
produziram nenhuma conferência de produto. É uma medida de estagnação, não uma
afirmação de que cada um desses 20 passos seria dispensável.

## Sequência causal

1. Passo 2: `select` em “Preço crescente” funciona. No passo 3, URL contém
   `sort=price` e o print mostra a opção selecionada. Não houve dificuldade
   persistente para ordenar; houve dificuldade para interpretar a lista ordenada.
2. Passo 3: o texto e o raciocínio já identificam SSDs patrocinados. O modelo
   anota três preços de anúncios e decide filtrar capacidade, em vez de percorrer
   os resultados orgânicos e separar acessórios de SSDs.
3. Passos 4–5: tenta descartar acessórios usando
   `fora_do_criterio:SSD NVMe 1 TB`. O contrato tem restrições separadas
   `SSD NVMe` e `1 TB`; o validador exige correspondência exata com uma delas.
   Nenhum descarte é registrado. O segundo teste repete o mesmo motivo inválido.
4. Passos 6–7: constrói parâmetros de filtro por conta própria, primeiro com
   `facet_filters` duplicado, depois com JSON em URL. A navegação seguinte retorna
   132 itens interpretados como PCs/notebooks. O diário não permite atribuir
   essa mudança exclusivamente ao clique nem concluir que todo filtro de
   capacidade do site está quebrado.
5. Passos 8–13: cliques em “1 TB”, categoria inventada e retorno à busca.
   “SELECIONADO” confirma estado local do controle, não pertinência dos resultados;
   a visão às vezes não consegue ver o alvo ou o encontra coberto.
6. Passos 14–21: alterna entre busca e categoria vazia, apesar de registrar
   explicitamente que certas URLs não deveriam ser usadas de novo.
7. Passo 22: volta a clicar em “1 TB”. Passo 23 propõe outra vez a categoria
   filtrada já vazia; PARE impede a execução.

## Patrocinados e resultados irrelevantes são sinais diferentes

O print real mostra “Preço crescente” junto com anúncios de R$1.849,99,
R$1.199,35 e valores maiores. Os prints do usuário mostram que depois dos
patrocinados vêm tinta de R$12,07, cabo de R$12,90 e outros acessórios.

- Anúncios não demonstram que a ordenação dos resultados orgânicos falhou.
- Acessórios baratos podem aparecer numa busca ampla ordenada por preço;
  devem ser descartados por pertinência, sem invalidar a listagem inteira.
- O diário mostra que o rótulo patrocinado chegou ao modelo: o problema não
  foi simplesmente ausência da palavra no DOM.
- O leitor atual já tenta excluir publicidade no censo (`__neoReadCatalog`)
  e o livro também ignora segmentos com esse rótulo (`list_read`). O texto geral
  da página, porém, ainda permite que o agente raciocine e anote sobre anúncios.
  O efeito observado exige tratar também a decisão de navegação e a cobertura.

Ignorar publicidade significa não usar sua posição como prova de ranking e não
deixá-la comandar a navegação. Um produto patrocinado pode também aparecer
organicamente; sua identidade não deve ser banida globalmente por ter anúncio.

## Por que o freio não interrompeu o ciclo

O diário começa em 1/25 e chega à decisão 23/39, com 18 notas brutas.
Diversas notas são diagnósticos repetidos de busca vazia ou acessórios, não dados
conferidos de SSD. Em `_contabilizar_producao`, o crescimento do número de notas
zera a contagem sem ganho e incrementa `_ganhos`; `_teto_de_passos` devolve orçamento.
Isso explica a inflação observada sem nenhum produto conferido. É a classe já
registrada em Zion como `fai_20261129_99x6`. O ciclo de destinos é a classe
`fai_20261129_bmrk`; a fragilidade de descarte se relaciona a `fai_20261129_xkq5`.

## Comportamento a exigir numa correção

1. Separar cartões patrocinados do conjunto usado para verificar ordem orgânica.
   Preservar sua classificação por cartão e fonte.
2. Manter a ordenação já confirmada e percorrer mais cartões da primeira página,
   por leitura adicional/rolagem conforme necessário, descartando acessórios por
   pertinência antes de decidir que a busca inteira não serve.
3. Se a primeira página não contiver candidatos suficientes, avançar ou mudar
   filtros/categoria com base em links e controles realmente observados. Não é
   possível garantir pelos prints que os três menores SSDs estavam na página 1.
4. Retornar motivos de descarte aceitos e identificar o campo inválido; um erro
   de formato não deve provocar abandono da lista nem repetição idêntica.
5. Detectar revisita a destino sem nova evidência, inclusive ciclo A↔B; notas
   narrativas não devem comprar passos nem zerar o freio da coleta estruturada.
6. Conferir preço PIX, link e imagem na página de cada candidato antes de entregar.

## Regressão proposta

Cena controlada: primeiros cartões são patrocinados com preços fora de ordem;
depois vêm acessórios orgânicos baratos; SSDs válidos aparecem mais abaixo na
primeira página. Incluir uma categoria vazia para verificar a prevenção de ciclo.
Verificar ordenação orgânica preservada, leitura dos cartões seguintes, descarte
válido, ausência de repetição de destinos vazios e abertura dos candidatos.
Comparar executor anterior e corrigido na mesma cena antes de declarar conserto.

Prompt manual: “Usando meu navegador local, na KaBuM procure os 3 SSDs NVMe de
1 TB mais baratos. Confira preço PIX, link e miniatura na página de cada produto.
Não compre.” Medir ações, revisitas sem ganho, candidatos conferidos e tempo.
Nenhuma correção nem reteste foram executados nesta revisão.
