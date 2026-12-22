# Revisão da entrega estruturada após a sessão 89fd7208

Data: 29/11/2026. Plano principal: [resposta-final-rica-plan.md](resposta-final-rica-plan.md), v3.1.
Revisão do checkpoint `ses_20261129_thha`; sessão de revisão Zion `ses_20261129_tgkz`.

> Atualização: as correções foram implementadas em `ses_20261129_7e8s` após autorização.
> Este documento preserva o diagnóstico anterior. Estado, testes e limites atuais em
> [resposta-final-rica-implementation.md](resposta-final-rica-implementation.md).

## Resultado da investigação

A entrada do contrato funcionou. A coleta falhou por uma cadeia de defeitos: leitura que
perde informação visual do preço, origem ambígua da observação, substituição de uma leitura
por outra menor e falta de recuperação do protocolo. A resposta final preservou `partial`,
mas descartou campos válidos e não explicou a causa. Ajustar somente o texto final ou
adicionar uma instrução sobre a loja não resolve a classe.

Esta revisão altera documentação e planejamento. Não implementa correções nem declara
validação em produção. Consultas à VPS e ao banco foram somente leitura.

O checkpoint anterior dizia ter rebaixado F2/F5 para `implemented`, mas o registro do
plano no Zion ainda devolvia `verified` ao iniciar esta revisão. A sincronização desta
revisão corrige os estados de F2/F5 e também rebaixa F3/F4 pelo contraexemplo novo.

## Evidência do incidente

Sessão `89fd7208-a35f-45c8-b62c-726f17ffce90`; job
`a03fc614-9db6-4699-b7be-e8805e66d74b`.

| Momento em UTC | Evidência |
|---|---|
| 12:56:37 | Tool aceitou contrato `ranqueada`, três produtos, nome/preço/link/imagem, página do item, navegador local sem janela. Notas de normalização vazias |
| 12:57:06 | `ler_abas` leu B e C com fronteiras; em B aparecem preço antigo e rótulo PIX, mas o preço atual não aparece na leitura vinculada |
| 12:57:18 | Primeira `note`: `aba` dentro de `item`, sem `args.aba`; A ainda ativa. Preço recusado por trecho ausente/outra origem |
| 12:57:21–25 | Troca para B; snapshot de outra região e menor alcance substitui a leitura anterior; segunda observação do preço também é recusada |
| 12:57:26–43 | Quatro respostas consecutivas ilegíveis. Em cada uma falta uma chave de fechamento; `json.loads` falha no fim do texto |
| 12:57:45 | Job `failed`, 14 passos registrados, 67,7 s. Parou pela regra das quatro recusas, antes de esgotar as 25 ações solicitadas |
| 12:57:48 | Entrega gravada no chat: `partial`, `items=[]`, `blocker` vazio; causa pública genérica. Nenhum dos três produtos foi entregue como confirmado |

O print `10-G7.jpg` mostra **R$ 999,99 no PIX**, **R$ 1.352,93 riscado** e parcelamento
separado. O modelo tentou registrar o valor riscado. O novo leitor omitira o preço atual
e não preservara a marca de riscado; a leitura visual/textual comum e a leitura de prova
não concordavam. A consulta não terminou por CAPTCHA, recusa de contrato ou download.

O banco registra nome/link/imagem provados do candidato B: só `preco` ficou faltando.
Esses campos não chegam a `items`, porque `Ledger.ranked()` exclui qualquer candidato com
campo obrigatório ausente; `result().candidates` também não serializa os demais campos válidos.

## Defeito, mecanismo e alcance

