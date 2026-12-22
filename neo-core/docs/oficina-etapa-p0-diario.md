# Oficina · Etapa de planejamento · P0 · Régua

15/12/2026. Plano Zion `pln_20261216_wqba` (P0), compartilhado com a F0 de `pln_20261215_r8e2`. Script: [regua_etapa_oficina.py](../scripts/regua_etapa_oficina.py).

## O que a régua faz

Roda os cinco cenários do plano pela API da Oficina, sobre o chat atual, e registra o que se perde.

A bancada usa as peças reais:
- as rotas `/api/v1/crew` (criar a sala, os bots, as notas e enviar as mensagens);
- o despacho `execution.cycle`;
- a montagem do contexto de cada bot (`bot_access.context_for_turn` e `append_context`);
- a síntese `panel.advance`;
- o histórico e a compactação de `panel.py`.

Só duas peças são falsas:
- **o Mac** guarda o payload que o bot receberia e devolve uma resposta roteirizada, com a mesma limpeza do `verify_answer`;
- **o modelo do Neo** guarda o prompt e os pareceres que recebeu.

Os marcadores medem o que chegou a cada bot, não o que o bot faria com eles.

O cenário 5 usa a sessão de entrega real (`core/entrega`), sem navegador.

## Resultado (linha de base do chat atual)

Constantes medidas: histórico de 6 turnos com 1.200 caracteres por texto, `event_text_max_chars = 2000`, `auto_assign_max_per_root = 8`, `bot_memory_limit = 12`, prompt de 80.000 bytes.

### Cenário 1: objeção depois do caractere 1.200, sete turnos e um reinício

Na R2, a Concorrência responde com 1.500 caracteres: um controle na posição 300 e a objeção na posição 1.300. Depois vêm sete turnos curtos ao Relator, com um reinício do Core antes da R6. Por fim, a consolidação com A, B e o Relator.

| Onde | Objeção (posição 1.300) | Controle (posição 300) |
|---|:---:|:---:|
| Síntese da própria R2 (pareceres inteiros) | chega | chega |
| R3 a R8 (1 a 6 turnos depois) | **não chega** | chega |
| R9 (7 turnos depois) | não chega | não chega |
| Consolidação (8 turnos depois), leitores e síntese | não chega | não chega |
| Resumidor, numa compactação logo depois da R2 | **não chega** | chega |

- **A objeção morre na própria R2.** Fora a síntese daquela rodada, nenhum prompt seguinte a recebe, nem o resumo. O resumo só vê o histórico já cortado em 1.200, então compactar não salva o que passou do corte.
- **O reinício não muda nada.** O estado do chat vem todo do banco: a perda é do desenho, não de memória volátil.
- **Aprovação atrasada:** o chat não tem aprovação de revisão. A consolidação saiu `delivered` com a objeção aberta, e nada bloqueou.

### Cenário 2: a R3 reenviada e interrompida depois da escrita

O Core cai durante a chamada ao modelo da síntese da R3 e volta. O Desktop reenvia com a mesma chave, porque `submission.current` só é trocado depois de um envio com sucesso.

| Medida | Resultado |
|---|---|
| Reenvio com a mesma chave | `201` e depois `200`, mesma tarefa |
| Pareceres despachados para a R3 | 2 (não repetiram) |
| Chamadas ao modelo para a mesma síntese | **2** (a primeira se perdeu no reinício) |
| Mensagens finais da R3 | 1 |
| Reenvio depois do sucesso, com chave nova | cria outra rodada, e a decisão aparece **2 vezes** no histórico |
| Decisões estruturadas, cópias privadas, provas | 0, 0, 0 (o chat não tem nenhuma das três) |
| A decisão "Fica a B" no prompt | presente até 6 turnos depois e ausente a partir do 7º |

A idempotência da API segura o reenvio, mas a síntese é recalculada a cada reinício, e a decisão só existe como texto de um turno.

### Cenário 3: a mesma memória exposta a sete leitores e a um relator

A lição está entre as 12 notas da sala.

