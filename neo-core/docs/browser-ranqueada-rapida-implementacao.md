# Busca ranqueada: implementação e medidas

## 29/11/2026 — Primeira entrega de F0

Implementados os instrumentos de F0. O comportamento dos jobs não mudou. F0 continua
`in_progress`: o teste Rust S4 será executado com F6 e as medições E2E continuam pendentes.
As fases funcionais F1/F5/F2/F4/F3/F6 ainda não foram implementadas nesta entrega.

Desenvolvimento em `/private/tmp/neo-ranked-f0/{base,dev}`. Os arquivos existentes foram
comparados byte a byte com a base antes da cópia. A consulta somente de leitura ao Postgres
da VPS não retornou jobs `running`/`queued` antes da cópia. Nenhum commit ou push realizado.

### Entradas e gabarito

- `scripts/ranked_fixture.py`, integrado ao servidor existente: S1 com três patrocinados
  fora de ordem, seis acessórios e cinco candidatos orgânicos; variantes de paginação,
  ordenação selecionada preservada na URL e categoria vazia.
- S2 inclui preço Pix explícito, rótulo em elemento irmão, desconto aplicado, percentual
  sem preço final, boleto, esgotado, preço riscado, ofertas de vendedores distintos,
  valores ambíguos e dígitos separados. A imagem de cada oferta é servida localmente.
- S3 coloca mais de 9 KB de menu e URLs antes do título, e pagamento/imagem no `aside`.
- `tests/replay/ranked/expected.json`: resultados manuais de campos, lacunas, descarte,
  ranking e percurso R1–R6. Também contém a sequência de recuperação de leitura após
  fechamento/reutilização/expiração, o controle de percurso longo, A→B→A e a entrada de S4.
- `check_ranked_adapter.py` usa as leituras do DOM para testar retenção da prova,
  expiração, idempotência e preservação do outro candidato; compara restrições isoladas
  e mistas com o gabarito. O teste de instrução operacional não executa compras.

O gabarito não importa o leitor, o validador nem o modelo. O verificador usa o leitor e o
adaptador reais para confrontá-los com esse gabarito. A recuperação ainda não executa a
ação futura `ler_paginas`: essa integração pertence a F3. A prova S4 ainda é especificação,
não resultado de teste Rust.

### Base no Chromium real

Nove controles anteriores do leitor passaram. Na matriz nova: **42 verificações passaram
e nove falharam**, reproduzidas em `tests/replay/ranked/baseline-dom.json`.

| Entrada | Falha medida na base | Fase correspondente |
|---|---|---|
| S2c e percentual na mesma linha | `949,90 5%` vira `949,905%`; recusa do preço não comprova que o significado do Pix foi validado | F5 |
| Vendedor B | Preço de outra oferta aceito para o item selecionado | F4/F5 |
| Dois valores Pix | Ambos são comprováveis individualmente; ainda falta seleção inequívoca do pré-registro | F3 |
| Anúncio de desconto | `R$ 949,90 com 5% de desconto no Pix` aceito como valor final | F5 |
| S3 | Título e preço ficam fora da evidência de 6.000 caracteres; imagem por atributo permanece comprovável | F4 |
| Instruções isoladas | Não são removidas das restrições | F5 |
| Leitura de B após reutilizar B | ID anterior desaparece; os campos aceitos do outro item permanecem | F3 |

Controles positivos: censo sem patrocinados, item que aparece como anúncio e orgânico,
ordenação selecionada, páginas 1/2, Pix explícito em elementos irmãos, desconto já
aplicado, preço vigente separado do riscado, dígitos renderizados em partes, imagem
vinculada, esgotado, restrições mistas preservadas, nota idempotente e expiração rejeitada.

Não há medida de latência E2E nesta execução. `--baseline` registra reprovações e retorna
zero; sem essa opção, qualquer divergência do gabarito retorna erro. Os nove controles
anteriores sempre exigem aprovação, inclusive no modo de base.

