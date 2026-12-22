# Review do plano de busca ranqueada rápida

Revisão de 29/11/2026 do `browser-ranqueada-rapida-plan.md` (376 linhas),
plano Zion `pln_20261129_qmwk`, sessão autora `ses_20261129_3ntw`.
Escopo: plano e compatibilidade com código atual; nenhuma implementação alterada.

## Parecer

A direção é boa: F1 mede produção estruturada, F2 trata ciclos, F4 enfrenta a
diferença entre texto visto e prova, e F3 elimina decisões repetidas por produto.
As cinco sessões sustentam essas prioridades. F0 pode começar; o documento
ainda precisa dos ajustes abaixo antes de ser tratado como especificação fechada.
30 segundos é meta experimental, ainda sem validação da ação composta.

## Achados por prioridade

### R1 — P1: limpeza por regex pode apagar critérios reais do item

Plano: linhas 154–164. O sucesso nos 27 contratos não cobre frases mistas.
Aplicando literalmente as regex propostas, os exemplos abaixo são removidos:

- `somente leitura de 7000 MB/s`;
- `verificar compatibilidade com AM5`;
- `não comprar SSD SATA`.

Essas frases carregam capacidade/desempenho, compatibilidade ou exclusão de
tecnologia. Removê-las inteiras pode autorizar uma entrega fora do pedido.
O último exemplo mistura instrução e critério, que precisam ser preservados
separadamente. Remover termos da apresentação também não equivale a removê-los
do contrato usado para validar os produtos.

Ajuste: remover automaticamente apenas instruções inteiras reconhecidas, com
casamento delimitado; em frase mista preservar o critério, ou conservar a
restrição original quando não houver decomposição segura. Manter as decisões
D1/D2 sobre Pix e estoque. Incluir contraexemplos no F0, fora do corpus histórico.

### R2 — P1: regra de Pix confunde enunciado com linha e contradiz um aceite

Plano: linhas 180–191 e 258–262.
`<div>R$100,00</div><div>no Pix</div>` é um valor explicitamente associado ao Pix
em um mesmo bloco, mas o leitor insere quebras entre divs. A regra de “mesma
linha” recusaria esse caso. Além disso, proibir todo percentual intermediário
também recusa `por R$90,00, com 10% de desconto já aplicado, no Pix`, onde o
próprio enunciado atribui o valor final ao Pix. A posição do percentual não
resolve sozinha a diferença entre desconto anunciado e já aplicado.

O aceite F4 pede provar nome e preço na c98e, mas D1/F5 determinam que uma página
com valor principal e percentual sem valor Pix explícito permaneça parcial.
F4 deve provar que a região relevante chegou intacta; F5 decide se ela prova Pix.
Não exigir que a mesma nota Amazon recusada semanticamente passe como preço Pix.

Ajuste: transportar bloco/oferta e vínculo valor–meio de pagamento no leitor;
aceitar quebras de apresentação dentro do mesmo enunciado; separar fixtures de
valor final explícito, desconto apenas anunciado e ofertas distintas.
Reconciliar também `test_rendered_shadow_digits_ignore_invisible_formatting_characters`
em `tests/test_delivery_v31.py`, que hoje aceita percentual entre valor e rótulo.
Se houver mudança intencional de semântica, o teste deve mudar explicitamente;
“nenhum teste regride” não pode ocultar essa incompatibilidade.

### R3 — P1: excluir todo aside pode remover justamente a oferta do produto

Plano: linhas 236–247. O censo exclui aside para não misturar recomendações com
resultados. A evidência da página do produto tem outra finalidade: uma caixa
de compra pode estar em `<aside>` ou `[role=complementary]`, contendo preço,
pagamento e disponibilidade legítimos. A exclusão global remove os dados que
F4 precisa recuperar. O maior bloco com preço também pode ser uma vitrine;
ser ancestral comum do h1 não basta para identificar a oferta principal.

Ajuste: separar seleção de catálogo de seleção da região do produto/oferta.
Preservar caixas de compra ligadas ao item e testar preço só no aside, ofertas
distintas e relacionados com preço menor. Registrar escopo e truncamento.
Ao excluir URLs do orçamento textual, manter teto de transporte separado e
marcadores íntegros; um `slice(0, limit)` final pode reintroduzir o corte por URL.