| Defeito | Onde está | Onde mais morde |
|---|---|---|
| Texto vinculado não equivale ao valor renderizado; preço anterior perde seu papel | `reader.js::__neoReadEvidence` caminha por nós de texto; não representa conteúdo gerado nem estado de preço. `evidencia.py::prove` só reconhece riscado textual por “de” | preços por CSS, dígitos fragmentados, promoção, região lateral, totais de reserva/fatura |
| Modelo recebeu duas representações incompatíveis da mesma página | `driver._render` mostra `evidence_text` junto de `tela`/outros textos; extract e snapshot elegem regiões distintas | preço visível fora da região principal, produto com vitrine longa, documento com barra lateral |
| Origem depende de posição do argumento e da aba ativa | `_executar(note)` usa override, `args.aba` ou ativa; ignora `item.aba` | qualquer coleta multiaba ou anotação após mudar de aba |
| Evidência anterior some antes da anotação | `DeliverySession.read` sobrescreve `readings[tab]` a cada leitura, sem identidade ou histórico de regiões | leitura longa seguida de snapshot curto, busca por trecho, navegação SPA |
| Recusa de evidência não tem transição efetiva após o teto | `Ledger.observe` satura o contador e acrescenta `nao_conferido`, mas aceita repetir indefinidamente; retorno da ação ainda é `ok` | qualquer campo ambíguo/ausente, notas repetidas sem progresso |
| JSON do passo é prosa sem schema aplicado no transporte | `_decide` chama `complete` sem tools/schema; `_parse` e o laço repetem a decisão após erro cru até quatro recusas | objetos aninhados de evidência, formulários e outras ações com argumentos longos |
| Censo mistura catálogo e outros links com preço | `Ledger.list_read` registra todo link com dinheiro. No incidente: nove candidatos, inclusive tinta, anúncios fora de ordem e preços não interpretados | busca com publicidade, vitrines, links promocionais. A guarda conservadora evitou superlativo aqui |
| Parcial só contém itens integralmente prontos | `Ledger.missing/ranked/result`, tabela e fallback | imagem indisponível apaga uma oferta com preço válido; um campo faltante oculta os outros já provados |
| Motivo operacional é perdido na projeção pública | `attach_terminal` substitui resumo; `public_gaps` traduz apenas `termination=failed`, e `compact_result` não carrega causa tipada | falha de protocolo, leitor incompatível, transporte, site e prazo acabam com explicação indistinta |

## Reproduções feitas e limites

1. Extraídas as quatro respostas cruas do diário: todas falham em `json.loads` no fim,
   com 1.253, 1.256, 1.220 e 1.052 caracteres. Acrescentar uma chave permite analisá-las
   localmente. Isso identifica a estrutura da falha; **não autoriza executar JSON reparado**.
   O diário informa teto 2.000 e raciocínio zero. Não há evidência suficiente de
   `finish_reason=length`; aumentar tokens não está justificado por esse registro.
2. Recriada uma `Reading` com o texto efetivo de B devolvido por `ler_abas`, URL, passo e
   fronteiras. `prove(preco=1352,93, trecho=valor antigo + rótulo PIX)` aceita a prova.
   O preço atual 999,99 é recusado por ausência. Este é um falso positivo do validador
   sobre uma leitura real, embora **não tenha sido publicado como preço confirmado** no incidente.
3. Inspecionadas as duas notas executadas: `args.aba` ausente e `item.aba=B` em ambas.
   Na primeira A estava ativa; na segunda B. A primeira tem problema de origem;
   na segunda, o snapshot corrente já não contém a região de preço no texto de prova.
4. Inspecionados print, diário da sessão, diário do navegador e entrega persistida.
   Comparação no mesmo site: o job antigo `1595d9b1` está `completed`, mas é justamente
   o caso com preços incorretos que originou o plano e não tem `delivery_result`.
   Não apareceu controle positivo estruturado no mesmo site na consulta. Os controles
   positivos disponíveis são as execuções sintéticas registradas no documento de implementação.
5. O prompt manual anterior tem exatamente 240 caracteres; o spec registra `tainted`
   por `colagem`. Isso não impediu a pesquisa de leitura e não explica a falha final.
   O reteste proposto é menor que 240 para não introduzir essa variável.
6. A suíte existente de entrega passou: **80 testes**, com
   `.venv/bin/python -m pytest tests/test_delivery_review_fixes.py tests/test_delivery_adapters.py tests/test_delivery_pipeline.py -q`
   em `neo-core`. O contraexemplo real acima continua reproduzível: passar essa suíte
   não cobre a discrepância entre renderização, leitura e papel do preço.

**Em aberto:** qual propriedade do DOM/CSS da página fez o leitor omitir o preço atual.
Conteúdo gerado, semântica de visibilidade e escolha da raiz são hipóteses a distinguir.
O diário e o print provam a discrepância, não qual delas a causou. R1 precisa capturar
a região DOM e seus estilos computados antes de escolher a implementação. Não adotar
seletor, classe ou exceção por site como solução.

## Solução proposta

### R0–R1: a prova inclui o papel do valor

Ampliar primeiro o gabarito com preço riscado por `<del>/<s>` **e por CSS**, dinheiro
com dígitos em elementos distintos/conteúdo gerado, preço em região lateral e valores de
vitrine. O gabarito vem do HTML/renderização da fixture, independentemente do leitor.