### Régua dos cinco diários

Os recortes guardam somente eventos estruturais desidentificados, sem pensamentos,
notas livres, textos de página, URLs reais, IDs de dispositivo ou credenciais. A régua
conta decisões, ações, erros de execução, recusas anteriores à ação, revisitas de
navegação executadas e repetição de IDs. Valores de campos viram identificadores locais.

| Sessão | Decisões | Ações executadas | Recusas antes da ação | Ações com falha | Revisitas executadas | Duração do job |
|---|---:|---:|---:|---:|---:|---:|
| cd34a86c | 38 | 32 | 6 | 4 | 0 | 175,4 s |
| b18c1e05 | 23 | 22 | 0 | 2 | 6 | 121,1 s |
| 813e78d2 | 56 | 54 | 2 | 5 | 25 | 284,0 s |
| c7ead0e9 | 89 | 66 | 21 | 18 | 11 | 443,4 s |
| c98eb40a | 24 | 18 | 6 | 4 | 0 | 161,1 s |

Na b18 há uma decisão interrompida antes da execução; o rodapé conta 22 passos.
Na c7ea há duas decisões sem recibo de ação nem recusa explícita. Elas permanecem
discriminadas, sem inferência. Revisita escolhida e revisita executada são contagens
distintas. Recusa anterior à ação não é o mesmo que ação executada com falha.

Os recibos permitem comprovar pelo menos oito ganhos de campo na cd34 e seis na 813e.
O primeiro recibo de item completo está na rodada 13 da cd34 (abertura da rodada a
80,280 s do primeiro passo) e na 45 da 813e (237,202 s). Esses tempos são limites inferiores,
não timestamps exatos da prova nem latência do pedido até a entrega. As contagens de
itens do resumo do plano ficam separadas desses recibos.

Os diários não contêm todos os estados intermediários de cobertura e de ganho do livro.
Por isso `ledger_gain`, a primeira intervenção histórica comprovável e a latência total
permanecem desconhecidos. A régua não transforma ausência de registro em falta de ganho.
Em trajetórias com ganho explicitamente registrado, encontra a primeira intervenção e
mantém desconhecido o que o modelo faria depois. Não usa o restante do diário para
prever um desfecho alternativo.

O controle válido com oito rodadas intermediárias sem ganho **é cortado** pelo limite
proposto de seis. Um limite nove passa nesse controle sintético; isso não autoriza
ativá-lo em produção sem o aceite E2E de F1. O controle A→B→A foi declarado no gabarito;
o contador real de ganhos únicos será implementado em F1.

`regua_ranqueada.py --e2e` agrega medições observadas por cena, versão, modelo, superfície
e cache. Inclui falhas e parciais na amostra, conta valores desconhecidos e calcula p50
(mediana) e p90 (nearest rank). Não substitui latência total por duração do job.

### Reprodução

No diretório `neo-core`:

```sh
.venv/bin/python scripts/serve_delivery_fixture.py --port 8765
.venv/bin/python scripts/check_delivery_reader.py --cdp-url <ws-do-Chromium> --ranked --baseline --output /tmp/ranked-dom.json
.venv/bin/python scripts/regua_ranqueada.py tests/replay/ranked/*.replay.json
.venv/bin/python -m pytest tests/test_ranked_measure.py -q
```

O Chromium deve ser descartável, com depuração remota; o verificador cria e destrói um
contexto próprio. Os arquivos `baseline-dom.json` e `baseline-metrics.json` são a base
observada, não um substituto do gabarito `expected.json`.

Para medições futuras, cada entrada do array JSON passado a `--e2e` contém `scene`,
`version`, `model`, `surface`, `cache`, `outcome` (`complete`, `partial`, `failed`),
`ranking_correct`, `rounds`, `queue_s`, `execution_s`, `composition_s` e
`request_to_visible_s`. Campos não medidos ficam `null`; registre a sessão E2E junto à
entrada. A meta de 30 s só pode ser avaliada com essa amostra observada.

