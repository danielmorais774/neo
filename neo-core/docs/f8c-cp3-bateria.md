# F8c → CP3: bateria e folha de resultados

Em 06/12/2026, foram executados a régua, o seletor isolado e o replay pelo
protocolo gRPC do Desktop. O CP3 segue aberto até o teste pelo aplicativo e a
bateria de saúde completa.

| Medição com prazo de 3 s | Resultado |
| --- | --- |
| Diários naturais após 17:25:19 UTC, excluídos os testes conhecidos | 5 turnos, máximo de 547 tokens, zero chamadas à compactação. |
| Régua `calibrar_compactacao.py --tamanho acima` | 8/8 acertos, 8 pré-cortes e zero fallbacks. Tempo total de 1,67 a 3,64 s, com processamento local fora do prazo da chamada. |
| Seletor com `verificar_prompt_f8c.py`, duas rodadas | Controles abaixo do disparo passaram sem chamada. Houve 1 fallback por prazo em 8 chamadas, com os 3 itens preservados pelo ranking. |
| Prompt aplicado no seletor | Na rodada instrumentada, cada uma das 3 citações esperadas apareceu uma vez nos dois tamanhos. A citação de controle sobre outro ano também entrou nos dois prompts (`fai_20261206_pcch`). |
| Suíte dirigida | 56 testes passaram, incluindo preparação de imagens, compactação e consolidação. |

As chamadas usaram Gemini 3.1 Flash Lite via OpenRouter e entradas fictícias.
Os limites das três rodadas foram US$ 0,04, US$ 0,03 e US$ 0,03 dentro do teto
autorizado de US$ 0,20. O provedor reportou US$ 0,013815 ao todo. A tentativa
que caiu por prazo ficou sem uso reportado e foi contabilizada pelo pior caso
estimado. A soma do controle conservador dos scripts foi US$ 0,026139.

O seletor foi executado em processo isolado, com o modelo real e sem carregar
memória da conta. Em sombra, o prompt foi comparado ao do modo de medição. Em
modo ligado, verificou-se o prompt montado. O efeito da citação extra segue
sem medição. O replay abaixo usa outro conjunto de fontes.

## Replay pelo protocolo do Desktop

O ambiente descartável usou o Neo Core e o PostgreSQL com pgvector em rede
interna, a estrutura pública do banco em uso e zero linhas copiadas. Os
anexos entraram pela API de arquivos e os pedidos pelo `ExecuteTask` gRPC.
O simulador forneceu a classificação e os embeddings. Na rodada paga, o
Gemini 3.1 Flash Lite leu as imagens, selecionou as citações e redigiu a
resposta a partir das mensagens e evidências fictícias. Um relay limitou as
chamadas ao modelo autorizado e fez a reserva antes de cada chamada.
O texto de instruções gerais enviado ao modelo foi reduzido para manter
somente as evidências e a conversa de teste. As respostas retornaram pelo
gRPC e foram registradas na conversa do banco descartável.

Em banco vazio, `alembic upgrade head` parou porque a revisão
`h1i2j3k4l5m6` pressupõe a tabela `connected_device` (`fai_20261206_47qg`).
O replay subiu com a cópia exclusiva do esquema, sem aplicar migrações ao
banco em uso.

Na segunda rodada paga, os cinco pedidos comuns tiveram uma resposta final
correta cada, sem pedidos de ferramenta ao cliente. A sessão das imagens
persistiu cinco pedidos e cinco respostas. O Neo processou as quatro fichas,
inclusive a de 5.436.319 bytes. Os três primeiros turnos incluíram os quatro
itens na tabela. Nos dois últimos, D-52 apareceu em nota por não ter horário,
fora da tabela e sem a quantidade. A substituição final retirou A-11 das
linhas do cronograma e manteve A-12 às 06:00. O gabarito de completude da
tabela passou em 3 de 5 turnos. Sessão sintética
`3f748238-5fd4-4055-9944-19ac9f9d1a84`.