O leitor comum deve devolver segmentos com dono, região e papel visual do valor. Preços
anteriores ficam identificados; modalidade PIX/parcelamento tem associação local ao valor.
Se o DOM não permitir provar o preço que o print mostra, o campo permanece sem prova,
com motivo de incompatibilidade de leitura. Texto livre de visão não ganha status de prova.
Depois dessa instrumentação, o modelo prefere referências curtas aos segmentos para
reduzir recópia, preservando conferência em código. Nunca associar PIX ao único valor
que sobrou após uma extração incompleta.

### R2: observação aponta para uma leitura, não para a aba ativa

Emitir `reading_id` em código, com aba, URL, passo, região, hora e alcance. A nota deve
referenciar esse id e o item. A tabela de leituras mantém entradas imutáveis, com limites
e política de frescor; navegação e mudança de conteúdo invalidam o que ficou obsoleto.
Não basta acumular textos antigos sem controle de validade.

Na transição, normalizar um alias de aba em posição conhecida somente quando sua origem
for inequívoca; referência explícita desconhecida deve falhar. Nunca usar A para uma
observação que explicitamente pede B. Descrever no feedback os campos aceitos, o erro
tipado e a próxima transição permitida. Após o teto, sem nova evidência, passar ao próximo
campo/candidato ou entregar parcial, mantendo os dados já aceitos.

### R3: protocolo inválido não reinicia a decisão inteira

Usar schema tipado e saída estruturada quando suportados pelo modelo/provedor efetivo,
com detecção de capacidade e fallback explícito. O envelope de ação e observação tem
forma pequena; valores longos são referências a evidência lida. Registrar fase do erro,
`finish_reason`, tokens e número de tentativas para distinguir corte e sintaxe.

Uma falha de protocolo mantém o mesmo estado de página/livro e recebe recuperação
limitada com diagnóstico específico. Sem suporte estruturado, pedir reemissão válida e
curta; não extrair/autorizar clique de objeto inválido. Tentativas esgotadas geram causa
tipada e parcial útil. O limite entra em `neo.toml`; não aumentar o teto de toda navegação.

### R4: cobertura e entrega parcial preservam informação útil

O censo precisa identificar a região de resultados, separar publicidade e registrar
o que está sem preço/fora do critério, com evidência. Apenas excluir anúncios do teste de
ordem sem definir o universo também não prova o catálogo. Enquanto a região/universo
for incerta, manter alcance parcial, sem superlativo global.

Separar campos necessários ao ranking dos pedidos de apresentação. Falta de miniatura
mantém o contrato incompleto, mas permite mostrar nome/preço/link conferidos. Falta de
preço impede ordenar aquele candidato; permite mostrar os outros campos numa seção
de consulta incompleta, sem posição ou valor inferido. Acrescentar uma projeção de
itens parciais com campos válidos, estado e lacunas, separada do ranking confirmado.

Propagar `failure_code` e contexto técnico limitado do runner até resultado, conferência
e redator. No balão, traduzir para algo como falha ao registrar a leitura, informando
o que foi confirmado e o que falta. No ⓘ ficam parser, tentativas e origem. Não substituir
falha de protocolo por bloqueio do site ou por lista repetida de lacunas.

### R5: verificação antes de promover as fases

- Rodar versão anterior e corrigida nas mesmas fixtures de R0 e no replay das leituras;
  confirmar que o preço antigo deixa de ser aceito e que nenhum valor de vitrine ganha vínculo.
- Executar com modelo real nos dois adaptadores: duas abas, imagem ausente, erro de
  protocolo recuperável e persistente, bloqueio real e leitura sem preço.
- Repetir o chat público curto do plano. Preço/estoque/link devem bater com as páginas;
  miniatura deve passar no carregador real. Bloqueio do site não é aprovação da coleta.
- Exercitar outra classe com a fixture de formulário: resumo lateral, campo em aba B,
  confirmação após envio, erro de protocolo após o clique. Nenhum segundo envio.

Prompt alternativo para a fixture local, após R0 ampliar o formulário e servir a porta 8766:

```
No meu navegador, sem janela, abra http://127.0.0.1:8766/form, preencha dados fictícios e envie uma vez. Mostre os campos e a confirmação lida na página.
```

Esse teste mede origem, protocolo, confirmação e não repetição do efeito; não mede
imagem pública nem cobertura de catálogo. Todos os prompts de reteste ficam abaixo
de 240 caracteres. Registrar IDs e custos; somente então revalidar F3/F4/F5 e avançar F10.