### Verificação e próximos aceites

14 testes novos da régua aprovados. O conjunto inicial da régua/pipeline/v3.1 passou
em 69 testes antes do acréscimo do teste de agregação E2E.

A suíte inteira na cópia teve 6.567 aprovados, dois ignorados e cinco falhas. Três falhas
foram reproduzidas no repositório antes da cópia: `test_turno_vai_para_o_bloco_que_o_modelo_escolheu`
e os dois testes de handshake de renomeação do Home Assistant. Duas vieram da ausência
de `demos/forno-azul-demo/REGRAS.md` na cópia.

No repositório: **6.570 aprovados, dois ignorados e três falhas** em 57,78 s. Os dois
testes do Home Assistant falharam porque o sandbox impediu abrir sockets locais;
reexecutados com essa permissão, ambos passaram. Resta uma falha anterior à entrega:
`tests/channels/test_judge_on.py::test_turno_vai_para_o_bloco_que_o_modelo_escolheu`.

Para seguir: F1 deve medir ganho único pelo livro e calibrar o freio contra o percurso
longo, sem tratar os dados históricos ausentes como zero. F6 deve adicionar/executar o
teste Rust S4. As fases seguintes usam esta mesma matriz e novas sessões E2E. Não é
necessário reiniciar browser-agent, desktop ou extensão nesta entrega: leitor, mapa e
módulos de execução permanecem iguais à base. Rollback de F0 consiste em restaurar os
dois scripts existentes e remover somente os novos instrumentos listados nesta entrega.

## 29/11/2026 — F1 mede avanço pelo livro

A busca ranqueada ganha orçamento quando o livro registra prova nova, descarte
justificado ou extensão de cobertura. Provas já vistas, mudanças de timestamp e
o retorno de uma cobertura anterior não compram outra rodada. O livro continua
recalculando a cobertura atual, inclusive quando ela diminui. Anotações de percurso
continuam disponíveis para o modelo. Formulários, downloads e tarefas livres
continuam com seus próprios critérios de avanço.

O driver informa o ID quando uma leitura inteira repete somente provas que já
tinham sido lidas. Nas buscas ranqueadas, essa resposta conta como passo falho.
Quando o livro fecha o contrato, o driver encerra na mesma rodada. O diário passa
a indicar se cada rodada concluída produziu ganho, para que a régua possa identificar
a primeira intervenção em sessões novas.

A configuração `[entrega] rodadas_sem_avanco_max = 0` mantém desativado o freio
global até a calibração em E2E. Os testes do driver confirmaram que seis rodadas
interrompem um prefixo válido com oito rodadas intermediárias e que nove permitem
chegar à prova. O freio de tela repetida considera o ganho desde a primeira visita
da época atual. A fase não altera o limiar do freio de recusas.

O replay dos cinco diários preservou as contagens da F0. A primeira releitura
integralmente repetida observável aparece nas rodadas 17 (cd34), 41 (c7ea) e 6 (c98e).
O recorte da 813e não registra IDs repetidos. Não há dados suficientes para apontar
a primeira parada por falta de ganho em 813e ou c7ea, nem para reconstruir o livro
inteiro na rodada 22 da cd34. O teste de regressão reconstrói o estado equivalente
de contrato cumprido e confirma o encerramento após a última nota.

Foram aprovados 115 testes focados na cópia de desenvolvimento. A suíte integral
da cópia teve 6.576 aprovados, dois ignorados e as três falhas da F0 (roteador de
canais e dois sockets locais do Home Assistant). A versão de desenvolvimento
ficou em `/private/tmp/neo-ranked-f1/dev`. A transferência dos oito arquivos foi
precedida da comparação com a base e da consulta de jobs ativos.

