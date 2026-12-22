# Busca e recuperação de e-mails

O diário da sessão `e9e6e6b0-09a2-4872-a730-cc874b3c58b7` mostra um falso vazio em duas etapas. A primeira consulta abriu a caixa padrão depois de o turno anterior ter lido outra caixa. A busca posterior, na caixa certa, restringiu o nome de exibição e também voltou vazia. A mensagem apareceu quando o Neo leu a caixa de entrada diretamente.

## Continuidade da caixa

O histórico fornece a credencial quando a última resposta tem registros bem-sucedidos de leitura de uma única caixa. Uma busca de acompanhamento sem `credential` pode usar esse rótulo. Credenciais explícitas prevalecem. Pedidos de login, código ou troca de caixa seguem a seleção habitual. A saída da ferramenta e o diário registram a caixa efetivamente consultada.

## Consultas alternativas

`email_buscar` recebe remetente, assunto, texto e datas. O agente extrai o tópico do pedido e pode passar termos equivalentes em `variantes`. O código gera variantes de nomes de exibição e pode combinar uma menção à marca com o assunto. O campo `modo=exata` desliga a expansão automática do remetente. As datas e a consulta livre explícita são mantidas em cada alternativa. `desde` e `ate` aceitam `hoje` e `ontem`.

As consultas IMAP usam uma conexão e uma pasta. No Gmail, `X-GM-RAW` aceita a sintaxe da busca do produto. [Documentação do Gmail](https://developers.google.com/workspace/gmail/imap/imap-extensions#extension-of-the-search-command-x-gm-raw)

O total e a paginação operam sobre a união de UIDs. A ordenação por relevância começa pelas correspondências originais, depois pelos filtros de remetente e reformulações, com a mensagem mais recente como desempate. Resultados por menção exigem conferência do remetente. A prévia pode mostrar um trecho onde ocorre um termo do tópico. A resposta registra quantos resultados cada consulta produziu e sinaliza falhas parciais.

`[email]` em `config/neo.toml` limita a quantidade de consultas e o tempo para iniciar alternativas. O teste em `tests/test_email_buscar.py` reproduz a busca com a caixa registrada no histórico, a consulta original vazia e o resultado recuperado por mais de uma variante.