## Reteste real 738c59d6: falso anúncio de parada e limite de rodadas

Revisão adicional: `ses_20261129_evhj`. Sessão técnica
`738c59d6-1a13-4c59-9bc6-fbc2b7cbec91`, job `e8607a33-f5c0-4f22-af9a-65188f190860`.
As correções R0–R5 continuavam propostas, sem implementação nesta investigação.

- Às 10:22:54 (-0300), o texto cognitivo descreveu parada no passo inicial, apesar de
  `job_status` informar `running`. As consultas repetidas de status foram deduplicadas;
  o modelo recebeu o resultado antigo e uma ordem de fechar o turno. O job continuou.
  `_cognitive_round` envia texto bruto à bolha de progresso antes da troca pela frase
  determinística em `ai_service.py`. O diário registra o texto incorreto e o banco
  registra apenas a frase de andamento. Isso explica uma mensagem transitória; não
  comprova sozinho qual quadro exato o desktop exibiu naquele instante.
- A parada real ocorreu às 10:28:24 (-0300), após 342,8 s. Foram 88 rodadas do laço,
  90 passos registrados e 54 ações `note`, das quais 53 recusaram evidência. O último
  cabeçalho é 24/44. O `while` também limita rodadas ao dobro do teto; esse limite
  encerrou o job. O resumo afirma ter gasto 44 passos mesmo sem 44 ações cobradas.
- O print próprio `33-tela.jpg` mostra Netcore por R$ 1.199,35 no PIX. A leitura de
  prova não aceita esse preço e o modelo repete a mesma observação, apesar do contador
  `nao_conferido`. O fim recebe `failed` genérico, sem preservar `round_limit`.
- O candidato Kingston entrou na entrega por R$ 1.352,93 com prova aceita de B,
  enquanto a lista registrava R$ 999,99. É o valor anterior identificado na primeira
  investigação. A consulta nova não contém print de B que, isoladamente, resolva a
  divergência; não considerar esse valor conferido apenas pelo aceite do leitor.
- A redação final também colocou um valor monetário na posição de contagem de itens.
  Os checks persistidos aprovaram a segunda versão. Reprodução sintética confirma que
  `check_draft` aceita `{{total}}` numa contagem: o token tem valor monetário válido,
  mas está semanticamente no lugar errado. Sem rascunho persistido, não atribuir com
  certeza o token específico usado pelo modelo nessa execução.

### Complementos obrigatórios de R2–R5

1. Progresso de job assíncrono deve vir do estado atual em código. Encerrar o laço de
   polling do cérebro não encerra o job e não pode anunciar parada. Conter o texto
   provisório antes do stream visível, não apenas substituir a mensagem persistida.
2. Após o teto de recusa por campo/mesma leitura, transitar efetivamente de estado.
   `note` recusada não conta como sucesso/progresso e não autoriza dezenas de reemissões.
3. Separar `action_limit`, `round_limit`, falha de protocolo e bloqueio, com contadores
   verdadeiros no resultado. A causa precisa chegar à mensagem terminal e ao ⓘ.
4. Tokens monetários não são tokens de contagem. Acrescentar validação tipada da
   redação ou gerar as frases de quantidade no código; uso de token permitido sozinho
   não comprova que a frase resultante faz sentido.

Esses casos entram no gabarito de R0/R5. A investigação não corrigiu código quente.

## Reteste 931d8a6f após a implementação: prova válida rebaixada por proposta recusada

Sessão `931d8a6f-cd36-4c4c-bed2-a8cef13a1c82`, job `ed567563-705d-4a88-a80d-61a6af2a12e4`.
Revisão Zion `ses_20261129_88zu`, somente diagnóstico; não houve alteração de runtime.

O job chegou a registrar três preços da página: Kingston NV3 999,99; WD Green 1054,24;
Dale7 1118,89. O primeiro foi aceito no passo 8, com origem B e leitura do passo 7.
Depois o agente fechou B para liberar uma das três vagas de abas, pois o item já estava
registrado. Esse fechamento não deveria apagar o fato validado.

No passo 30, uma nova anotação da **lista na aba A** tentou registrar o mesmo preço.
O valor usava `R$ 999,99` e o trecho `R$999,99...`: a diferença de espaço após a moeda
foi recusada por presença literal. `Ledger.observe` preservou a prova anterior em `prices`,
mas escreveu `errors.preco`. Como `missing` trata esse erro como pendência do campo,
o preço já comprovado desapareceu do ranking e da tabela de campos válidos.