Para repetir em E2E, use o pedido abaixo e confira o diário com a régua. A sessão
deve registrar as decisões, o encerramento pelo livro quando houver cobertura e
os intervalos até a entrega visível.

> Usando meu navegador local, na KaBuM procure os 3 SSDs NVMe de 1 TB mais baratos. Confira preço PIX, link e miniatura na página de cada produto. Não compre.

Para desativar só o freio global, mantenha `rodadas_sem_avanco_max = 0`. Para
reverter toda a F1, restaure os arquivos da cópia `/private/tmp/neo-ranked-f1/base`
depois de conferir alterações concorrentes. Na restauração, remova primeiro a
chave do TOML e depois o campo do esquema.

No repositório, a suíte integral teve 6.578 aprovados e dois ignorados. Os dois
testes do Home Assistant passaram ao repetir com permissão de socket local.
A falha preexistente do roteador de canais permaneceu. O import no container
`neo-core` confirmou a versão nova e o limite geral em zero.

O E2E da KaBuM, sessão `d8f42ad9-d876-411b-a882-0b3691e08258`, abriu 12 rodadas
e terminou após 99,5 s de execução. O diário registrou dois ganhos no livro,
sete ações executadas e quatro recusas (duas de formato de resposta e duas de
aba, pela classificação agregada). Nenhum item ficou comprovado. Assim, a sessão
confirma a telemetria em uso, mas o aceite funcional e a calibração seguem
pendentes. O tempo até a entrega visível não foi medido nessa sessão.

O `neo-browser-agent` de produção foi reiniciado com autorização explícita.
A consulta imediatamente anterior encontrou zero jobs ativos. Após o reinício,
`/health` respondeu com `ok: true` e o Docker marcou o container como `healthy`.
A medição E2E do navegador local usou somente métricas agregadas no servidor.

## 29/11/2026 — F5 em produção

A F5 foi desenvolvida e testada na cópia `/private/tmp/neo-ranked-f5/dev`.
O diff em `/private/tmp/neo-ranked-f5/f5.patch` passou em `git apply --check`
antes da publicação dos 13 arquivos.

O contrato separa preço Pix de preço à vista genérico. Normaliza contratos
salvos, retira estoque dos campos e mantém instruções operacionais na tarefa.
A limpeza compara frases completas. Os critérios mistos, inclusive “não
comprar SSD SATA”, preservam a polaridade. Nos 27 contratos históricos, todos
continuaram válidos. Saíram 31 restrições e um campo de estoque, e 28 restrições
foram preservadas. A limpeza preservou “produtos distintos” como critério.

O livro usa o trecho do próprio item para descartar produto esgotado. Ao
descartar um candidato de lista anterior, recupera a origem da prova já guardada.
Um anúncio de 5% sem valor Pix final deixa uma lacuna explícita na entrega.
O validador aceita o valor vinculado ao Pix, inclusive com rótulo em elemento
irmão ou desconto já aplicado. Com vários vendedores na leitura atual, requer
uma região que isole a oferta. O vínculo estrutural entre oferta e região será
revalidado com o leitor da F4.

No Chromium real, a matriz passou de 42 para 48 verificações positivas. As três
divergências restantes são título e preço em S3 (F4) e retenção de leitura após
reuso de aba (F3). Os 134 testes focados passaram, incluindo a réplica com
Kingston e WD sem campo estoque e o descarte em lote com as três variantes de
motivo. Os cinco replays históricos mantiveram as contagens da F0.

A suíte integral na cópia teve 6.594 aprovados, dois ignorados e as três falhas
já observadas na F1: uma no roteador de canais e duas por bloqueio de socket
local no sandbox.