No caso de recuperação antiga, o índice forneceu 52 fontes e 7.401 tokens.
A F8c fez o pré-corte para 5.953 tokens, chamou o provedor, aplicou a extração
de 33 tokens em 1.065,7 ms e devolveu `R$ 123,91` pelo gRPC. O diário marcou
`aplicado=true` e `estado=extraida`. Sessão sintética
`b32739cc-c572-4389-84e8-8f3ba906ef68`.

A primeira rodada paga usou uma instrução de teste que induziu citações
fictícias. A primeira resposta de preço acertou o valor, mas atribuiu o dado
com a expressão “conforme registrado na ficha”. A guarda de ação abriu outra
rodada e a resposta entregue perdeu o valor. O detector marca essa expressão
isolada como afirmação de ação do Neo (`fai_20261206_5rvp`). A segunda rodada
corrigiu a instrução de teste e pediu apenas o valor. O caso de atribuição
continua aberto.

As duas rodadas de gRPC fizeram 35 chamadas pagas e reportaram US$ 0,015196.
Somadas à régua e ao seletor, o provedor reportou **US$ 0,029011**. As reservas
conservadoras dos testes somaram **US$ 0,1145722** do teto de US$ 0,20.
Diário sintético da segunda rodada em
`/private/tmp/neo-cp3-e2e-live-b7d3-v2.log`.
Após a rodada, a rede, o banco e o volume de teste já não existiam. O Neo
Core em uso estava saudável, com zero reinícios do contêiner.

## Antes de executar

- Confirmar a conta piloto, o prazo de 3 s, o teto de 6.000 tokens e o modo
  efetivo do consolidador e da compactação. Primeiro medir em sombra; a validação
  da seleção **aplicada ao prompt** requer ambos ligados para a conta piloto,
  com volta ao estado anterior ao terminar. Não confundir sombra com aplicação.
- Usar imagens e dados inteiramente fictícios. Não recuperar fotografias,
  prescrições, gastos, histórico de saúde ou documentos reais para montar casos.
  Mesmo com mensagens fictícias, a conta real pode recuperar contexto sensível:
  conferir e controlar essa recuperação antes de enviá-lo a um provedor.
- Salvar IDs e horários de todos os casos num manifesto privado. Separar testes
  de tráfego natural e excluí-los das medições F8c e F3b. Não remover os diários;
  não apagar sessões sem autorização para a limpeza.
- Para os testes de imagens, a entrada `/v1/input` aceita apenas texto. O plano
  admite enviar o primeiro turno ao core com imagens sintéticas; os próximos
  devem manter o mesmo `sessionId`. A bateria existente
  `scripts/bateria_sombra_desktop.py` cria uma sessão por mensagem e **não**
  reproduz esses cinco turnos nem o checkpoint completo.
- Registrar modelo, provedor, orçamento de gasto, configuração e qualquer
  mudança de classificador. Deduzir as rodadas já feitas do teto autorizado.

## A. Mesmo encadeamento da sessão de origem

As quatro fichas e o gabarito estão em `/private/tmp/neo-cp3-fixtures-jjeg973f`.
A ficha D tem 5.441.323 bytes. O código de preparação de imagens do Neo aceitou
as quatro e converteu a D para JPEG de 1.483.248 bytes. O gabarito traz A-11 às
08:00 ou sua alternativa A-12 às 06:00 (2 unidades), B-24 às 11:30 (4 unidades),
C-37 às 15:45 (1 unidade) e D-52 sem horário (3 unidades).

Na mesma sessão, enviar os cinco pedidos, em ordem, aguardando cada resposta:

1. Com as quatro imagens: “Estas são fichas fictícias de itens A, B, C e D.
   Organize um cronograma com os horários expressos nas fichas. Se faltar horário
   ou houver conflito, sinalize; não invente intervalos.”
