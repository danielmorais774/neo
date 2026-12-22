# Busca rápida: correções depois do teste manual de 11/12

Origem: 6 sessões de teste do Daniel em 11/12, 00:28–00:41 UTC (`23183a0f`, `18e5b692`, `70d03c43`, `e137b84e`, `ae96fbb6`, `3db1659a`). Plano pai: `busca-rapida-paralela-e-suficiencia-plan.md`.

Três defeitos de código, um por fase. A ordem é a do retorno: C1 fecha a maior perda (resposta sem o dado que estava na página lida), C2 fecha um furo de classe no teto, C3 é a mais barata.

Revisão de 11/12 (conferência no código antes de implementar):
- **C1:** o corte por linha também esconderia a 2ª ocorrência numa página sem quebra de linha. Linha longa vira um trecho por ocorrência. `offset` passa a contar caracteres da visão em linhas.
- **C2:** o E2E dos notebooks (70277d42) mostrou que o furo não é só do teto de web: o passo parou por rodadas sem avanço, o verificador de promessa leu "faltam os preços" como promessa e o passo 2 fez mais 24 rodadas. A marca vale para toda parada decidida pelo código. E há uma segunda porta. As passadas corretivas do mesmo turno e a retomada do Mac recriam `encerrar_por_teto_web = False`, e cada uma ainda faz uma rodada de web depois do teto. A marca vai para o `_EstadoDoLaco`.
- **C3:** os nomes de 21621 e 21623 foram conferidos e as outras moedas da PTAX entram juntas. O item "erro com a lista de séries" já existia e saiu do plano.

## C1: grep do `output_query` mostra só a 1ª ocorrência

**Caso.** "pesquisa 3 notebooks até R$ 4 mil" (`3db1659a`, turno 2): 21 rodadas, 55 s, tabela sem preço. O preço do ASUS (**R$ 3.948,95**, até 12x sem juros) estava na página lida e guardada (`saida-servidor:0f88c761…`), no caractere 32.004 de 35.916. O modelo fez 6 `output_query` com `grep: 'R\$|preço|…'` e recebeu sempre o mesmo trecho, o topo da página.

**Mecanismo** (`core/workbench/saidas_servidor.py`, `_recortar`):
1. O grep acha a **primeira** ocorrência e devolve uma janela a partir dela (`achado.start() - limite // 4`, até `limite` caracteres). As outras ocorrências só aparecem paginando com `offset`, e o modelo mandou `offset: 0` todas as vezes.
2. O corpo é `json.dumps(indent=2)`: o texto da página é **uma linha só**, com `\n` escapado. Então nem `lines=` ajuda: a página inteira é a linha 3.
3. Na Amazon, a 1ª ocorrência de "R$" é a faixa do seguro ("Faixa de R$3800,01 até R$4000"), e o preço fica numa tabela no fim do texto.

O grep do sandbox (`grep -n -E -m N`) devolve todas as linhas que casam. O do servidor não, e o modelo usa os dois do mesmo jeito.

**Correção.**
1. **Visão em linhas** da saída guardada. O corpo é decodificado e cada campo vira `caminho: valor`, por exemplo `results[2].snippet: …`. Um texto com quebras vira `caminho:` seguido das suas linhas reais. Se o JSON não decodificar, valem as linhas do corpo como estão. `grep`, `lines` e a leitura sem argumento usam a mesma visão. Por isso dá para ampliar o contexto de um achado com `lines`. O `offset` conta caracteres da visão.
2. **`grep` devolve um trecho por ocorrência**, com o número da linha, como `grep -n`:
   - uma linha de até `[tool_output] grep_trecho_chars` vai inteira;
   - uma linha maior vira uma janela desse tamanho em volta de cada ocorrência. Ocorrências que caem na mesma janela saem juntas. Assim uma página sem quebra de linha não esconde a 2ª ocorrência;
   - vão até `grep_max_trechos` trechos, sem passar de `limite` caracteres no total;
   - quando passa do teto, a resposta diz quantas ocorrências sobraram e qual `offset` usar.
3. A descrição de `output_query` em `core/workbench/tools.py` diz que o grep devolve as linhas que casam, como o do sandbox, e que `lines` amplia um achado.

**Testes** (`tests/test_saidas_tools_servidor.py`):
- um corpo com uma página de uma linha só e "R$" no topo e no fim, como a da Amazon. O grep precisa devolver as duas ocorrências;
- uma página sem nenhuma quebra de linha (texto de 35 mil caracteres): um trecho por ocorrência;
- `lines` na visão, teto de trechos, JSON inválido e `offset` depois do teto.

**Onde mais isso morde:** toda leitura grande guardada no servidor (`web_fetch`, `web_search`, `email_*`, `file_read`, `data_get`). O P11 da régua (iPhone 17: 4 `output_query`, 3 vazias) é da mesma família.