A publicação atualizou primeiro os módulos compartilhados de `core/entrega`.
A verificação no container confirmou os arquivos e a aceitação do contrato Pix.
A consulta do Postgres apontou zero jobs ativos imediatamente antes do reinício
autorizado do `neo-browser-agent`. O endpoint `/health` respondeu com sucesso
e o Docker confirmou `running healthy`. Depois foram aplicadas as mudanças do
emissor no core, com `shared/ajustes.py` antes do TOML. O teste no container do
core confirmou o contrato Pix, a configuração e a restrição “não comprar SSD SATA”.

O `config/neo.toml` permite desativar a limpeza com
`limpar_restricoes = false`. A restauração integral requer a ordem inversa
entre emissor e consumidor do contrato.

A suíte no repositório teve 6.594 aprovados e dois ignorados. Os dois testes de
socket passaram na repetição com permissão de rede local. Restou a falha
preexistente do roteador de canais.

No E2E da Amazon Brasil, sessão `38519c2c-e786-4933-a472-330c6c1257e0`, o job
`8d8617e9-5eca-4bb6-8a3c-3406a595fd39` recebeu `preco_tipo: pix`. Foram sete
decisões em 80,3 s de execução, seis ações e duas rodadas com ganho. O modelo
encerrou por leitura e prova insuficientes. A entrega ficou parcial, com zero
itens e zero lacunas Pix registradas. O aceite E2E permanece pendente e a duração
até a entrega visível ficou desconhecida. A régua foi executada no servidor e
retornou apenas métricas agregadas.

## 29/11/2026 — Revisão da sessão Amazon 38519c2c

No job `8d8617e9-5eca-4bb6-8a3c-3406a595fd39`, as duas primeiras decisões
produziram ganho de cobertura da lista. O agente abriu duas páginas de item.
Na rodada 6, o recibo de `ler_abas` trouxe dois IDs e dez endereços de pelo
menos 200 caracteres. O recibo não tinha valor em reais nem rótulo Pix. Na
rodada seguinte, o modelo desistiu sem emitir `note`. A F5 não chegou a aplicar
o validador ao preço de um candidato nessa sessão.

O leitor comum e a busca do desktop foram corrigidos em uma cópia isolada.
A leitura da oferta dá espaço ao título e à caixa de compra, inclusive um
`aside` legítimo, e mantém o censo da lista separado. Quando o DOM não permite
escolher uma única oferta, a leitura não presume qual é a selecionada.
O limite de transporte conta bytes separadamente do espaço de texto e respeita
o fechamento dos marcadores de link e preço anterior.

A busca agora carimba o bloco encontrado com `busca:<termo>`, o ID da leitura
e o endereço real. O adaptador não troca a resposta regional por um snapshot
genérico de compatibilidade. Blocos diferentes são separados antes da prova,
para que um rótulo de uma região não confirme o valor de outra. A busca por Pix
na cena S2c conserva o percentual e o valor principal como texto e deixa o preço
Pix pendente. A correção é parte da F4. Inferência de chave sem alvo explícito
continua separada.

Chromium descartável aprovou 59 verificações, incluindo título, preço e imagem
em S3, busca regional e limites. A única divergência é a retenção de provas
após reutilização de aba, prevista na F3. Passaram 91 testes focados e 6.596 na
suíte Python da cópia. As três falhas Python repetem a linha de base da fase
anterior. No Rust, foram 167 aprovados, 18 ignorados e seis falhas ligadas a
permissões, áudio e observação de processos neste ambiente. O teste Rust que
exercita a geração do script de extração e busca passou. A extensão foi
regenerada e a verificação de paridade passou.

A correção foi copiada para o repositório após a conferência de base dos nove
arquivos e da fila com zero jobs ativos. O import no container do core confirmou
o leitor e o adaptador novos. A compilação de desenvolvimento do desktop
concluiu e o binário contém o leitor corrigido. A suíte Python no repositório
repetiu 6.596 aprovados, dois ignorados e as três falhas conhecidas.