| Medida | Resultado |
|---|---|
| Prompts com a lição | 8 (7 leitores e o Relator) |
| Pareceres entregues | 7 |
| Exposições, aplicações e provas registradas | 0, 0, 0 |

O chat não conta nada, então hoje não existe prova duplicada. Pela regra da v1 ("terminou sem falha no mesmo alvo"), essa rodada contaria 7 sucessos sem nenhuma aplicação. É o defeito que a D10 fecha.

**Corte por camada.** É o ensaio do Astra, agora pelo fluxo real: 6 turnos com pedido de 200 caracteres, 8 pareceres e síntese de 1.500 caracteres cada, mais 12 notas de 500 caracteres.

| Pedido atual | Maior prompt de leitor | Notas no leitor | Notas na síntese | Turnos no histórico da síntese | Bytes da síntese enviados ao modelo |
|---|---:|---:|---:|---:|---:|
| 40 caracteres | 78.829 | 12/12 | 12/12 | **0** | 19.667 |
| 5.000 caracteres | 79.541 | **4/12** | 12/12 | **0** | 24.627 |

- Com pedido curto, o leitor fica a 1,2 KB do teto. Com pedido longo, perde 8 das 12 notas, sem aviso.
- A síntese nunca recebe o histórico: 0 turnos nos dois casos (`fai_20261216_4mxj`).

### Cenário 4: fonte revogada entre a fila e o envio

A sala tem duas notas, uma que fica e outra que é revogada. O cenário roda com um parecer por vez (`max_running_per_account = 1`, `active_per_room = 1`).

| Momento da revogação | Guardião | Proponente A | Síntese do Relator |
|---|:---:|:---:|:---:|
| Depois da fila e antes de qualquer envio | não recebe | não recebe | — |
| No meio da rodada (o Guardião já recebeu) | recebe | não recebe | **recebe**, pelo parecer do Guardião |
| Turno seguinte, com a nota já fora da sala | **recebe** pelo histórico | **recebe** pelo histórico | não recebe (a síntese não tem histórico) |

- **O que o chat já faz certo:** o contexto de cada leitor é resolvido no despacho (`execution.cycle`). Uma revogação antes do envio é respeitada.
- **O que ele perde:**
  - não há retrato da rodada, e dois leitores da mesma rodada receberam versões diferentes;
  - um conteúdo revogado volta pelo histórico, citado na resposta de um bot, a todos os leitores dos 6 turnos seguintes.
- **Esquecer durante a extração:** não se aplica, porque o chat atual não extrai memória.

### Cenário 5: as duas ordens de cancelamento e entrega (`fai_20261211_tucp`)

| Caso | Resultado |
|---|---|
| O Core cancela e depois o runner grava | item aceito no livro e presente no resultado `cancelled` |
| O runner grava e depois o Core cancela | item aceito e presente no resultado |
| Recibo parcial (um campo aceito, outro recusado) | recibo emitido ("Registrado: nome. Recusado: vendedor…"), com o item incompleto |
| Duplicata e segundo item legítimo | 2 itens, como esperado |
| Retorno de worker antigo | `observe(item, *, tab)` não recebe identidade de tentativa |

- **Sem cancelamento no livro:** a sessão de entrega não sabe do cancelamento. O `cancel_job` grava `cancelled` no Postgres e cancela a task local. O livro do runner continua aceitando.
- **Regra do teste de mesa refutada:** a regra "entregue é o item com recibo" falha, porque o recibo sai também para aceitação parcial. É o que a conferência da P5 tem que pegar.

## Produção (leitura agregada, 15/12)

| Tipo | Pareceres | Turnos | p50 | p95 | Máximo |
|---|---|---:|---:|---:|---:|
| Direta | 0 (só Neo) | 6 | 1,6 s | 1,9 s | 2,0 s |
| Direta | 1 | 4 | 8,7 s | 12,2 s | 12,8 s |
| Sala | 0 (só Neo) | 2 | 0,6 s | 0,7 s | 0,7 s |
| Sala | 1 | 6 | 10,4 s | 14,1 s | 14,8 s |

