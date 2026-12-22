# Caixas de e-mail do cofre e a busca nelas

Código: `core/mailbox/client.py` (IMAP/SMTP) e `core/mailbox/tools.py` (as tools).
Ajustes: `[email]` no `config/neo.toml`. Testes: `tests/test_email_buscar.py`.

## Por que existe a busca

O `email_inbox` serve para o que acabou de chegar. Para achar uma mensagem antiga ele
não dá conta:

- olha só a INBOX, e o que foi arquivado no Gmail não está nela;
- cortava a janela em 14 dias sem avisar;
- não filtra por remetente, assunto nem palavra, e devolve no máximo 25.

Sem uma busca no servidor, o modelo tende a improvisar um script IMAP no sandbox, que
não tem rota para o provedor e deixaria a senha no log.

## As tools

| Tool | Para quê | Pasta |
|---|---|---|
| `email_inbox` | o que chegou agora (código de confirmação, "chegou algum email?") | INBOX, até 14 dias; acima disso devolve `aviso` apontando o `email_buscar` |
| `email_buscar` | procurar por remetente, assunto, palavra e período, em qualquer data | Gmail: a pasta marcada `\All` ("todos os e-mails"); outros servidores: a `\All` se houver, senão a INBOX |
| `email_message` | o texto inteiro de uma mensagem | a do id |
| `email_anexo` | um anexo da mensagem → catálogo de arquivos | a do id |
| `email_send` | enviar | só a caixa do Neo |

**Ids.** O UID da pasta "todos" não é o da INBOX. O `email_buscar` devolve ids
`todos:<uid>`, e o `email_message`/`email_anexo` abrem a pasta certa pelo prefixo. Um
id sem prefixo é da INBOX, como antes. O id só vale na caixa onde foi achado: passe o
mesmo `credential`.

**Busca no Gmail.** A busca vai como `UID SEARCH CHARSET UTF-8 X-GM-RAW <literal>`, a
mesma da caixa de busca do Gmail. Os campos `de`/`assunto`/`texto`/`desde`/`ate`
viram `from:(a OR b) subject:(…) … after:AAAA/MM/DD before:AAAA/MM/DD`. O `ate` inclui
o dia: o `before:` do Gmail exclui, por isso vai o dia seguinte. A `consulta` livre
(sintaxe do Gmail) é somada a eles. Em servidor que não é Gmail os campos viram
`FROM`/`SUBJECT`/`TEXT`/`SINCE`/`BEFORE`, e uma `consulta` com operador do Gmail é
recusada com o motivo.

**O que volta.** `total`, `paginas`, o `periodo` (primeira e última mensagem) e a
contagem `por_mes` (período de até 3 anos) ou `por_ano`. Depois vem uma página
(padrão 20, teto 50) com id, remetente, destinatário, assunto, data com ano no fuso do
usuário, prévia de 300 caracteres, nomes dos anexos e, no Gmail, o `link` que abre a
mensagem (`#all/<X-GM-MSGID em hex>`). A ordem é `recentes` (padrão) ou `antigas`.

**Custo.** São três idas ao servidor por página, cada uma num FETCH só: as datas de
todos os achados (em blocos de 1000), os cabeçalhos da página, e o corpo das mensagens
pequenas para a prévia. Mensagem acima de `busca_previa_bytes_max` sai com
`sem_previa`. Acima de `busca_resumo_max` achados, só as pontas são datadas.

## Caixa do Neo × outras caixas

`[email] caixa_do_neo` diz qual caixa do cofre é DO NEO. Ela é a usada quando a tool
vem sem `credential`. Antes, com a caixa pessoal cadastrada, um "chegou algum email?"
sem rótulo caía em "há mais de uma caixa". No prompt, o bloco "## Seu email" chama de
"seu" só essa caixa; as outras aparecem como caixas que ele só lê quando o pedido é
sobre elas. O `email_send` pelo modelo recusa outro `credential`: com a caixa pessoal
no cofre, ele mandaria e-mail em nome do Daniel. O fechamento do suporte envia pela
caixa de suporte chamando `_send` direto, em código, e continua funcionando.

## Desempenho

- No Gmail o `X-GM-RAW` responde em menos de 1 s, e uma página sai em poucos segundos.
- **Acento conta:** `from:antonio` não acha `Antônio`. A descrição do parâmetro `de` e
  a nota de "nada achado" dizem isso ao modelo.

## Pendências

- E2E pelo chat (prompt no fim).

Prompt de teste:

```
procura no meu email os pedidos da loja do ano passado; me diz o primeiro e o último e monta um .md com data, assunto e link
```