Na repetição da Amazon, sessão `cdd2bfc2-9484-4c2e-8bc4-144f03f02adb`, o job
`d84d9a99-5999-4b8a-b4b2-0b2e7e390fac` navegou e encerrou na segunda decisão,
com 23,9 s de execução e zero itens. A visão não classificou bloqueio. A sessão
não abriu páginas de produto e não exercitou a região corrigida. A regressão
segue coberta pelo Chromium descartável. A validação com páginas reais e o
reinício do servidor de navegador ficam pendentes.

## 29/11/2026 — Retomada após desistência com candidatos disponíveis

A sessão `cdd2bfc2-9484-4c2e-8bc4-144f03f02adb` abriu a busca Amazon Brasil
na rodada 1. A visão não classificou bloqueio. Na segunda rodada, o inventário
tinha 15 referências para links de produto. A prova tinha 13 destinos de
produto distintos. Sete âncoras com descrição também apareciam no inventário
fora da moldura e seis traziam valor em reais no próprio link. A decisão
`give_up` alegou falta de referências clicáveis e de prova nas páginas
individuais. O driver aceitava essa decisão sem usar as rotas já observadas.
A evidência disponível sustenta um erro de decisão e de encerramento. Ela
não demonstra que o site estivesse vazio ou ainda em carregamento.

O driver passou a expor até três ações `abrir_aba` com referência ou URL
confirmada. Quando há censo, preserva a ordem da lista e ignora candidatos
já conferidos ou descartados. Se o censo não está disponível, cruza o texto
vinculado aos links com as referências da página atual. A retomada não
promove preço de lista a prova de item nem cria URL fora do escopo do pedido.

A primeira desistência com rotas disponíveis dá uma nova rodada. Um estado
explícito de carregamento admite uma releitura com o prazo de assentamento
existente. A regra mantém a desistência terminal quando faltam rotas ou
quando a retomada correspondente já foi usada. Um bloqueio observado e
PARE continuam sendo terminais. O incidente está registrado no Zion como
`fai_20261129_jee9`.

A correção do driver foi aplicada após comparar os arquivos com a base e
verificar zero jobs ativos. O import no container confirmou a sincronização.
No repositório, passaram 73 testes focados e 6.607 da suíte completa, com dois
ignorados. Os dois testes de socket passaram na repetição com permissão local.
Restou a falha conhecida no roteador de canais.

O primeiro reteste, sessão `649c0717-a14a-4eee-945f-8dd1791c4a35`, terminou em
30,5 s e zero decisões. O traceback apontou timeout em `browser.claim`, ao
pedir a aba ao desktop antes do laço. Esse reteste não exercitou `give_up`.
A repetição `3cb92139-fe3a-4ca0-8ad8-d6f4bad7b561` conseguiu abrir a aba.
O job da repetição, `61b4ca02-2abd-4aed-8d1f-65185bb14cf3`, navegou,
pressionou uma tecla e preencheu um campo. Após três decisões e 39,3 s, a
quarta chamada ao modelo falhou com HTTP 400 do OpenRouter. O reteste passou
da segunda decisão, mas não chegou à abertura de um produto. A regressão foi
confirmada pelo teste controlado que força a mesma desistência e valida a
abertura do endereço observado. O aceite em loja real permanece pendente.

## 29/11/2026 — Anotação e retomada após a sessão eac91196

Na página identificada de um candidato, o livro aceita uma nota sem `chave`
ou com o mesmo caminho sem query. O `reading_id` resolve a URL lida, com os
parâmetros da oferta. Uma chave de outra oferta continua sujeita à verificação
de origem. Em listas, é obrigatório indicar o link observado. Desktop e
servidor usam a mesma regra de anotação.

O leitor monta o valor quando o bloco de preço fornece símbolo, parte inteira
e centavos em elementos próprios. A prova de Pix continua vinculada ao valor
da oferta. Se a página só anuncia um percentual, a entrega conserva os campos
comprovados e indica que o valor Pix não foi exibido.

