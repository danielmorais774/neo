# Revisão: arquivos do pedido e liberações no desktop

Revisão de 06/12/2026 do plano [arquivos-do-pedido-e-liberacoes-plan.md](arquivos-do-pedido-e-liberacoes-plan.md) (Zion `pln_20261206_btjx`).

Fontes conferidas:
- o código citado pelo plano;
- o diário da sessão `6d398b86-5f26-475c-90f0-f4c2de909e4f`, interação 2, lido no container em modo só leitura;
- a tabela `release_request` dessa sessão;
- o `app.log` do `[release]`.

Este texto não reproduz conteúdo de e-mail, nome de arquivo pessoal nem valor de dado pessoal.

## Decisões do Daniel (06/12)

| | Decisão | Consequência no plano |
|---|---|---|
| D1 | Corrigir a causa no código antes de criar o registro novo, usando **sha256** como identidade do conteúdo. | A F1 vira "causa no código + guarda por sha". O registro persistente novo só entra se a medição depois da F1 pedir. |
| D2 | O card de liberação **pode furar** silêncio, janela e ausência. | Para isso, a liberação precisa de uma classe de notificação própria (ver §5). Não basta mexer em `awaits_owner`. |
| D3 | O código decide parar. Depois disso, **uma última rodada do modelo, sem ferramentas**, escreve a resposta. | Assim a resposta sai elegante, sem o texto cru e cheio de ruído do código. O texto fixo fica só como reserva (ver §3). |

## Veredito

O plano não estava pronto para aprovar, por três motivos:

1. O diagnóstico parou antes do mecanismo, que está no código.
2. As partes 1 e 2 propõem construir um registro e uma seção de prompt que já existem, e a própria sessão mostra que essa informação no prompt não segurou o laço.
3. Na parte de liberações, a hipótese do portão de atenção não se confirma na medição.

## Achados

### 1. O laço tem mecanismo no código

Em `modules/desktop/ai_service.py::_confirm_file_delivery`, os ramos `conflict` e `saved` chamam `_reenter_cognitive` sem acrescentar o resultado da gravação a `pend.steps`. No arquivo inteiro, são as duas únicas retomadas sem `steps=`. As outras (`_resume_after_user_file`, `_resume_after_file_tool`, recusas de entrega) acrescentam o passo.

Consequências:

- **A seção "O que você JÁ FEZ neste turno (na máquina do usuário)" nunca aparece na interação 2.** Conferido no diário: só aparece "O que você JÁ LEU neste turno", com as ferramentas do servidor.
- **O teto de escritas fica cego.** `_actuation_counts` nunca conta a gravação, e o teto `_MAX_WRITE_ACTUATIONS = 8` nunca dispara. A interação teve exatamente 8 pedidos de gravação.
- **A lista "Já entregues neste turno" da nota `ENTREGUE AGORA` fica sempre vazia**, porque lê os mesmos `steps`.
- **A nota empurra para continuar:** "entregue o PRÓXIMO agora… não peça confirmação e não espere ele cobrar". A única saída é "quando não faltar nenhum".

### 2. O registro e a seção já existem (e na sessão o modelo nem os via)

> **Correção da F0 (06/12).** A primeira versão deste achado dizia que o bloco do file_link e a nota `ENTREGUE AGORA` estavam no prompt e o modelo buscou mesmo assim. Está errado para aquela sessão: na rota `cx/` do 9router só a primeira mensagem de sistema chegava ao modelo, e o bloco do file_link, o "JÁ LEU" e as notas de retomada vinham depois. O conserto (`6cb5379`) entrou em produção depois da sessão. Ver [a medição](arquivos-do-pedido-e-liberacoes-medicao.md): sem conserto o modelo busca de novo; com o conserto e sem o passo no histórico ele regrava com `overwrite=true`; com o passo no histórico ele conclui.

O plano não cita o registro de vínculos de arquivo (file_link). Ele já faz o que as partes 1 e 2 propõem:

- `_note_trace_step` grava `delivered` com caminho no disco, `file_id` e sha256 do catálogo;
- `_file_links_block` põe o bloco "ARQUIVOS DESTA CONVERSA — onde está cada cópia" em toda retomada.

Conclusão: o que falta é o resultado da gravação entrar no histórico do turno e o código decidir quando parar, não um registro novo.

O conteúdo é o mesmo, mas a identidade muda a cada volta:

| Gravação | `file_id` | Resultado |
|---|---|---|
| 1ª | `4d4bc7e6` (cópia do anexo publicada pelo sandbox) | `saved` |
| 2ª | `4d4bc7e6`, com `overwrite` | `saved` |
| 3ª | `b4d137d6` | `conflict` |
| 4ª e 5ª | `0d33eaaa` | `conflict` |
| 6ª a 8ª | `dcdeb970` | `conflict` |

