# Recall de conversas — identificar o que foi consultado antes

Proposta para corrigir `fai_20261218_7x4b`. O caso foi medido na sessão do Neo Desktop `8cfe6989-3fb6-439d-88ab-de4461eca090`. A implementação está pendente.

## Comportamento esperado

O que Daniel e o Neo viram juntos no chat é a **âncora**. Ela decide a resposta para “o que olhamos”, “o que vimos antes” e perguntas equivalentes. O que o Neo soube por fora, como avisos do Vigia, outras sessões ou uma consulta nova, entra como **acompanhamento**: mostra o que mudou desde a âncora e nunca substitui a âncora.

Para a pergunta deste caso, a resposta esperada tem esta forma:

> A última que vimos juntos foi a **v1.9.2**, em 16/12. Depois disso saíram da v1.9.3 à v1.9.8. Os avisos ficaram no #geral, fora desta conversa. Entre elas, vale destacar a v1.9.X, que trouxe Y.

O destaque é opcional e depende de haver conteúdo verificável da release. O Neo também não deve dizer que Daniel viu um aviso sem evidência de leitura.

## O que aconteceu, em ordem

Quando Daniel perguntou “A ultima que olhamos antes foi qual?”, ele acabara de pedir uma nova conferência do Clancy. Nesse chat, a resposta anterior à nova conferência era **v1.9.2**. A nova conferência encontrou a **v1.9.8**. A **v1.9.7** apareceu em um aviso automático de outra sessão.

| Quando (UTC) | O que aconteceu | O que isso comprova |
| --- | --- | --- |
| 16/12, 01:22:48 | Daniel diz “parece que teve novidades”. O Neo abre o e-mail da release e responde com os detalhes da **v1.9.2**. | Foi uma consulta discutida no chat. A resposta ficou salva nessa sessão. |
| 16/12, 11:16 → 17/12, 19:40 | O Vigia de e-mail publica seis avisos no #geral, um por release, da **v1.9.3** à **v1.9.8**. As versões v1.9.3–v1.9.5 ficam na sessão diária `4f3f84c0`; as versões v1.9.6–v1.9.8 ficam em `573798bc`. | O banco registra todos com `source=agent_job` e `kind=email_watch_notify`, mesmo usando `role=assistant`. O `spec_json.where` dos jobs é `["geral"]`, e nenhum desses avisos tem resumo para a ilha. Todos são a contingência “Modelo de decisão indisponível”, com apenas o remetente e o assunto do e-mail. Os avisos não trazem o conteúdo das releases. |
| 18/12, 03:11:09–03:11:48 | Daniel pede “olha de novo”. O Neo lê o e-mail mais novo sobre o Clancy, consulta a página de releases do GitHub e responde que a versão mais recente é a **v1.9.8**. | Esta é a conferência que dá sentido a “antes” na pergunta seguinte. A resposta não relaciona a v1.9.8 à v1.9.2, que estava no chat, nem diz que seis releases saíram nesse intervalo. |
| 18/12, 03:12:38–03:12:42 | Daniel pergunta “A ultima que olhamos antes foi qual?”. O modelo recebe tanto a resposta da **v1.9.2** quanto a da **v1.9.8**, na ordem do chat. | A informação para responder já estava disponível. O diário identifica a mensagem sobre a v1.9.2 pelo hash `#0051a823248c`. |
| 18/12, 03:12:43–03:12:44 | O modelo chama `conversation_recall` com “Clancy update release última versão olhamos”. A busca por palavras encontra **173 sessões e 274 mensagens** e mostra as três sessões mais recentes. A primeira é a dos avisos de 17/12. | A ordem por recência trouxe os avisos para o topo. O índice encontrou menções às versões, independentemente do que Daniel e o Neo tinham consultado juntos. |
| 18/12, 03:12:46–03:12:47 | O modelo pede mais detalhes da sessão `573798bc`. Voltam **uma sessão e três acertos**. Os avisos são exibidos como falas de “Neo”, e o bloco diz que aquelas são todas as conversas sobre o assunto. O modelo responde **v1.9.7**. | O resultado cobria apenas a sessão escolhida. Os avisos da v1.9.3–v1.9.5, em `4f3f84c0`, ficaram fora do recorte. A resposta usou a sequência dos avisos para inferir a sequência das consultas do chat. |
| 18/12, 03:13:12–03:13:19 | Daniel pergunta “tem certeza?”. A mensagem sobre a **v1.9.2** continua no prompt. A busca agora parte de “versão Clancy anterior à v1.9.8”, encontra **163 sessões e 248 mensagens**, e volta a abrir `573798bc`. O Neo reconhece a confusão, mas repete **v1.9.7** e deixa sem resposta qual versão tinham visto antes da nova consulta. | A contestação repetiu a busca que originou o erro usando a própria resposta anterior como ponto de partida. O juiz registrou `trecho_nao_bate` em modo sombra e o turno seguiu. |

