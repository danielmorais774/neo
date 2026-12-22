# Régua da pesquisa na web

Saída da régua de [pesquisa-web-implementacao-plan.md](pesquisa-web-implementacao-plan.md). A F1 fechou a linha de base; as F3, F5 e F7 acrescentam colunas sem mudar o corpus.

- **Corpus:** [tests/replay/pesquisa/corpus.json](../tests/replay/pesquisa/corpus.json) v1, com 4 pedidos do §1 do [plano-base](gpt-researcher-neo-plan.md) e os critérios escritos antes de rodar.
- **Script:** [scripts/regua_pesquisa.py](../scripts/regua_pesquisa.py). Conferência em [core/pesquisa/conferencia.py](../core/pesquisa/conferencia.py).
- **Rodadas gravadas:** [tests/replay/pesquisa/linha_de_base_2026-12-01/](../tests/replay/pesquisa/linha_de_base_2026-12-01/). O modo `reconferir` refaz a conferência sobre elas sem gastar motor.

## Como rodar

```bash
docker exec -w /app neo-core python scripts/regua_pesquisa.py inline --rodadas 3 --modelo cx/gpt-6-luna
docker exec -w /app neo-core python scripts/regua_pesquisa.py v2 --rodadas 3 --concorrencia 2
docker exec -w /app neo-core python scripts/regua_pesquisa.py resumo
```

O `inline` passa pelo uvicorn: salvar um `.py` do neo-core no meio mata o turno. O `v2` roda no próprio processo e não sofre com isso.

## Linha de base (01/12/2026, entre 01:55 e 02:15 UTC)

Dois caminhos:
- **inline:** o turno normal de chat, conversa nova por rodada, modelo `cx/gpt-6-luna`. P1 e P2 rodam na conta de teste. P3 e P4 rodam na conta do Daniel, que tem o cadastro de notícias (ver o `historico` do corpus).
- **v2:** o Deep Research v2 em modo quick, com `deepseek/deepseek-v4-flash@baidu` no volume e na redação (papéis do painel).

| caminho | pedido | rodadas ok | tempo até a entrega, mediano / pior (s) | chamadas LLM | tokens (entrada + saída) | fontes citadas | links citados que o motor não viu | números conferidos na fonte |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| inline | P1 Kafka × RabbitMQ | 3/3 | 6,2 / 8,9 | 1 | n/d | 0 | 0/0 | 0/0 |
| v2 | P1 | 2/3 | 195,4 / 200,3 | 22 | 101 mil | 2,5 | 0/5 | 0/0 |
| inline | P2 Revolução Industrial | 3/3 | 7,4 / 7,5 | 1 | n/d | 0 | 0/0 | 0/0 |
| v2 | P2 | 2/3 | 228,6 / 230,3 | 26 | 154 mil | 2,5 | 1/5 | 0/0 |
| inline | P3 Notícias do dia sobre AI | 3/3 | 10,6 / 58,3 | 1 | n/d | 6 | 0/18 | 87/87 |
| v2 | P3 | 2/3 | 227,1 / 242,3 | 23 | 125 mil | 2,5 | 0/5 | 46/49 |
| inline | P4 Notícias de IA dos nossos sites | 3/3 | 9,0 / 10,2 | 1 | n/d | 6 | 0/18 | 87/87 |
| v2 | P4 | 2/3 | 197,1 / 245,1 | 18 | 92 mil | 1 | 1/2 | 12/12 |

- **Tokens do inline:** o session log não registra uso por chamada, por isso "n/d". O proxy da F2 passa a contar.
- **Custo do v2:** a chave da OpenRouter gastou US$ 0,38 no dia, quase tudo nas 12 pesquisas da régua. Dá uns US$ 0,03 por pesquisa quick (estimativa).
- **A 3ª rodada do v2 falhou nos quatro pedidos.** A chave da OpenRouter bateu no limite total no meio dela (`fai_20261201_pjg7`). P3 e P4 deram 403. P1 e P2 saíram "concluídos" com 40 e 57 palavras (só título e fontes), e a régua conta esses como falha.
- **"Números conferidos"** = números de linhas que citam fonte, encontrados no texto atual da fonte citada, relida com o fetch do Neo.

### Critérios automáticos