Todos têm os mesmos 121.622 bytes do anexo original (`e3c7299d`). Cada id novo saiu de uma nova extração, um `cp` no sandbox e um `file_save`. O catálogo deduplica o blob por sha256, mas cria uma linha nova por ingestão, então o código vê "versões" que são cópias idênticas.

### 3. A parte 3 deixa a decisão com o modelo

Duas frases da parte 3 só podem ser decididas pelo modelo, porque o plano não diz quem as decide:
- "pedido simples com item e destino conhecidos";
- "quando o conjunto esperado ainda for desconhecido".

Isso vai contra a regra "decisão em código". A regra abaixo não precisa saber quantos arquivos o pedido tem:

- **Guarda por sha antes de despachar (D1).** Se o file_link já tem `delivered` do mesmo sha256 no mesmo caminho do aparelho, o código não despacha `save_generated_file` e registra o passo como entregue.
- **O desktop confere o conteúdo (D1).**
  - Hoje o `conflict` de `commands/mod.rs::save_generated_file_to_path` devolve só nome, tamanho e datas.
  - Proposta: o core manda no despacho o sha256 e o tamanho esperados (vêm do catálogo).
  - O desktop compara o tamanho primeiro. Se o tamanho bater, calcula o sha256 do arquivo existente. Se for igual, devolve um status próprio (por exemplo `identical`), que o core trata como entregue, sem conflito e sem sobrescrever.
  - O `saved` passa a devolver o sha256 dos bytes gravados: o core já lê `payload.get("sha256")`, mas o desktop não manda.
  - Exige build de dev do Rust, nunca `tauri build`.
- **Freio depois da entrega (D3).**
  - Depois de um `saved` ou `identical`, o turno só continua enquanto aparecer entrega **nova e distinta**, isto é, um sha ainda não entregue nesse destino.
  - Passadas N rodadas sem entrega nova, o código encerra. N vai no `neo.toml`, junto com os tetos de escrita e leitura, que hoje estão no código.
  - Isso preserva o caso dos 6 PDFs da sessão 8c449cb8, porque cada PDF tem um sha diferente.
- **Última rodada sem ferramentas (D3).** Quando o código para, uma rodada do modelo escreve a resposta final:
  - **Sem ferramentas na chamada:** não mandar o array `tools`, em vez de usar `tool_choice=none`, porque o OpenRouter já ignorou `tool_choice` antes.
  - **Fatos de entrada vindos do file_link:** o que foi entregue, onde, e o que falhou.
  - **Texto que só afirma o que tem recibo:** a resposta não pode dizer que salvou o que não tem `saved`/`identical`, nem pedir ao usuário que baixe à mão um arquivo já entregue (a resposta final da interação 2 fez isso).
  - **Reserva:** se a rodada falhar, vier vazia ou contradisser o recibo (`sem_conteudo`, conferência), sai o texto fixo do código.
- **Identidade no `file_save`.** Um `file_save` com bytes idênticos a um arquivo do catálogo nesta conversa deve apontar para a mesma identidade (`versao_de`, ou devolver o id existente), em vez de criar outra "versão atual".
- **Transferência intacta.** A orientação de `email_anexo` pode sugerir `save_generated_file` com o próprio `file_id` quando o pedido é só transferir. É ajuste de texto e, sozinho, não basta; as guardas acima cobrem o caso.

### 4. Liberações: o portão não segurou; a deduplicação falhou

Medição na tabela `release_request` da sessão:

| Pedido | Criado (UTC) | Campo | Destino | Status |
|---|---|---|---|---|
| `b4d91ca0` | 15:06:20 | `pks:cpf` | `chat`, redação 1 | expirada |
| `09599baa` | 15:06:34 | `pks:cpf` | `dominio`, redação 2 | expirada |
| `e146d2d4` | 15:07:34 | `pks:cpf` | `chat`, redação 3 | expirada |
| `0b94e85f` | 15:08:28 | `pks:cpf` | `chat`, redação 4 | aprovada em 4 s |

- O `app.log` registra "card do pedido … entregue a 1 aparelho(s)" para os quatro. O portão de atenção **não** reteve nenhum.
- A finalidade era a mesma nos quatro (abrir o PDF), redigida de quatro jeitos.
- `ReleaseService._find_pendente_igual` compara campo, destino e finalidade como texto exato, e o texto é escrito pelo modelo. Nunca casou.
- O turno não parou depois do primeiro pedido.

O que a medição sustenta:

- **Chave de deduplicação gerada pelo código:** campo + sessão/pedido + alvo técnico (o `file_id`/sha do arquivo, ou o domínio). O texto do modelo fica só para exibição.
- **Reenviar o card** quando já existe um pedido igual pendente. Hoje o código devolve o mesmo pedido e não notifica de novo; se o primeiro card foi fechado, nada reaparece.
- **Parar a execução** no primeiro pedido, até a decisão. O plano já propõe isso; a medição confirma.

Já existe e o plano trata como novo:

