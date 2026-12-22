# Revisão c98eb40a: Amazon, chave e prova textual incompleta

29/11/2026. Diagnóstico, sem alteração funcional.
Job: `dc2dc873-4313-45c7-ae67-f5e2166416a3`.

## Fontes

Consultados integralmente via SSH somente leitura:

- `/app/logs/session-c98eb40a-922f-4a7c-985e-1b79fdaa9dd5.md`;
- `/app/logs/browser_local/dc2dc873-4313-45c7-ae67-f5e2166416a3/trace.md`;
- print real `25-final.jpg`, inspecionado visualmente.

Cópias temporárias: `/private/tmp/neo-c98eb40a-session.md`,
`/private/tmp/neo-dc2dc873-trace.md`, `/private/tmp/neo-dc2dc873-final.jpg`.
Código consultado: `core/entrega/{adapter,livro,evidencia,server}.py`,
`core/entrega/reader.js`, `core/browser_local/driver.py` e
`neo-desktop-tauri/src-tauri/src/services/browser_local.rs`.

## Contagem

Estado final `failed`, 161,1 segundos, 24 rodadas/decisões.
O cabeçalho de passo se repete porque anotações/recusas não avançam o mesmo
contador de atuação; o último cabeçalho é 14/28, mas isso não significa 14 decisões.

| Evento | Quantidade |
| --- | ---: |
| Decisões `note` | 11 |
| Decisões `ler_abas` | 8 |
| `abrir_aba` | 2 |
| `navigate`, `trocar_aba`, `extract` | 1 de cada |
| Ações com linha de execução `▶` | 18 |
| Recusas anteriores à execução | 6 |

Das 11 propostas de anotação:

- 2 falham por ausência de `item.chave`;
- 1 falha por chave abreviada sem os parâmetros da URL real;
- 1 aceita somente imagem e recusa nome e preço;
- 1 recusa nome e preço, sem novo campo aceito;
- 6 são barradas antes da execução por `EVIDENCE_EXHAUSTED`.

Há um piso conservador de **14/24 rodadas desperdiçadas (58,3%)**:
3 erros de chave + 6 tentativas barradas por esgotamento + 5 releituras integrais
que devolvem os mesmos IDs de prova incompleta. Estas últimas são os passos
6, 7, 8, 11 (17:03:02) e 12. As cinco repetem a leitura B já obtida no passo 4;
as três primeiras também repetem C. Não se soma novamente essas releituras às
tentativas de nota: são rodadas diferentes.

A primeira tentativa de nota ocorre às 14:02:38 no fuso do usuário; o job termina
às 14:04:21. Foram aproximadamente 103 segundos entre essa tentativa e a falha.
Nenhum produto ficou completo. Duas páginas de produto foram abertas e lidas
em segundo plano; a aba Sandisk foi ativada. A imagem do Sandisk foi aceita,
mas nome e preço não. O caderno final tinha duas notas brutas, sem ranking validado.

## Sequência causal

### 1. Chegou aos produtos

Nos passos 2 e 3 abriu Sandisk Plus 1 TB e Kingston NV3 1 TB nas abas B e C.
Nos passos 4–8 fez cinco leituras em lote, quatro integrais e uma buscando Pix.
O próprio modelo constatou que o texto útil estava cortado nos menus.
Depois ativou B e buscou “no Pix”.

### 2. A exigência de chave provoca três falhas evitáveis

A primeira nota já contém `reading_id=f40f9812b33addc1202d` e `aba=B`, mas omite
`item.chave`. O adaptador resolve a leitura, e o livro a recusa exigindo chave.
O modelo repete a mesma omissão, interpretando incorretamente o erro como
posição errada de reading_id. Na terceira tentativa inclui uma URL sem query,
rejeitada como diferente da página e dos links da leitura.

O código já sabe a URL pela leitura imutável. O adaptador do servidor preenche
`reading.url` quando a fonte é página do item; o caminho local não faz isso.
É a classe `fai_20261129_aduu`, agora observada em outro site.

`canonical()` preserva parâmetros que podem identificar ofertas; não seria
correto remover toda query de todas as URLs para fazer essa nota passar.
Uma solução deve usar a identidade da leitura no caso inequívoco de página de
item e exigir chave explícita quando a leitura contiver vários candidatos.

### 3. Corrigir a chave revela uma prova incompleta

Ao copiar a URL completa, a chave é aceita e a imagem é registrada. Nome e
preço continuam recusados: “trecho ausente da leitura”. Isso não é apenas erro
de grafia ou espaço do preço.

No snapshot do passo 11:

- o título do documento e a seção `NA TELA AGORA` contêm o nome completo;
- a seção visível contém `R$ 949 90` e o texto de desconto no Pix;
- o bloco `Texto para evidência` termina nos breadcrumbs após menus;
- esse bloco, isolado do diário até `NA TELA AGORA`, tem 8.907 caracteres,
  incluindo a linha de rolagem; não contém o nome do SSD nem “949”.

Logo, o modelo copia dados que vê, mas o validador recebe outra representação
da página, incompleta. A recusa de prova ausente procede em relação ao material
armazenado; o defeito é não fornecer uma leitura verificável da região vista.

No código atual, snapshot/extract usam `__neoReadEvidence(document.body, chars)`.
O leitor percorre o documento desde o início e conta também URLs completas de
links e espaços antes da compactação final. Na Amazon, a navegação com URLs
longas consome o orçamento antes do produto. `ler_abas` devolve `evidence_text`
preferencialmente ao texto legível, reforçando a exposição só aos menus.

Além disso, a busca textual do desktop (`js_buscar`) retorna trechos legíveis,
sem evidência vinculada. No caminho `ler_abas`, o fallback obtém evidência de
um snapshot genérico, sem transportar a região onde o termo foi encontrado.
Assim, buscar Pix pode encontrar o texto e continuar anexando prova dos menus.

### 4. Releituras não recuperam a região necessária

A leitura integral de B no passo 4 tem ID `53737b6bd1ba22a19805`.
Os passos 6, 7, 8, 11 e 12 devolvem exatamente esse mesmo ID.
A busca Pix do passo 5 produz `7931403d4388a5427946`; a busca “R$ 949” mais
tarde devolve esse mesmo ID, apesar de procurar outro termo.

Os IDs de snapshot que o modelo cita nas notas podem mudar; isso não comprova
que nome e preço passaram a integrar a evidência. Após esgotar nome/preço,
seis propostas são barradas. Uma releitura interrompe a sequência de erros;
as últimas quatro recusas consecutivas encerram o job.

### 5. Questão de preço a preservar na correção

O print confirma um valor junto de uma mensagem de desconto no Pix. O modelo
cogitou calcular desconto e depois decidiu não fazê-lo; tentou registrar
R$949,90 como Pix. A falha de chave/prova impediu chegar à validação completa
desse significado. Não se deve assumir, ao corrigir o leitor, que aplicar ou
deixar de aplicar mais 5% está automaticamente validado. A cena de teste deve
distinguir preço principal, desconto anunciado e valor final explicitamente
atribuído ao meio de pagamento, sem inventar um segundo desconto.

## Comparação com b18c1e05 (KaBuM)

| Aspecto | KaBuM b18c1e05 | Amazon c98eb40a |
| --- | --- | --- |
| Tempo | 121,1 s | 161,1 s |
| Decisões | 23, última interrompida | 24 |
| Ações executadas `▶` | 22 | 18, mais 6 vetadas antes da execução |
| Páginas de produto abertas | 0 | 2 |
| Obstáculo predominante | interpretação da lista e ciclo de URLs | chave e evidência incompleta |
| Produto com todos os campos | 0 | 0 |
| Encerramento | PARE pelo usuário | quatro recusas consecutivas |

Ambos gastam chamadas repetindo uma operação sem obter dados novos. O caso
Amazon mostra que corrigir apenas anúncios/ordenação não resolve a classe:
é preciso transportar a região que contém os fatos, dar identidade pelo código
e orientar a recuperação após uma recusa.

## Regressão e correção a exigir

1. Página de produto inequívoca: `note.item` com reading_id e sem chave deve
   aproveitar a URL da leitura. Leitura de lista ambígua continua exigindo alvo.
2. Documento com menus e URLs longas: título, preço, pagamento e imagem visíveis
   precisam estar numa região de evidência vinculada, sem aceitar narrativa do
   modelo como substituto. Não basta aumentar um teto arbitrário.
3. Busca por termo: devolver prova da região encontrada, com dono e ID próprios.
4. Releitura idêntica deve sinalizar ausência de ganho e permitir mudar região,
   ferramenta ou candidato, em vez de consumir repetidamente as mesmas tentativas.
5. Recusa deve apontar campo e recuperação concreta. Nota bruta não significa
   produto validado; esgotar um candidato não deve impedir trabalhar no próximo.
6. Comparar antes/depois na mesma cena, incluindo variantes de URL e descontos.

Prompt manual: “Usando meu navegador local, na Amazon Brasil procure os 3 SSDs
NVMe de 1 TB mais baratos. Confira o preço Pix, link e miniatura na página de
cada produto. Não compre nem adicione ao carrinho.”

Nenhum fix, reteste de navegador ou alteração de produção foi feito nesta revisão.