| critério | inline | v2 |
| --- | ---: | ---: |
| P1.c2 Compara retenção e replay | 3/3 | 2/2 |
| P1.c3 Compara ordenação e consumo | 3/3 | 2/2 |
| P1.c4 Compara roteamento e operação | 1/3 | 2/2 |
| P1.c5 Cita a documentação dos dois projetos | **0/3** | **0/2** |
| P2.c1 Texto conciso em português (até 600 palavras) | 3/3 | 0/2 |
| P2.c2 Situa o período | 3/3 | 1/2 |
| P2.c3 Situa a origem na Grã-Bretanha | 3/3 | 1/2 |
| P2.c5 Cita fontes institucionais ou acadêmicas | **0/3** | 1/2 |
| P3.c1 Até cinco acontecimentos distintos, com link | 0/3 (6 itens) | 0/2 (relatório corrido) |
| P4.c1 Usa matérias das fontes cadastradas | 3/3 | 0/2 |
| P4.c2 Fica dentro das fontes selecionadas | 3/3 | 0/2 |

### Critérios manuais (lidos em 01/12)

| critério | inline | v2 | o que pesou |
| --- | ---: | ---: | --- |
| P1.c1 Quando o Kafka vence e quando o RabbitMQ se encaixa | 3/3 | 2/2 | Os dois dizem; o inline em uma frase ("RabbitMQ costuma ser melhor para filas de tarefas e roteamento") |
| P2.c4 Transformações tecnológicas, econômicas e sociais | 3/3 | 0/2 | v2 r1 foi só "transformações políticas e urbanas"; r2, causas e historiografia |
| P3.c2 Título, data e link por item | 0/3 | 0/2 | A edição põe a data só no cabeçalho; o v2 escreve relatório corrido |
| P3.c3 Dia civil do usuário | 3/3 | **0/2** | O v2 escreveu "1º de dezembro de 2026" (data UTC) às 22h de 30/11 em Brasília |
| P3.c4 Avisa quando o material é insuficiente ou sem data | 0/3 | 1/2 | — |
| P4.c3 Explicita lacunas | 0/3 | 2/2 | O v2 aponta lacunas, mas de uma leitura errada do pedido (ver abaixo) |

## O que a linha de base diz

1. **Comparação e síntese saem de memória.** No inline, P1 e P2 vêm em 6 a 9 s, com conteúdo bom e **nenhuma fonte**: o cérebro não chama `web_search` para conhecimento estável. É exatamente o que P1.c5 e P2.c5 cobram. O motor novo precisa trazer fonte sem virar uma espera de minutos, e esse é o alvo do portão da F7.
2. **Notícias no inline são rápidas e conferem.** O `noticias_resumo` entrega a edição guardada em 5 a 10 s (58 s quando gera uma nova): 6 itens, todos de sites cadastrados, 87/87 números presentes na fonte. Falta o formato do §1: até 5 itens, data por item e aviso de lacuna.
3. **O v2 quick é lento, caro e desvia.** São 3 a 4 minutos, cerca de 22 chamadas e 100 a 150 mil tokens por pesquisa, com 1 a 2,5 fontes citadas. Desvios observados:
   - outline fora do pedido (P2);
   - data em UTC no lugar do dia do usuário (P3);
   - "nossos sites" entendido como "os sites da organização", com uma fonte fora do cadastro e título em inglês ("AI News Coverage from Our Websites") (P4);
   - 2 de 17 links citados que ele não tinha visto.
4. **Classe a herdar no desenho novo: falha que vira sucesso.** Quando a redação do v2 falha, o pipeline degrada calado e entrega um relatório vazio como concluído. A conferência da F5 recusa relatório sem corpo.
5. **Defeitos registrados:**
   - `fai_20261201_rjbn`: o `noticias_resumo` é oferecido a quem não tem cadastro, e o job morre em 1 s;
   - `fai_20261201_pjg7`: a chave da OpenRouter no limite total.

## F3: GPT Researcher no `neo-research` (01/12/2026, ~03:30 UTC)

Caminho `gptr`: GPT Researcher 0.17.0 no contêiner sem internet, com o retriever e o proxy de LLM do Neo (F2) e o prompt de relatório do Neo (`core/pesquisa/prompts.py`, até 400 palavras). Os modelos são os papéis do Deep Research (`deepseek/deepseek-v4-flash@baidu`). Rodadas em [tests/replay/pesquisa/f3_2026-12-01/](../tests/replay/pesquisa/f3_2026-12-01/).