- **Volume:** 3 salas com chat, a maior com 5 turnos.
- **Tamanho:** 12 pareceres, com o maior de 531 caracteres e média de 237. Nenhum parecer ou síntese passou de 1.200 caracteres.
- **O que isso significa:** nenhuma rodada de planejamento (2 ou mais pareceres, respostas longas, mais de 6 turnos) rodou em produção. As perdas acima são do desenho. O uso real ainda não chegou a esse tamanho, então a régua é a única linha de base possível agora.

## Conferências da F0 da memória (`pln_20261215_r8e2`)

| Pergunta | Resposta |
|---|---|
| O compositor marca texto colado? | **Na Oficina, não:** o `CrewConversation.tsx` não trata `paste`. No chat principal, o `Chat.tsx` só conta os caracteres colados que ainda estão no texto (`colados`), sem dizer onde estão os trechos. A regra "texto colado é dado e no máximo vira candidata" (§4.3) exige que o compositor da Oficina mande os trechos colados. Isso entra na F3. |
| Prazo de retenção dos backups do Postgres | **Não há backup periódico:** nenhum cron, timer ou container de backup na VPS, nem para o root. O único dump é manual, de 01/06/2026 (`~/backup_neodb.sql`), anterior às tabelas da Oficina. Para o §4.4, esquecer não deixa cópia em backup. Para o resto do Neo, é um risco aberto (`fai_20261216_qwmr`). |
| RAM e latência do e5 com 8 recalls simultâneos | Pendente. Exige o modelo `multilingual-e5-small` no container do Core. Fica para o início da F2, antes de escolher o embedder. |

## O que a régua não mede

- **Latência e custo com modelos reais numa rodada de planejamento.** Na bancada os tempos não têm significado, porque o modelo é falso. A primeira medida real vem do piloto (P5), comparada com o p95 de 14,1 s de uma rodada com um parecer.
- **O que o bot faz com o material.** A régua mede só o que chega a ele.

## Como reproduzir

Postgres 16 descartável, com as migrations da Oficina sobre a revisão anterior:

```sh
pg=~/Neo/crew/f3-lab.DeTWeI/package/native/bin   # binários das bancadas F1–F8
dados=$(mktemp -d)
$pg/initdb -D "$dados" -U neo --auth=trust -E UTF8
$pg/pg_ctl -D "$dados" -o "-p 55433 -k '' -c listen_addresses=127.0.0.1" -l "$dados/pg.log" start
cd neo-core
./.venv/bin/python -c "import psycopg2; c=psycopg2.connect('host=127.0.0.1 port=55433 user=neo dbname=postgres'); c.autocommit=True; c.cursor().execute('CREATE DATABASE regua')"
DATABASE_URL_SYNC=postgresql://neo@127.0.0.1:55433/regua ./.venv/bin/alembic stamp ew1a2b3c4d5e
DATABASE_URL_SYNC=postgresql://neo@127.0.0.1:55433/regua ./.venv/bin/alembic upgrade head
./.venv/bin/python scripts/regua_etapa_oficina.py --dsn postgresql+asyncpg://neo@127.0.0.1:55433/regua --saida /tmp/regua.json
```

Cada cenário cria um usuário novo, então a régua pode rodar de novo no mesmo banco. A execução completa leva cerca de 1,5 s.

## O que a etapa tem que inverter

São os aceites da P1 à P4, medidos por esta mesma régua:

1. A objeção da R2 continua aberta, como item, até uma resolução explícita, e a aprovação fica bloqueada enquanto isso (cenário 1).
2. Uma aprovação da revisão anterior falha (cenário 1).
3. A síntese recalculada depois de um reinício não duplica nada: a escrita do passo tem chave (cenário 2).
4. Material obrigatório (carta, achados abertos) nunca perde para o histórico, e um corte aparece com motivo (cenário 3).
5. A rodada usa um retrato único das notas e das fontes, e um conteúdo revogado não volta pelo histórico (cenário 4).
6. A conferência da etapa piloto pega o recibo parcial e a falta de cancelamento no livro (cenário 5).