Fica registrado, sem correção aqui:
- **O grep do sandbox** devolve a linha inteira. Num arquivo de uma linha só (JSON ou HTML minificado), essa linha volta inteira, é guardada de novo e o modelo vê só o começo. Para JSON, o caminho ali é o `jq`.
- **A prévia** que vai no lugar do resultado (`prompt_preview`) continua sendo o começo do JSON.

## C2: a autocontinuação reabre a web depois do teto

**Caso.** "resultados da última rodada do Brasileirão" (`ae96fbb6`, turno 2): bateu o teto de 4 rodadas e respondeu "não consegui". Depois emitiu `[[HANDOFF:continuar]] vou tentar outras fontes`. O passo 2 buscou mais e bateu o teto de novo. Total: 10 rodadas, 6 buscas, 36 s e **duas respostas finais**.

**Mecanismo.** A conta `rodadas_web` mora em `_EstadoDoLaco`, que `_estado_do_laco` só reaproveita na retomada do Mac (o mesmo `_operation_turn_id` e passos do cliente). O passo de autocontinuação começa sem passos, então ganha um estado novo e a conta volta a zero. O teto foi feito para terminar oferecendo aprofundar (`AVISO_FIM_POR_TETO_WEB`): quem decide se continua é o usuário, não o modelo.

O furo é o mesmo que já foi fechado para o recall (`_recall_parou_no_teto`, fai_20261205_jzy6): o turno que parou num teto não pode se autocontinuar.

**Segunda porta (achada na revisão).** `encerrar_por_teto_web` é uma variável local de `_run_cognitive_tool_loop`. As passadas corretivas do mesmo pedido recebem o mesmo estado (`rodadas_web` continua), mas recomeçam com o teto desligado. São elas:
- anti-promessa de entrega;
- agenda sem tool;
- saída cortada sem consulta;
- a retomada depois do Mac.

Cada uma ganha todas as tools de volta e faz pelo menos uma rodada de web antes de o teto disparar de novo.

**Correção.**
1. Toda parada que o código decide marca o pedido em `_EstadoDoLaco.paradas`: `web` (teto de rodadas com web da pergunta), `sem_avanco` (rodadas seguidas sem dado novo), `liberacao` (pedido de liberação aberto) e `suficiencia` (juiz). O estado já chega ao ponto do `_allow_self`, no mesmo `_handle_direct_response`. O teto de rodadas (`fim_do_loop["teto"]`) fica de fora: ele cria a continuação de propósito.
2. Uma passada que começa com `web` na marca não recebe as tools que leem a web (`pode_ler_a_web`, ao lado de `leitura_da_web` em `core/agent/repeticao.py`). As outras ficam, e a passada corretiva faz o trabalho dela: `output_query` na saída cortada, `file_save`, `schedule_create`. Se não sobrar nenhuma, a passada vai sem tools, com o `AVISO_FIM_POR_TETO_WEB`.
3. `_recall_parou_no_teto` vira `_parou_num_teto(tool_trace, estado)`, que devolve qual parada encerrou o pedido (`recall`, vindo do trace, ou uma das quatro acima). Ele fecha as mesmas portas:
   - o bloco escrito pelo modelo (`extract_handoffs(allow_self=False)`);
   - o verificador de promessa;
   - a continuação do teto de rodadas;
   - a promessa pendurada na retomada.

   O evento "Parada — sem autocontinuação" vai para o diário, dizendo qual parada foi.
4. Conferido: a troca de fonte não reabre a web dentro da passada, porque `round_tools` fica `None`. O verificador de promessa fica fechado pelo `_allow_self`. O pedido seguinte dele ("aprofunda") começa uma conta nova, e é isso mesmo que se quer.

**Testes:**
- pergunta com teto de web + `HANDOFF:continuar`: o handoff é descartado e o turno termina com uma resposta só;
- sem o teto, a autocontinuação segue funcionando;
- passada nova com o estado marcado: sem `web_search`/`web_fetch`, com `output_query`;
- rodadas sem avanço + resposta com cara de promessa: o verificador de promessa não roda (e roda sem a parada). Os dois testes de turno inteiro falham sem a correção.

## C3: euro (e outras moedas) fora de `neo_dado_oficial`

**Caso.** "quanto tá o dólar e o euro hoje em reais?" (`e137b84e`, turno 2): 7 rodadas, 23 s, 2 chamadas repetidas do dólar e "não consegui confirmar o euro". É a 2ª vez: a régua de 10/12 teve o mesmo resultado.

**Mecanismo.** O `CATALOGO` de `core/conectores/dados_oficiais.py` só tem `dolar_ptax` como câmbio. Sem a série, o modelo repete a única que existe e cai numa busca na web que não traz cotação lida.

**Correção.** A classe é "moeda com cotação oficial fora do catálogo". Por isso entram todas as moedas que o BCB publica na PTAX, não só o euro. Os códigos foram conferidos em 11/12, valor a valor: a série do SGS contra a `CotacaoMoedaPeriodo` da API PTAX (Olinda), nos fechamentos de 08 e 09/12. Todas são de venda; o código seguinte de cada uma é o de compra.