| pedido | caminho | rodadas ok | tempo mediano / pior (s) | chamadas LLM | tokens (entrada + saída) | fontes citadas | links citados que o motor não viu | números conferidos na fonte |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| P1 Kafka × RabbitMQ | **gptr** | 3/3 | **33 / 42** | 3 | 12 mil | 4 | 0/11 | — |
| | inline | 3/3 | 6 / 9 | 1 | n/d | 0 | 0/0 | — |
| | v2 | 2/3 | 195 / 200 | 22 | 101 mil | 2,5 | 0/5 | — |
| P2 Revolução Industrial | **gptr** | 3/3 | **33 / 42** | 3 | 11 mil | 5 | 0/14 | **7/7** |
| | inline | 3/3 | 7 / 8 | 1 | n/d | 0 | 0/0 | — |
| | v2 | 2/3 | 229 / 230 | 26 | 154 mil | 2,5 | 1/5 | — |
| P3 Notícias do dia sobre AI | **gptr** | 3/3 | **27 / 30** | 3 | 11 mil | 2 | 0/7 | **8/8** |
| | inline | 3/3 | 11 / 58 | 1 | n/d | 6 | 0/18 | 87/87 |
| | v2 | 2/3 | 227 / 242 | 23 | 125 mil | 2,5 | 0/5 | 38/39 |
| P4 Notícias de IA dos nossos sites | **gptr** | **1/3** | 24 | 3 | 10 mil | 2 | 0/2 | — |
| | inline | 3/3 | 9 / 10 | 1 | n/d | 6 | 0/18 | 87/87 |
| | v2 | 2/3 | 197 / 245 | 18 | 92 mil | 1 | 1/2 | 12/12 |

| critério | gptr | inline | v2 |
| --- | ---: | ---: | ---: |
| P1.c1 Quando o Kafka vence e quando o RabbitMQ se encaixa (manual) | 3/3 | 3/3 | 2/2 |
| P1.c2 Retenção e replay | 3/3 | 3/3 | 2/2 |
| P1.c3 Ordenação e consumo | 3/3 | 3/3 | 2/2 |
| P1.c4 Roteamento e operação | **3/3** | 1/3 | 2/2 |
| P1.c5 Documentação dos dois projetos | 0/3 | 0/3 | 0/2 |
| P2.c1 Conciso, em português, até 600 palavras | 3/3 | 3/3 | 0/2 |
| P2.c2 Período | 3/3 | 3/3 | 1/2 |
| P2.c3 Origem na Grã-Bretanha | 3/3 | 3/3 | 1/2 |
| P2.c4 Transformações tecnológicas, econômicas e sociais (manual) | 3/3 | 3/3 | 0/2 |
| P2.c5 Fontes institucionais ou acadêmicas | **3/3** | 0/3 | 1/2 |
| P3.c1 Até 5 acontecimentos, com link | **3/3** | 0/3 | 0/2 |
| P3.c2 Título, data e link por item (manual) | **3/3** | 0/3 | 0/2 |
| P3.c3 Dia civil, ontem não vira hoje (manual) | **3/3** | 3/3 | 0/2 |
| P3.c4 Avisa quando falta material (manual) | **3/3** | 0/3 | 1/2 |

- **O portão da F3 passou.** A regra era mediana até 2× a do v2 quick e relatório com citação. O GPT Researcher fica em ~30 s, cerca de 6× mais rápido que o v2, com 3 chamadas de LLM em vez de 22 e ~11 mil tokens em vez de 100 a 150 mil. Cita em todo relatório, e nenhum link citado ficou fora do que o retriever entregou.
- **Custo:** a chave da OpenRouter gastou US$ 0,42 a mais no dia durante a F3, nos testes e nas rodadas, cerca de 30 pesquisas no total. Dá menos de US$ 0,02 por pesquisa. O `custo_estimado_usd` do SDK usa tabela de preço da OpenAI e não vale para o Neo; a conta certa é a do proxy.
- **P1.c5 (documentação oficial) continua 0/3 nos três caminhos:** a busca não traz `kafka.apache.org` nem `rabbitmq.com`. Fica para a F10 (retriever priorizando a documentação a partir dos metadados do pacote).
- **P4 ("nossos sites") falha em 2 de 3:** a busca filtrada pelos hosts do cadastro acha de 0 a 3 matérias. É o que a F6 resolve com a coleta do cadastro. Hoje o chat normal responde isso pela edição guardada.
- **P3 cita só 2 fontes** porque, às 00h30, as notícias das últimas 24 horas eram poucas, e o relatório disse isso. A data por item ainda vem do texto da página; a F5/F6 confere contra o `published_at` do diário.