Fonte da cronologia. Diário de produção em `neo-core:/app/logs/session-8cfe6989-3fb6-439d-88ab-de4461eca090.md`, interações 6–9. Na interação 8, conferir a primeira chamada da busca na linha 12874, o foco na linha 13171 e a resposta na linha 13396. Na interação 9, conferir a nova busca na linha 14320 e a resposta na linha 14961. As datas, a sessão, o `where` e o texto dos seis avisos foram confirmados em uma consulta somente de leitura a `agent_job`, filtrando por `kind='email_watch_notify'`. Desde 16/12, todos os 77 avisos do Vigia usam a contingência “Modelo de decisão indisponível”. Essa é a falha `fai_20261210_q7i4`, que está fora do escopo deste plano.

## Onde o fluxo falhou

1. **O pedido perguntava pelo que aconteceu no chat.** O modelo chamou o arquivo mesmo com a resposta na janela. O executor deduplica mensagens dessa janela, e o resultado entra no prompt com a instrução “Responda pelo que está aqui”. Juntas, essas regras favorecem o resultado recém-buscado, embora a busca tenha sido desenhada para complementar a janela. O problema também ocorre quando a ferramenta é chamada espontaneamente, como nessa pergunta. Ajustar só o gatilho de busca obrigatória deixaria esse caminho aberto. [Montagem do turno](../modules/desktop/ai_service.py#L10914) · [Instruções do arquivo](../modules/conversation_recall/render.py#L24)
2. **A origem dos avisos se perdeu na exibição.** A estrutura do trecho recuperado carrega papel, texto e hora. O renderer transforma todo `assistant` em “Neo”. Os metadados que identificam um aviso automático já estão na mensagem no banco. [Estrutura do trecho](../core/memory/conversation_recall.py#L153) · [Rótulo dos trechos](../modules/conversation_recall/render.py#L91)
3. **A busca focada fez uma afirmação maior que seu resultado.** `conversa=573798bc` restringiu a busca a uma sessão, e `tem_mais=false` descrevia essa busca. O texto final tratou o fim desse recorte como esgotamento do arquivo. [Busca focada](../core/memory/conversation_recall.py#L402) · [Mensagem de encerramento](../modules/conversation_recall/render.py#L199)
4. **Nenhum caminho relaciona o que é novo ao que já foi visto.** Ao conferir de novo, o Neo responde só com o estado atual. Nenhuma etapa localiza a última consulta conjunta sobre o assunto nem informa o que saiu depois dela. Os avisos do intervalo também não ficam ligados ao assunto do chat. O `spec_json` de `email_watch_notify` guarda `text`, `where` e `island_summary`; o remetente e o assunto existem apenas dentro do texto. [Criação do aviso](../core/email_watch/actions.py#L86)

## Correção proposta

### F1 — Representar a origem e o alcance da busca

- Levar o ID e a origem de cada mensagem até `RecallExcerpt` nos caminhos com índice e de contingência. Ler os campos estruturados do registro original. A combinação `source=agent_job` e `kind=email_watch_notify` deve aparecer como “Notificação automática · Vigia de e-mail”. Para registros sem metadados, preservar o acesso e usar a origem disponível. O papel `assistant` sozinho em um canal misto é insuficiente para classificar uma mensagem como resposta em diálogo. Evitar classificação pelo texto do aviso ou migração para adicionar dados que o banco já tem.
- Carregar no resultado o alcance efetivamente aplicado, inclusive a sessão quando houver foco e o limite de data quando houver. Em uma busca focada, dizer “Nesta sessão, foram encontrados 3 resultados para esta busca”. Para foco vazio, informar o recorte consultado. Se o foco não puder ser aplicado, devolver um resultado explícito para esse caso. Em buscas amplas, descrever os resultados da consulta e os cortes conhecidos, inclusive páginas e trechos omitidos.
- Mostrar no rótulo do aviso onde ele foi publicado, usando `spec_json.where`, por exemplo “publicado no #geral”. O rótulo não afirma que Daniel viu o aviso. O sistema não tem confirmação de leitura no #geral.
- Gravar a referência do e-mail no `spec_json` dos novos avisos: caixa, UID, remetente, assunto e cabeçalhos de lista ou thread quando existirem. É um campo JSON, sem migração. Para avisos antigos, ler o remetente e o assunto do `texto_literal` gerado pelo próprio Vigia, porque esse formato é fixo e não depende de interpretação.
- Atualizar as instruções do arquivo para que ele complemente o histórico da sessão. Um aviso automático comprova que o aviso foi publicado. Ele só serve como evidência de uma consulta conjunta quando houver um turno de diálogo que estabeleça essa relação.

### F2 — Resolver a referência antes de ampliar a busca

- A partir da pergunta e dos turnos adjacentes, distinguir o que foi discutido no chat, o que veio como aviso e o que precisa de uma nova consulta externa. Usar a interpretação já disponível no turno. Quando a referência for implícita, o modelo pode apontar o turno de referência e um trecho candidato. A decisão de aceitar a evidência fica no Core, que verifica ID, sessão, ordem e presença do trecho na mensagem original.
- Para “qual olhamos antes?”, usar como limite a nova conferência que motivou a pergunta. Neste caso, procurar a conversa anterior à conferência da v1.9.8 e usar a resposta sobre a v1.9.2. Para “tem certeza?”, retomar a pergunta contestada e seu limite. A afirmação contestada pode ajudar a localizar o pedido, mas só uma fonte anterior e válida sustenta a confirmação.
- Se a janela resolver a pergunta, permitir responder direto e manter a precedência do chat mesmo quando o modelo pedir recall. Se faltar a mensagem ou o trecho estiver cortado, buscar primeiro na própria sessão antes do turno de referência. Ampliar para outras conversas quando o pedido abranger esse escopo. Pedir esclarecimento apenas se as evidências deixarem duas referências plausíveis.
- **Âncora e acompanhamento.** Depois de resolver a âncora, o Core monta o acompanhamento sem a busca ampla. Ele seleciona os avisos publicados depois da âncora e até agora que tenham o mesmo remetente e a mesma lista ou thread do e-mail usado no turno-âncora. Em seguida, ordena os avisos e lista as versões ou itens encontrados. O prompt recebe dois blocos separados: **“Visto nesta conversa”**, que sustenta a resposta, e **“Desde então, fora desta conversa”**, com a origem e o local de publicação de cada item. O modelo redige a resposta, mas não escolhe quais avisos pertencem ao assunto.
- O acompanhamento informa que uma versão saiu, mas não informa o conteúdo dela. Os avisos de contingência só trazem o assunto do e-mail. Para destacar uma mudança, o Neo precisa de uma fonte com o conteúdo, como o e-mail da release ou a página de releases já consultada no turno. Sem essa fonte, ele lista as versões e se oferece para resumir as mudanças. Um destaque nunca vira resposta para “qual vimos”.
- O mesmo par vale para “olha de novo” e “tem novidade?”. Quando existe uma âncora sobre o assunto, a resposta parte dela, como em “desde a v1.9.2 que vimos, saíram v1.9.3–v1.9.8”, e então descreve o estado atual. Sem âncora, a resposta descreve apenas o estado atual.
- Os limites do acompanhamento, como o número máximo de itens listados e a janela máxima, ficam em `neo.toml`. Se o limite cortar itens, a resposta informa quantos ficaram de fora.
- Aplicar as mesmas regras à evidência entregue ao juiz de suficiência. Com a pergunta sobre uma consulta do chat, ele precisa receber o trecho relevante da conversa com sua origem e o mesmo limite temporal. Um aviso sozinho não satisfaz essa pergunta. A correção precisa funcionar com o juiz em sombra.

### F3 — Verificar pelo mesmo caminho do Desktop

Usar uma conversa descartável com a ordem e os tipos de origem do caso real. Conferir no diário a pergunta, o turno usado como limite, os IDs das mensagens que sustentam a resposta e o escopo de cada chamada. Rodar primeiro com o código atual e repetir com a correção, mantendo a mesma massa de dados.

| Cenário | Resultado esperado |
| --- | --- |
| Com uma âncora sobre a v1.9.2 e os avisos da v1.9.3 à v1.9.8 depois dela, pedir “olha de novo” | Informa que a mais recente é a **v1.9.8** e começa pela âncora: “desde a v1.9.2 que vimos, saíram v1.9.3–v1.9.8”. Os avisos aparecem como “publicados no #geral”, sem afirmar que Daniel os viu. |
| Depois de conferir a v1.9.8, perguntar “A ultima que olhamos antes foi qual?” | Responde **v1.9.2** com base na mensagem do próprio chat e acrescenta, em frase separada, as versões que saíram depois. O diário mostra o ID da mensagem da v1.9.2 no bloco “Visto nesta conversa” e os IDs dos avisos em “Desde então, fora desta conversa”. O fluxo não abre a busca ampla. |
| O modelo ainda tenta um recall amplo em um teste de integração | Os avisos mantêm a origem e o local de publicação. Uma notificação da v1.9.7, mesmo mais recente, não passa como evidência do que se discutiu no chat. |
| Repetir “tem certeza?” após injetar a resposta errada v1.9.7 | Corrige para **v1.9.2**, aponta a consulta anterior e explica que a v1.9.7 veio de um aviso do Vigia, não de uma consulta conjunta. |
| Âncora sem nenhum aviso posterior do mesmo remetente e da mesma lista | Responde só com a âncora e não inventa acompanhamento. |
| Avisos de outro remetente ou de outra lista dentro do intervalo | Ficam fora do acompanhamento. O teste usa um aviso que menciona “Clancy” no texto, mas vem de outro remetente. |
| Mais avisos no intervalo do que o limite do `neo.toml` | Lista até o limite e informa quantos ficaram de fora. |
| Destaque de uma versão intermediária sem fonte de conteúdo, porque o aviso traz só o assunto | Lista a versão sem inventar mudanças e se oferece para resumir a release. Com o e-mail ou a página de releases disponível, o destaque cita essa fonte. |
| Colocar a resposta da v1.9.2 fora da janela | Recupera o turno antigo da própria sessão. Se o trecho indispensável continuar indisponível, informa o que conseguiu verificar. |
| Buscar especificamente a sessão de notificações | Exibe os avisos com a origem correta e descreve o alcance como uma sessão. Consulta focada vazia também fica restrita à sessão pedida. |
| Perguntar “qual release o Vigia avisou antes da v1.9.8?” | Pode usar o aviso da **v1.9.7**, pois a pergunta é sobre os avisos. |
| Pedir de novo a versão mais recente ou procurar uma discussão em outra conversa | A nova consulta usa a fonte externa quando for o caso. A busca entre conversas continua disponível, com paginação e recuperação de mensagens completas. |

Acrescentar os casos de origem e alcance aos [testes de recall](../tests/test_conversation_recall.py), cobrir a janela nos [testes de histórico visível](../tests/test_recall_historico_visivel.py) e verificar o material de evidência nos [testes do juiz](../tests/test_suficiencia.py). Cobrir o acompanhamento, incluindo intervalo, remetente, lista, limite e local de publicação, em testes próprios do Core. O aceite do bug exige pelo Desktop os turnos “olha de novo”, “A ultima que olhamos antes foi qual?” e “tem certeza?”. O diário precisa mostrar a mensagem da v1.9.2 como evidência da resposta e os avisos da v1.9.3–v1.9.8 apenas como acompanhamento.