Reprodução determinística sem dados privados: preço 100 provado na página; proposta de
lista posterior recusada; `missing` muda de vazio para `preco` e `ranked` de um para zero,
embora a prova aceita continue armazenada. Uma proposta inválida de prioridade inferior
não é evidência de mudança de preço e não pode invalidar o fato conferido.

O agente tentou recuperar a prova lendo B, que já estava fechada. Uma recusa de nota e
três comandos inválidos para B encerraram o job às 11:16:34 (-0300). Não foi limite de
tempo nem falta do preço no site. O resultado ficou com duas linhas conferidas e o
Kingston nos dados parciais.

Há um segundo limite independente: o censo não reconheceu a grade real; `coverage.read=0`,
sem ordem/corte demonstrados. O print final mostra a grade com publicidade intercalada.
Portanto, mesmo preservando os três preços, ainda faltava provar o alcance do superlativo.
A estrutura DOM que o coletor não reconheceu precisa ser inspecionada antes de corrigir
a classe; o print sozinho não identifica as tags/roles. Não resolver marcando cobertura
completa por conveniência, nem por exceção à loja.

Correção necessária: separar erro da **proposta** de validade da **prova aceita**, preservar
a precedência página/lista, normalizar espaçamento de moeda e distinguir cobertura
indeterminada de zero páginas lidas. A suíte e os testes positivos anteriores não
cobriram a sequência anotar → fechar aba → reapresentar proposta inválida da lista.


### Correção implementada após o reteste (v3.2)

A implementação em `ses_20261129_ih34` separa `Candidate.rejections` (tentativa de
observação recusada) de `errors` (impedimentos do candidato). Uma recusa mantém o
valor, trecho, origem e instante da prova aceita. O limite de novas tentativas continua
valendo para a proposta inválida. Um **outro preço comprovado** na lista continua
abrindo divergência; somente uma leitura posterior da página a resolve.

A presença textual normaliza espaços após `R$`, inclusive NBSP/quebra de linha. Isso
não aceita o trecho inteiro do passo 30: ele também mistura o preço PIX com a parcela.
A validação de preço único continua recusando essa mistura, agora sem apagar o preço
correto da página.

A inspeção do DOM público encontrou cartões `<a>` irmãos diretamente em `<main>`.
O leitor comum agora identifica cartões por links com preço e ancestrais/filhos repetidos,
sem seletores de loja. Mantém menus, regiões laterais e publicidade fora do censo.
Grades disjuntas concorrentes, blocos com vários produtos não individualizados e corte
por tamanho continuam impedindo prova de cobertura. Comparação no mesmo DOM público:
leitor anterior sem região; novo com 60 cartões. Com limite de 12 mil caracteres houve
corte explícito, portanto não se declarou cobertura completa. A URL histórica filtrada
retornou erro de carregamento no contexto descartável atual; não foi usada como sucesso.

O recibo distingue páginas de itens visitadas de censo desconhecido. Uma região que
antes tinha cobertura e deixou de ser reconhecida revoga sua ordem/corte. A identidade
da leitura inclui censo e posição de scroll, para não reutilizar um censo anterior quando
o texto continua igual. No navegador local, cada leitura informa `tab_open`; prova
arquivada pode alimentar `note` por `reading_id`, mas aba fechada não é recurso para
`ler_abas`/`trocar_aba`.

Regressões novas: nove testes Python, sete falhas reproduzidas antes da correção;
nove cenas de DOM em Chromium real pelo `scripts/check_delivery_reader.py`.
A suíte aplicada passou com **6.526 testes e 2 ignorados**; `cargo check --offline`,
gerador da extensão e `git diff --check` passaram. Sem build release, commit ou push.


Validação interna final, sessão isolada `v32-cards-panel`: **complete**, nove passos,
SN350 1054,24; Dale7 1118,89; NV3 1156,00; nenhuma lacuna. O script verificou os
valores e `coverage.catalog=true`. Modelo e raciocínio espelham o painel consultado:
`openai/gpt-6-luna`, modo `teto`, raciocínio 2000, saída 8192, prazo normal 570 s.

As duas tentativas anteriores do harness não contaram como sucesso: a primeira
reduziu prazo/saída; ambas usavam raciocínio desligado em vez do modo do painel e
receberam JSON inválido/truncado. Somente o harness foi alinhado; os limites e a
configuração de produção permaneceram iguais. Na execução final não houve erro de
protocolo. Perfil interno removido no `finally`; fixture local encerrada ao final.
