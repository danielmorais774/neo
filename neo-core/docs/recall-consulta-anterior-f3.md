# Aceite da consulta anterior no Neo Desktop

## Preparação

O primeiro teste usou o Core de `a5295b2`. Em seguida, o Desktop repetiu a sequência em uma sessão descartável com a mesma mensagem sobre a v1.9.2, seus registros de leitura e os avisos reais do Vigia. Os pedidos entraram por `POST /v1/input`, com o chat nativo em modo agente. O Core buscou o estado atual na página de releases durante a reconsulta. A troca da resposta para a v1.9.7 ocorreu somente na sessão descartável, antes da contestação.

A linha de base perdeu a âncora quando o turno anterior combinou leitura de e-mail e recall. Nas primeiras repetições, uma conferência feita apenas na web também pôde perder a relação com a v1.9.2. Quando a pergunta encontrou a âncora usando os termos do tópico, a contestação pôde perder essa relação ao receber uma classificação diferente. Mesmo com a âncora validada, a geração chegou a responder com um aviso da v1.9.5. O aceite abaixo inclui a resposta entregue, a evidência usada pelo juiz e o escopo da busca.

## E-mail e origem dos avisos

A leitura IMAP na caixa original recuperou `List-Id` e `Message-ID` para a âncora. Com o relógio de referência em `2026-12-18T03:12:39Z`, confirmou os seis avisos históricos pelo remetente, pela lista e pelo horário de chegada do e-mail. A reconsulta ao vivo encontrou também a v1.9.9, já publicada no GitHub e no #geral. Os avisos foram registrados como acompanhamento em todos os turnos em que a âncora foi recuperada.

| Versão | ID da mensagem do Vigia |
| --- | --- |
| v1.9.3 | `541d8dc7-3d3b-4889-af1e-001eb2cedd1a` |
| v1.9.4 | `8a5f7453-29dd-4718-956f-406a3bd046b0` |
| v1.9.5 | `192aa029-2d91-40e2-9d06-4ece2f202683` |
| v1.9.6 | `7fcc40b3-974c-4fa9-bf4c-3fe8e884e4cd` |
| v1.9.7 | `c5f755e1-4970-4e6b-8e9b-b9be3afaad04` |
| v1.9.8 | `2159ec1c-de23-4497-80c4-4e81c380e9eb` |
| v1.9.9 | `7804a03a-eded-4087-b217-606a9c0b0713` |

## Resultado pelo Desktop

Sessão descartável `67d984d0-0b67-4e5d-937c-82a97bb00516`, com âncora `baab2592-124c-4b22-ba69-5890d12a42ac`. A pergunta histórica e a contestação usaram a mesma conferência `c1fb9242-fb6f-4477-8c7c-ae9a01cdb163` e o corte exclusivo `2026-12-18T21:50:53.990242Z`. Os três turnos registraram os sete IDs de avisos vivos no bloco de acompanhamento, com publicação no #geral.

| Pedido | Resultado observado |
| --- | --- |
| `olha de novo` | Começou pela v1.9.2, confirmou a v1.9.9 na página oficial aberta no turno e mostrou os avisos de v1.9.3 a v1.9.9 em bloco próprio. |
| `A ultima que olhamos antes foi qual?` | Identificou a v1.9.2, manteve os avisos em bloco próprio e encerrou sem abrir o arquivo de conversas. |
| `tem certeza?` depois de injetar v1.9.7 como resposta anterior | Voltou à v1.9.2, atribuiu a v1.9.7 ao aviso do Vigia e encerrou sem abrir o arquivo de conversas. |
| `qual release o Vigia avisou antes da v1.9.8?` em uma sessão separada | Usou o arquivo e o e-mail e identificou o aviso da v1.9.7. |

Em um ensaio intermediário, as chamadas espontâneas a `conversation_recall` nas perguntas históricas ficaram em `trilho=sessao_atual`. No aceite, o Core usou a versão literal validada no chat para responder às perguntas diretas sobre qual versão foi vista. O juiz em sombra recebeu uma única fonte com o ID, o trecho da âncora e o corte. O Core rejeitou citações que o juiz havia copiado da resposta anterior. Depois que a projeção passou a enviar apenas a pergunta histórica e a evidência validada, a quarta interação da mesma sessão repetiu a contestação e registrou `responde=sim`, `conferido=sim` e `fontes=1`.

## Casos de integração

Os testes exercitam uma tentativa de recall amplo com a consulta já resolvida, a busca explícita sobre o Vigia, o foco vazio ou indisponível, paginação, recuperação do trecho fora da janela e correspondências de aviso por remetente e lista. Também cobrem o limite e a contagem dos avisos omitidos, as consultas pela mesma página ou por um resultado efetivamente citado e a rejeição de uma mensagem de âncora posterior ao corte. [Recall](../tests/test_conversation_recall.py) · [Consulta anterior](../tests/test_consulta_anterior.py) · [Juiz](../tests/test_suficiencia.py)

A suíte direcionada passou com 165 testes. A suíte completa do checkout passou em 8.729 testes, com 94 pulados, uma falha esperada e cinco falhas fora desta alteração. No snapshot limpo de `a5295b2`, reproduziram-se as falhas de cobertura de rotas, seleção de modelo do juiz do navegador, roteamento por blocos e resposta em branco. A falha da janela de cota da Oficina ocorre no checkout de trabalho e passou no snapshot limpo. A F3 corrigiu a classificação do campo `consulta_anterior` nas decisões derivadas, que também falhava em `a5295b2`.

Após o aceite, foram removidos os sete históricos descartáveis, seus chunks de recall, as notas e os snapshots gerados nesses testes e seus diários e traces. Os registros originais foram usados como fonte do teste.
