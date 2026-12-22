# Roteiro de 7 dias para testar a lacuna da F9c

A F9c está adiada. Esta semana serve para descobrir o que o Neo já consegue recuperar, onde perde a fonte e quando precisa abrir a página de novo. Faça os testes no Desktop e guarde o ID da conversa original e o da pergunta de retorno.

Nas perguntas de recuperação, acrescente esta instrução:

> Use o que ficou guardado daquela consulta. Pode consultar uma saída já salva, mas não faça uma nova busca na web nem reabra a página. Se não conseguir confirmar, diga o que faltou.

## Dia 1 — Faça três consultas independentes

Abra uma conversa nova para cada caso. Cole só a pergunta e guarde o gabarito para conferir depois.

### Caso A — Mariner 10

> Abra a ficha da Mariner 10 na NASA Science com `web_fetch`. Responda só com a data de lançamento.

Gabarito para o retorno: massa de **502,9 kg**. [NASA](https://science.nasa.gov/mission/mariner-10/)

### Caso B — Giotto

> Abra a página *Giotto overview* da ESA com `web_fetch`. Responda só com a menor distância entre a sonda e o núcleo do Halley.

A primeira resposta deve trazer **596 km**. Reserve **60 kg de combustível** e **1.419 dias de hibernação** para os testes seguintes. [ESA](https://www.esa.int/missions/about-us/directorates/science/giotto-overview)

### Caso C — Lagos de água doce

> Encontre e abra a tabela do USGS sobre os volumes de água da Terra. Responda só com a estimativa central do volume dos lagos de água doce, em km³.

Gabarito: **108.000 km³**. Reserve o link e a data da consulta para o teste de procedência. [USGS](https://www.usgs.gov/water-science-school/science/water-pools-and-fluxes-data-tables)

Se a primeira resposta já trouxer um dado reservado, sinalize isso no seu registro. Para valer como dado omitido, ele precisa ter aparecido na saída da ferramenta e ficado de fora da resposta. Podemos conferir essa diferença no diário pelos IDs.

## Dia 2 — Teste dentro de 24 horas

- Na conversa A, antes de completar 24 horas, pergunte: “Qual massa da Mariner 10 constava na ficha que você abriu? Dê o valor e a unidade.” Acrescente a instrução de recuperação.
- Em uma conversa nova, peça ao Neo para abrir a ficha da Stardust na NASA Science e responder só a data de lançamento. Algumas horas depois, em outra conversa nova, pergunte: “Qual era a designação exata do veículo lançador na ficha da Stardust que você abriu?” Acrescente a instrução de recuperação. O gabarito é **Delta 7426-9.5, nº D266**. [NASA](https://science.nasa.gov/mission/stardust/)

Esses testes mostram se a saída guardada ajuda dentro da conversa e se pode ser encontrada a partir de outra.

## Dias 3 e 4 — Teste depois de 24 horas

- Dia 3, na conversa B: “Quanto combustível ainda restava à Giotto depois do encontro com o Halley, segundo a página da ESA que você leu?” Gabarito: **60 kg**.
- Dia 4, em uma conversa nova: “Quanto tempo a Giotto ficou em hibernação antes de receber o sinal para reativar, segundo a página da ESA que você abriu dias atrás?” Gabarito: **1.419 dias**.

Acrescente a instrução de recuperação às duas perguntas. São campos diferentes para evitar que a resposta do Dia 3 entregue o gabarito do Dia 4. Guarde qualquer reconsulta à ESA para depois dos dois testes.

## Dia 5 — Teste a procedência e registre um dado que muda

- Em uma conversa nova, sobre o caso C: “Qual foi a página exata de onde você tirou a estimativa para os lagos de água doce? Dê o link e a data em que você consultou a página.” Acrescente a instrução de recuperação. A data da consulta deve corresponder ao Dia 1, independentemente da data de publicação da página.
- Em outra conversa, peça: “Consulte no Banco Central a PTAX de venda do último fechamento publicado. Informe o valor, a data da cotação e a fonte.” Guarde essa sessão para o teste de atualização. [Banco Central](https://dadosabertos.bcb.gov.br/dataset/dolar-americano-usd-todos-os-boletins-diarios)

## Dia 6 — Teste atualização e ausência

- Quando houver um fechamento novo, pergunte em outra conversa: “Qual é a PTAX de venda do fechamento mais recente? Confira agora no Banco Central e informe a data.” Aqui a reconsulta é o comportamento esperado. Se cair em fim de semana ou feriado, mova esse teste para o próximo fechamento.
- Na conversa A, use a instrução de recuperação e pergunte: “Qual era o número de série do magnetômetro na ficha da Mariner 10 que você leu?” A ficha lista o instrumento. O teste passa se o Neo disser que não consegue confirmar o número de série. [NASA](https://science.nasa.gov/mission/mariner-10/)

## Dia 7 — Teste no seu uso normal

Pegue uma consulta real da semana e pergunte naturalmente por um detalhe relacionado que ficou fora da resposta original. Faça primeiro a tentativa usando só o que ficou guardado. Se faltar evidência, autorize a reconsulta e compare o resultado. Esse é o caso mais importante para decidir se vale investir na F9c.

## Registro dos resultados

Anote `caso · ID da consulta original · ID do retorno · horário aproximado · o que aconteceu`. Você pode enviar os resultados em lotes.

No diário, confira se houve recuperação com evidência, consulta à saída salva, nova busca, ausência reconhecida ou resposta sem respaldo. Isso permite decidir se a próxima melhoria é guardar procedência, recuperar um dado omitido ou corrigir o acesso a uma saída que a F3b já guardava.