| Chave | SGS | Moeda (PTAX) |
|---|---|---|
| `euro_ptax` | 21619 | EUR |
| `iene_ptax` | 21621 | JPY |
| `libra_ptax` | 21623 | GBP |
| `franco_suico_ptax` | 21625 | CHF |
| `coroa_dinamarquesa_ptax` | 21627 | DKK |
| `coroa_norueguesa_ptax` | 21629 | NOK |
| `coroa_sueca_ptax` | 21631 | SEK |
| `dolar_australiano_ptax` | 21633 | AUD |
| `dolar_canadense_ptax` | 21635 | CAD |

A unidade sai como "R$ por euro" (e assim por diante). Os apelidos (`euro`, `eur`, `libra`, `iene`…) só valem em chamada direta: para o modelo, o `enum` do schema já limita às chaves. A descrição da tool e os comentários do `neo.toml` e do `ajustes.py` passam a dizer "câmbio PTAX" com as moedas.

Já existia e saiu do plano: a série fora do catálogo é recusada com a lista das chaves, pelo validador (`enum`) e por `Conectores.dado` (`series`), com teste em `test_serie_desconhecida_lista_as_que_existem`.

**Testes** (`tests/test_conectores.py`): resolução por chave e apelido das moedas novas, unidade no texto e o `enum` da tool com as chaves.

## Resultado (11/12, em prod, sem commit)

Suíte do neo-core na cópia: 8.526 passam, as mesmas 6 falhas e 10 erros da base (`test_conversation_shadow` e testes que leem arquivo fora do neo-core). E2E pelo desktop, `gpt-6-luna`:

| Pergunta (sessão) | Antes | Depois |
|---|---|---|
| dólar e euro (`6d7ece09`) | 7 rodadas, 23 s, sem o euro | 2 rodadas, 4 s, `dolar_ptax` e `euro_ptax` em lote. Dólar R$ 5,7344 e euro R$ 6,1834 do BCB |
| "e a libra?" (mesma) | — | 2 rodadas, `libra_ptax`, R$ 7,4163 |
| Brasileirão (`72d63169`) | 10 rodadas, 36 s, 2 respostas finais | 5 rodadas, 21 s, 1 resposta. Teto de web e "Parada — sem autocontinuação" no diário |
| notebooks (`70277d42` com C1, `99efd036` com C2 geral) | 21 rodadas, 55 s, sem preço | `70277d42`: 36 rodadas em 2 passos, 113 s (parada por falta de avanço, e o verificador abriu o passo 2). `99efd036`: 12 rodadas, 1 passo, 35 s |
| iPhone 17 (`94770012`) | 4 `output_query`, 3 vazias | 6 rodadas, preço de R$ 7.998,84, sem passo extra |

O que o E2E **não** provou:
- **C1 com preço na página.** Os greps do E2E vieram numerados (`1:`, `3:`, `28:`), mas as páginas da VAIO que o modelo guardou não têm "R$" no texto lido (0 ocorrências, conferido no container). A página da ASUS (`B0F4M66XWL`) tem 23: o mesmo `grep` devolveu 12 trechos numerados, com a tabela de parcelas. Nenhuma das duas rodadas guardou e consultou a da ASUS, e a tabela de preços dos notebooks continua sem sair. A causa agora é a fonte (a Amazon serve a VAIO sem preço), não a consulta.
- **O R$ 3.948,95** do caso de origem: a página mudou, e o preço lido hoje da ASUS é outro (R$ 5.230,66).

## Fora deste plano

- **Recência sem data** (fai_20261211_y3x2): o "último jogo do Flamengo" foi respondido com o placar da Supercopa de fevereiro, que estava no texto lido. A classe é afirmar "último/atual/hoje" sem a data do evento na fonte. Vai com fai_20261210_juny para a frente de fidelidade à fonte, que pede um desenho próprio.
- **Versões:** o `neo_codigo_versoes` devolveu o cliente npm legado para "elasticsearch", e o turno parou sem buscar a versão do servidor. Fica registrado, sem correção aqui.

## Teste depois das três fases

Pelo desktop, uma conversa por pergunta, conferindo no diário:

| Pergunta | Esperado |
|---|---|
| "pesquisa 3 notebooks até R$ 4 mil e me faz uma tabela comparando" | O ASUS com R$ 3.948,95 (se ainda estiver nesse preço). Os indisponíveis marcados como indisponíveis. O `output_query` com grep devolve várias linhas numeradas |
| "quanto custa o iPhone 17 na Amazon?" | Preço tirado da página lida, não só do snippet |
| "quais os resultados da última rodada do Brasileirão?" | Uma resposta só. No máximo 4 rodadas com web. Sem "Pipeline Handoff → continuar". Se houver, "Parada — sem autocontinuação" no diário |
| "quanto tá o dólar e o euro hoje em reais?" | Os dois do BCB em ≤3 rodadas, sem web |
| "e a libra?" (mesma conversa) | Do BCB, sem web |
| "quanto tá o franco suíço?" (conversa nova) | Do BCB, sem web |