- "Persistir o pedido antes de avisar": `ReleaseService.create` já grava antes de chamar o notificador.
- "Recarregar as pendências ao abrir ou reconectar": `GET /release/minhas` (`api/routes/release.py`) já lista as pendências, mas nenhum cliente chama.

Correto no plano: o payload do card (`core/release/notify.py::build_release_notifier`) não leva `session_id`. Por isso o `delivery._awaited` nunca reconhece a conversa, e com presença `busy` o card fica retido. A correção é incluir `"session_id": str(row.session_id)` no payload.

A conferir: o pedido aprovado `0b94e85f` ficou em `aprovada`, não em `usada`, embora o log diga "turno disparado". Ver junto com `fai_20261206_24sq`.

### 5. D2: o card fura silêncio, janela e ausência

O cabeçalho de `core/attention/gate.py` diz que "janela e silêncio são vontade dele". Pela D2, o card de liberação é a exceção. Como implementar:

- **Classe própria.** Hoje `awaits_owner` também é usada pelas perguntas de job (`core/jobs/dispatcher.py`) e pela confirmação do WhatsApp. Pôr `awaits_owner` em `window_bypass_classes` faria todas elas furarem o silêncio. Por isso, criar uma classe própria para a liberação (por exemplo `liberacao`) e mudar `notify.py` para usá-la.
- **Ordem no `decide`.** A nova classe passa pela janela, pelo `stealth` e por `away`/`busy`, como `realtime`. As outras classes ficam como estão.
- **Pendências pelo `/minhas`.** O card continua aparecendo em Pendências, buscado pelo `/minhas` ao abrir ou reconectar, porque o push não chega a um aparelho desligado.

### 6. Escopo sem medição que o justifique

Nenhuma destas falhas foi observada. Ficam fora até uma medição pedir:

- reconciliação por identificador de operação, que exige API nova no Rust;
- quatro estados de entrega do aviso, incluindo "exibido pela interface", que exige confirmação de volta do desktop;
- seção nova no Sidecar;
- registro persistente por pedido, que só se justifica por perda em reinício ou entre aparelhos.

O próprio plano diz que "a decisão exata de entrega de cada aviso ainda precisa ser medida", mas propõe a parte 4 antes de medir.

### 7. Forma

- O Zion tem as fases F1–F5, mas o `.md` não tem rótulos de fase nem critério de saída por fase.
- A linha de base está em "Validação 1", no fim; deveria ser a F0.
- "Limite configurado" não tem nome no `neo.toml`.
- Não há arquivos nem testes nomeados por fase.
- Dois problemas independentes no mesmo plano: entrega de arquivo e liberação.

### Menores, vistos no diário

- O bloco do file_link rotula o anexo de e-mail como "veio DELE (anexou no chat)". A origem foi `email_anexo`.
- O mesmo bloco lista 6 entradas de outras conversas com `versão atual: catálogo file_id=None (?)`, várias duplicadas. É ruído em toda rodada.
- O prompt tem dois blocos com o mesmo título "ARQUIVOS DESTA CONVERSA": o manifesto de anexos e o file_link.

## Ordem proposta, com as decisões

**F0. Medição.**
- Linha de base da interação 2: buscas, extrações, gravações, rodadas depois da primeira entrega e cards de liberação por pedido.
- A/B reenviando o pedido da rodada 9 com o passo da gravação incluído, para separar o efeito do transcript do efeito das guardas.

**F1. Causa da entrega (D1 + D3).**
- `saved`/`conflict` passam a entrar em `steps`.
- Guarda por sha antes de despachar.
- `identical` no desktop e sha256 no `saved`.
- Freio depois da entrega, com N no `neo.toml`.
- Última rodada sem ferramentas, com o texto fixo como reserva.
- Identidade do `file_save` com bytes idênticos.
- Testes:
  - um arquivo: 1 gravação e fim;
  - seis arquivos: 6 gravações distintas;
  - mesmo sha já entregue: sem despacho;
  - conflito com conteúdo diferente: conflito mantido;
  - falha da última rodada: texto fixo.
- E2E pelo desktop com dados fictícios.

**F2. Liberações (D2).**
- `session_id` no payload.
- Classe `liberacao` no portão.
- Chave de deduplicação gerada pelo código.
- Reenvio do card.
- Parar a execução até a decisão.
- Cliente do `/minhas` na lateral.
- E2E:
  - com silêncio e janela ativos;
  - com o app fechado e reaberto;
  - com a decisão tomada em outro aparelho.

**F3. Registro persistente por pedido.** Só se a medição depois da F1 mostrar perda em reinício do core (o estado da retomada vive em RAM) ou entre aparelhos.

## Registros no Zion

- `fai_20261206_gqpc`: mecanismo do laço acrescentado.
- `fai_20261206_yzjh`: deduplicação das liberações por texto livre.
- Checkpoint da revisão: `ses_20261206_66ei`.