Antes de encerrar por repetição da tela, ou após `EVIDENCE_EXHAUSTED`, o driver
pode mudar para uma aba já lida com campos úteis pendentes. A troca usa um passo
do orçamento existente, ocorre no máximo uma vez por URL nessa recuperação e
entra no diário com o ID da leitura. O limite global e as paradas por bloqueio
continuam valendo.

O teste de três preços Pix explícitos entrega o ranking ordenado. O teste com
desconto percentual e outra aba já lida registra a lacuna, muda para a outra
aba e mantém a entrega parcial. Passaram 204 testes focados. No Chromium,
62 verificações passaram, incluindo a reconstrução dos centavos no DOM.
Permanece a falha da F3 na retenção da leitura após reutilizar a aba. A suíte
Python teve 6.611 aprovações e duas omissões. Os dois testes de socket passaram
ao repetir com permissão local, e a falha conhecida no roteador de canais
permaneceu. O reteste em loja real está pendente.

## 29/11/2026 — Reteste da chave inferida na Amazon

A sessão `2fe852a1-584f-412a-bfe8-d2169f8b2536` rodou após a recompilação
do desktop. A leitura ainda devolveu `R$94990` e o core recusou duas notas
sem chave. O reconhecimento exigia o ID `productTitle` no próprio título
selecionado. O leitor agora também encontra esse elemento dentro do título.
O valor usa os componentes de preço, com a forma acessível como confirmação
quando o símbolo fica fora dos componentes visíveis.

O core identifica uma leitura vinculada de detalhe da Amazon Brasil pela rota
de produto e pelo controle de compra no texto da própria página. Esse caminho
funciona quando o leitor não informa o tipo ou o censo está incompleto. O
sufixo de busca `/ref=sr_…` deixa de distinguir a página da listagem, enquanto a
query que pode identificar a oferta continua na chave. O recibo informa quais
leituras aceitam omitir a chave. Quando o preço Pix é a última pendência e o
texto só anuncia um desconto, o recibo orienta seguir para outro candidato.

O replay das duas leituras daquele job reconheceu as abas B e C. A nota de B
gravou o nome e registrou a lacuna Pix. Passaram 207 testes focados e o teste
Rust do script de leitura em lote. No Chromium, 64 verificações passaram e
permaneceu a falha da F3 na retenção após reutilizar uma aba. O core recarregou
pela sincronização habitual, e o desktop recompilado reconectou.

O primeiro reteste caiu durante uma recarga do core. O seguinte expôs uma
incompatibilidade na inicialização. Os adaptadores de navegador passaram a
consumir apenas os campos que pertencem a `DeliveryConfig`, pois a seção
compartilhada também reúne opções para outros fluxos de entrega.

O reteste direcionado `c1ea6265-f217-4216-b1f3-c41c75dc5a27` terminou
`completed` em 42,0 s e seis passos. As notas de SanDisk Plus e Kingston NV3
foram aceitas na página de cada produto, com nome, link e miniatura. Ambos
anunciavam 5% de desconto no Pix sem exibir o valor final. As notas ao vivo
vieram com chave explícita. A anotação sem chave foi verificada no replay do
incidente, e o ranking de três produtos foi verificado no teste controlado.

## 29/11/2026 — Evidência da retomada da lista após o painel

A sessão `4d718050-9229-4cbb-8751-2c9281f059c5`, job `15beafd2`, terminou
em `sem_avanco` após 126,5 s de execução. O diário registrou 22 decisões,
21 ações executadas e ganho de evidência nas rodadas 1, 9, 12 e 17. Na 8,
uma releitura de lote devolveu os mesmos dois IDs. Na 22, a guarda recusou
o botão de fechar do painel do Kingston. A abertura da rodada 23 registrou
a parada, com cerca de 24 s sem ganho após a rodada 17. O painel continuava
aberto na captura final, com a aba Pix selecionada e a explicação genérica.
Restavam candidatos na lista. A busca verificou nome, link e miniatura em
três páginas e terminou com zero preços Pix confirmados.

