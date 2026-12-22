# Revisão cd34a86c: três SSDs conferidos, job `failed` e entrega "parcial"

Sessão `cd34a86c-1964-406c-a551-8c53bdace96a`, job `193f37ff-c560-42aa-b865-66c54b0393e6`
(navegador local, sem janela, 29/11/2026 15:09 UTC). Pedido: os 3 SSDs NVMe de 1 TB mais
baratos na KaBuM, com preço PIX, link e miniatura conferidos na página de cada produto.

Falhas no Zion: `fai_20261129_p97x`, `fai_20261129_ms3s`, `fai_20261129_whfa` e
`fai_20261129_wzrk`. As relacionadas `kvne`, `iwsz`, `8rsm` e `4va8` seguem com as próprias
correções.

## O que aconteceu

| Passo | Fato (diário do job) |
|---|---|
| 1–18 | Lista ordenada por preço. Kingston NV3 (R$ 999,99) e WD SN350 (R$ 1.054,24) ficam completos. |
| 19 | O preço do Dale7 Future (R$ 1.118,89) é aceito, porque o modelo copiou o trecho com os `​`. |
| 22 | A nota com preço e foto do Dale7: a foto entra e o preço é recusado. **A partir daqui o livro tem 3/3 itens completos.** |
| 22–23 | Mais 5 envios do mesmo preço; depois do 2º, o `EVIDENCE_EXHAUSTED` barra a nota inteira. |
| fim | 4 recusas seguidas: o freio do driver devolve `failed` e o desfecho cai para `partial`. |

A mensagem no chat: "A entrega ficou parcial: os 3 produtos não puderam ser confirmados ... não
houve confirmação de  nem de .", logo acima da tabela com os três conferidos.

## Defeito → onde → onde mais morde

| # | Defeito | Onde estava | Onde mais morde | Correção |
|---|---|---|---|---|
| 1 | O validador exige uma grafia que nenhuma ferramenta mostra. A página separa `89` de `à vista` só com `​`; `normalize` apagava o invisível e colava `89a vista`. O mesmo texto chega ao modelo em 3 formas (texto da evidência colado; NA TELA e `extract` espaçados), e as duas espaçadas eram recusadas. | `entrega/evidencia.py` `normalize`, `prove` | Todo campo provado por trecho (nome, vendedor, preço, parcelado, descarte), a confirmação de ação (`confirm_effect`), qualquer site com contador animado ou spans colados | Espaço não é prova: `locate()` compara sem espaço e confere a borda de palavra no texto da página. `normalize` separa número de letra. Dinheiro se compara pelo valor ("R$" é opcional no trecho). A recusa diz o motivo real: outro link, valor riscado ou ausente da leitura. |
| 2 | Uma nota com aceitação parcial era relatada como recusa total, e um campo esgotado barrava a nota inteira, inclusive o campo novo que vinha junto. | `entrega/livro.py` `ensure_retryable`/`observe`, `adapter.py`, `driver._executar`, `server.py` | Toda nota com mais de um campo, nos dois navegadores | `ensure_retryable` só recusa a nota quando ela não traz nada novo (campo sem prova ou com valor diferente). O resto segue e o campo esgotado é ignorado. O recibo lista o que entrou, o que foi recusado e o que já valia, diz se o item está completo e mostra o estado do contrato. Só começa com "Evidência recusada:" (passo falho) quando nada entrou. |
| 3 | O freio de recusas e o limite de passos ignoram o livro: com o contrato cumprido, o job terminava `failed`. | `driver.py` (freio e saída por limite), `termino.outcome` | Qualquer job em que o modelo não diz `done` depois de cumprir o contrato, nos dois navegadores (o do servidor termina com `error`) | `_encerrar_se_cumprido`: sem pendência no livro, termina como `done`. `outcome` não rebaixa por `failed/error/round_limit/action_limit/timeout` quando o livro está cumprido. Parada pedida (`stopped`, `cancelled`), `give_up` e pausas continuam rebaixando. |
| 4 | Cada item da lista sem preço conferido contava como "à frente" e virava uma pendência ("nome, preço, endereço, imagem"). Foram 69, de tinta, cabo e SSD SATA. O estado do livro, item a item, passava do teto do prompt antes de chegar em `ready`/`pending`. | `termino.gap_details`/`gaps`, `adapter.state_text`, `redacao.public_gaps` | Toda busca ranqueada numa listagem ruidosa | Os nunca abertos viram UMA linha com chave curta (`/produto/715468`) e título. `descartar {"chaves": [...], "motivo": ...}` descarta em lote, com o texto de cada link como prova (quem julga o critério continua sendo o modelo). O estado põe primeiro o que decide o passo (`ready`, `pending`, candidatos abertos) e deixa a lista compacta no fim. Para o usuário: "A lista tinha N itens mais baratos que o último colocado que não abri nem descartei". |
| 5 | A redação usou `{{confirmacao}}`/`{{campos}}` (blocos de ação, vazios numa ranqueada) e negou a confirmação com `{{quantidade_pedida}}`. | `redacao.tokens`/`check_draft`, `dispatcher._draft_delivery` | Toda entrega que não é de ação; toda entrega parcial | Os blocos de ação só existem em `tipo=acao` (no prompt e na lista permitida). Bloco vazio é recusado. Frase que nega a confirmação só pode contar `{{quantidade_faltante}}`, e só se faltar algo. |
| 6 | O fecho dizia "Abri e li 1 página (B)" com B, C e D lidas. | `runner_browser_local._frase_das_abas` | Toda entrega estruturada multiaba | Conta as abas carimbadas nas provas do livro. |

## Medida sobre a cena real

`scratchpad/replay` reencena o diário do `193f37ff` (leituras reais, notas reais):

| | Código antigo | Código novo |
|---|---|---|
| 7 notas do Dale7 (passos 19–23) | 2 aceitas, 1 recusada, 4 barradas antes (`EVIDENCE_EXHAUSTED`) | 6 aceitas; a única recusada (`R$ 1 . 1 1 8 , 8 9` sem rótulo) é recusa certa, e o recibo diz que o preço já valia |
| Linhas de pendência do livro | 49 | 2 |
| `ready`/`pending` antes do corte do prompt | não | sim |
| Lacuna mostrada ao usuário | "Há páginas de candidatos com nome, preço, endereço, imagem ainda sem confirmação." | "A lista tinha 48 itens mais baratos que o último colocado que não abri nem descartei; podem não atender ao pedido." |

O que isto não mede: se o modelo de fato usa o descarte em lote. Sem descarte, a entrega
continua `partial` com a lacuna honesta acima. Isso só se vê no E2E.

## Testes

`tests/test_delivery_cd34a86c.py`: 30 casos, 26 falham no código antigo. Os 4 que passam nos
dois são guardas que não podiam afrouxar: preço recortado, `pix` dentro de `pixel`, preço de
outro link e o freio sem contrato cumprido. `tests/test_delivery_adapters.py`: o `timeout`
com o livro cumprido passa a dar `complete`; `stopped` continua `partial`.