### R4 — P1: fallback do lote precisa definir origem e recuperação após fechar aba

Plano: linhas 268–287. `ler_paginas` fecha cada aba; se houver ambiguidade,
`note.itens` deve recuperar fatos da leitura daquele item. O exemplo do lote
tem chave/campos, mas não explicita reading_id ou aba por item. No adaptador
atual, a chave não seleciona automaticamente uma leitura de outra aba.

Experimento local com `DeliverySession`:

- leitura de p1 em B + observação só com chave/campos a partir de A resulta em
  `aba desconhecida; não substituí pela aba ativa`;
- acrescentar o reading_id de B aceita o nome;
- navegar B para p2 invalida o reading_id anterior de p1.

Isso não prova que fechar uma aba isoladamente apaga a leitura; prova que a
rota proposta precisa especificar a origem e a política de reutilização.
O driver também veta reabrir endereço anteriormente aberto, mesmo fechado.
Se a prova lida não bastar e for necessário interagir/reler, essa guarda precisa
permitir uma recuperação fundamentada, sem liberar ciclos de navegação.

Ajuste: recibo por item com chave real, reading_id, região, campos aceitos,
recusados e motivo; `note.itens` com reading_id por item. Preservar leituras
necessárias até o consumo do lote, respeitando expiração. Testar primeiro item
ambíguo, último item correto e recuperação do primeiro após fechamento.

### R5 — P2: replay textual não verifica leitor novo nem trajetória após intervenção

Plano: linhas 106–109, 143–147, 258–260 e 315–317.
O trace Amazon já contém prova cortada antes do produto. Reexecutar esse texto
não consegue provar que o leitor novo extrai a região correta do DOM.
Da mesma forma, após bloquear uma navegação no replay, a próxima decisão
histórica foi gerada sob outro estado; ela não mede o que o modelo novo faria.
Um replay textual também não verifica reinício real do headless.

Ajuste: distinguir três evidências: reprodução determinística do livro/guardas,
fixtures DOM executadas pelo leitor real e E2E do agente. O replay informa
“interviria nesta rodada”; só E2E permite concluir que completou em N rodadas.
Adicionar ao aceite happy paths longos válidos, busca que exige outra página e
coleta com várias interações sem fatos novos, para calibrar o freio de seis
rodadas. O fingerprint deve contar ganhos inéditos, não oscilações A→B→A de
cobertura ou metadados.

### R6 — P2: menos rodadas não demonstra 30 segundos da ação composta

Plano: linhas 40–56 e 268–273. A mediana histórica de uma ação simples não é o
custo de abrir, aguardar, ler e fechar três páginas sequencialmente. As quatro
etapas não desaparecem por estarem numa única rodada do modelo.

Ajuste: medir abertura/carregamento/leitura/fechamento por candidato e o lote
inteiro, repetindo a cena, com cache frio/quente e mediana/p90. Definir se a
latência começa no pedido ou início do job e se inclui a entrega (~3 s fora do
job). Até essa medida, manter ~30 s como hipótese e limite de rodadas como
métrica separada. Usar verdade de referência das cenas para o pré-registro:
concordar só com notas aceitas pelo mesmo validador não mede erros compartilhados.

## Verificação feita

- Leitura integral do plano e das duas revisões b18/c98; briefing e decisões Zion.
- Leitura dos caminhos atuais de contrato, evidência, histórico de leituras,
  validação de nota e abertura de aba.
- Script local sem gravações com as regex propostas e `DeliverySession`, usando
  `PYTHONPATH=neo-core neo-core/.venv/bin/python`.
- Nenhuma suíte funcional executada: esta revisão não altera código.

## Próximo passo recomendado

Incorporar R1–R4 às cenas de F0 e à especificação antes de publicar F5/F4/F3.
Executar primeiro F0 e F1 com happy paths positivos; medir a leitura composta
antes de firmar a meta de tempo. R5/R6 ajustam o que cada validação pode afirmar.