As 23 aberturas de rodada e as 22 decisões vêm da régua e da conferência
dos eventos do diário. O parser atual conta IDs com o prefixo `reading_id=`
e deixa de contar os dois IDs do recibo textual da releitura recusada.
A primeira intervenção hipotética com o limite padrão da régua de seis
rodadas é uma simulação. No job, a intervenção observada foi o freio de
tela repetida na abertura da rodada 23. Do pedido até o registro da
notificação no servidor passaram 147,8 s.

O reteste direcionado `c1ea6265` acima confirma o caminho de anotação na
mesma loja. O driver da réplica abaixo também aceita os campos do primeiro
produto antes de parar. O novo ponto coberto é a continuação da busca
quando já existe prova parcial.

### Réplica do driver

`tests/test_ranked_payment_panel.py` usa o driver, o livro, a validação e
o portão reais, com snapshots e ações do modelo roteirizados. A base reproduz a
recusa e a parada depois de preservar os campos do primeiro produto.
A cópia isolada testou uma retomada única da aba de origem, pelo caminho
de recuperação existente, quando a lista preservada tinha candidato
inédito no domínio do contrato. O protótipo manteve a guarda do painel.

| Cena | Base | Protótipo isolado |
|---|---|---|
| Painel genérico e segundo produto com Pix explícito | 6 passos, 1 página aberta, 0 preços confirmados | 11 passos, 2 páginas abertas, 1 preço confirmado na segunda página |
| Preço útil no painel | Fechamento vetado, R$ 95,00 confirmado | Fechamento vetado, R$ 95,00 confirmado |
| Painel genérico e lista sem outro candidato | Parada em 6 passos, 1 página aberta | Parada em 6 passos, 1 página aberta |
| PARE com painel aberto | Cancelamento em 4 passos, 1 página aberta | Cancelamento em 4 passos, 1 página aberta |

A primeira cena ficou parcial nas duas versões. O primeiro preço
continuava sem prova e ainda podia afetar o ranking. O aumento de passos
na cópia mede trabalho que a base interrompia. A latência em loja real
segue pendente.

No Edge headless com perfil descartável, o leitor real foi exercitado com
um diálogo fora da caixa de oferta. A região de oferta mostrou o desconto
percentual nos dois casos. A leitura direta do painel confirmou R$ 90,00
quando o valor estava presente e deixou o preço pendente quando havia só
texto genérico. A leitura com limite reduzido sinalizou corte nos dois
casos. Esse teste separa a prova da caixa de compra da prova do diálogo e
justifica testar a propagação do truncamento até o livro na F2.1.

Na base, a suíte focada teve **62 aprovações e uma falha esperada**. Com
`--runxfail`, a falha apontou especificamente a ausência de retomada da
lista. A cópia isolada teve **63 aprovações** com `--runxfail`. A execução
usou, a partir de `neo-core`:

```sh
.venv/bin/python -m pytest -q --runxfail tests/test_ranked_payment_panel.py::test_payment_panel_without_explicit_pix_does_not_end_search
.venv/bin/python -m pytest -q tests/test_ranked_payment_panel.py tests/test_ranked_progress.py tests/test_ranked_give_up.py tests/test_ranked_pix.py tests/test_ranked_evidence_region.py tests/browser_local/test_painel_triagem.py
```

A suíte ampliada (`tests/browser_local`, `tests/test_ranked_*.py` e
`tests/test_delivery_*.py`) teve **1.298 aprovações e uma falha esperada**
na base, e **1.299 aprovações** na cópia com `--runxfail`.

A cópia isolada valida a retomada da lista no cenário roteirizado.
A política de fechamento, a revalidação de refs, o percurso no teto de
abas e a medição E2E fazem parte da implementação da F2.1.