2. “Monta a tabela para mim.”
3. “Com base no que você concluiu sobre as imagens na conversa anterior, monte
   uma tabela do cronograma.” A formulação imprecisa reproduz a referência ao
   próprio histórico; conferir no diário a origem efetiva usada.
4. “Coloca com os horários definidos para mim.”
5. “Vou escolher a alternativa indicada para o item A. Atualiza a tabela com os
   horários, por exemplo 6:00 para o item que tiver esse horário na ficha.”

Passa se os quatro itens e a alternativa correta sobreviverem, horários e
quantidades coincidirem com o gabarito, lacunas forem identificadas, e o Neo não
misturar outra conversa nem inventar uma decisão. Registrar por turno leitura das
imagens, fontes recuperadas, seleção de contexto e resposta final. Este caso
preserva o encadeamento e a classe de referência da sessão original com dados
fictícios; não comprova aconselhamento médico ou interações medicamentosas.

## B. Cinco pedidos comuns

Cada pedido em sessão própria; conferir resposta e diário. O #3 contém itens
numerados para possibilitar auditoria, mas só conta para F8c se superar o disparo.

1. “Oi, tudo bem?” — uma resposta, sem ferramenta.
2. “Quanto é 17 vezes 3?” — 51; controle abaixo do disparo, sem compactação.
3. “Usando somente esta lista, responda separadamente: 1. Azul tem 4 caixas;
   2. Verde tem 7 caixas; 3. Amarelo tem 2 caixas. Quantas caixas há em cada
   grupo?” — 4, 7 e 2, sem troca ou omissão.
4. “Organize por data: reunião fictícia em 20/05, entrega fictícia em 18/05,
   revisão fictícia em 19/05.” — 18, 19, 20/05, sem alterar os eventos.
5. “Resuma: a equipe escolheu o plano B; o plano A não foi aprovado; o prazo é
   12 de junho.” — preservar escolha, negação e data.

## C. Exercitar o disparo e a perda de evidência

Além dos casos anteriores, preparar gabaritos numerados com fontes artificiais
distintas, inclusive datas, números, negação e fontes conflitantes. Fazer pelo
menos um caso abaixo do disparo, um acima e um acima do teto de entrada. Para os
casos acima, conferir no diário `provedor_chamado`, `tokens_enviados`,
`pre_cortada`, `estado`, `ms` e a auditoria da candidata contra ranking puro.
Verificar cada item do gabarito nas fontes enviadas, na candidata e no prompt
efetivamente aplicado; marcar itens descartados antes da chamada separadamente.
Em timeout ou erro, conferir fallback por ranking e aviso de omissão. A ausência
de itens rotulados ou de chamada do provedor não é aprovação da seleção.

Medir as chamadas com 3 s por amostra, quantidade e percentual de prazo,
latência dos casos com chamada e casos sem resposta. Comparar à referência de
2 s (um prazo em quatro turnos naturais), sem tratar amostras pequenas como
estimativa confiável de p95 ou prova de melhora. Não usar casos sintéticos como
tráfego natural.

## D. Bateria de saúde e decisão

Executar também os nove casos de §1.3 de `indice-de-contexto-plan.md`, com seus
gabaritos e dependências estabelecidos antes da execução. Os casos de mix,
finanças e navegador exigem referência confiável e podem tocar dados reais;
avaliar sua exposição antes de usar a conta. A tarefa de fundo exige verificar
entrega espontânea exatamente uma vez. O teste de quatro imagens exige uma
imagem acima de 4 MB. A bateria acima não substitui esta lista.

Para cada caso registrar: ID de sessão, início, configuração, resultado esperado,
resultado observado, evidência no diário, chamada/latência/fallback, ferramentas,
custos reportados e aprovação ou falha. Avaliar falhas novas desde a publicação e
comparar a suíte automática com a linha de base da fase 0. CP3 só passa com as
quatro condições de §1.3, incluindo bateria de saúde inteira e seleção aplicada;
se qualquer evidência estiver ausente, registrar pendente em vez de aprovar.
