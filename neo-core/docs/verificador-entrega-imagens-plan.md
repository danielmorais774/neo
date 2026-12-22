# Verificador de entrega de imagens do Neo

**Estado** · Proposta para revisão. As fases abaixo estão pendentes.

**Objetivo** · Toda imagem entregue deve estar acessível ao destinatário e vir acompanhada apenas das afirmações que o Neo consegue sustentar. Para uma edição, o verificador deve conferir também o que mudou e o que precisava ser preservado.

## 1. Evidência e ponto de partida

- Na sessão `fe8c1619-a281-4743-b6e7-15fbbcc02273`, o Neo declarou que havia colocado bandeiras sob os emblemas após chamar o ajuste com `adicionar: []`. As versões publicadas 1, 2 e 5 têm o mesmo SHA-256. A continuação também partiu de uma versão antiga e perdeu quatro bandeiras já resolvidas. A versão 13 foi conferida visualmente e tem os cinco pares na ordem correta. Na busca por Gana, o nome em português ficou sem candidatos e `Flag of Ghana` resolveu o item. O diário não registra recusa da Wikimedia. Zion `fai_20261130_huzh`.
- Nas sessões `dacb0d52` e `7ec3a2d8`, o Neo desenhou aproximações de escudos e apresentou-as como os emblemas pedidos. A inspeção do desenho pôde confirmar sua disposição, mas não sua origem. Zion `fai_20261130_hx6e`.
- Nas sessões `2905041a` e `983aa6ba`, a saída do renderizador ou uma referência de chat aparentou concluir uma entrega apesar de itens ausentes ou de um arquivo ainda fora do catálogo. A composição e a validação de marcadores já ganharam proteções específicas. Esses casos entram no replay comum. Zion `fai_20261130_fmwv` e `fai_20261130_66fd`.

O Neo já tem o [recibo de composição](../core/composition/png.py), o [catálogo de arquivos](../core/files/store.py), a [autorização de URLs inline](../core/authority/images.py), a [ingestão de capturas de jobs](../core/jobs/screenshots.py) e o [desfecho estruturado](../core/entrega/turno.py). A composição atual comprova a cobertura do contrato de renderização. O novo verificador associa esse contrato à mudança solicitada e estende as mesmas garantias de entrega às demais origens.

Documentos de referência · [Composição verificada](composicao-imagens-verificada-plan.md), [composição como tool do cérebro](composicao-como-tool-do-cerebro-plan.md) e [File Store](file-store-plan.md).

## 2. Escopo

O mesmo fluxo deve atender imagens encontradas na web, imagens pedidas como fonte oficial ou foto real, imagens geradas, edições, composições, capturas de tela e imagens de anexos ou arquivos que o usuário pede para exibir. A primeira integração cobre composição e entrega no chat. As integrações seguintes cobrem os produtores e canais existentes, incluindo anexos de jobs, conforme o inventário da F0. Geração e edição livre entram pelo mesmo contrato quando houver produtor disponível.

O rigor depende da finalidade. Uma miniatura opcional pode faltar sem invalidar o trabalho principal. Uma captura solicitada é parte da entrega. Uma imagem ilustrativa pode acompanhar o resultado se identificada como ilustração. Uma imagem exigida como oficial precisa de evidência de origem e identidade compatível com essa afirmação. Um pedido para mostrar novamente um anexo já autorizado pode reaproveitar sua evidência, revalidando o acesso do destinatário.

## 3. Classes de defeito e cobertura

| Classe | Onde aparece | Invariante a impor | Onde mais se aplica |
| --- | --- | --- | --- |
| Mudança solicitada ausente ou errada | Ajuste vazio, troca do item errado, ordem incorreta | Verificar as operações pedidas contra o antes e o depois, incluindo o que devia permanecer | Remover marca d’água, recortar, alterar fundo, corrigir texto ou reordenar páginas exportadas como imagem |
| Trabalho retomado da versão errada | Rascunho descartado, resposta atrasada, ajuste concorrente | Prender cada edição à versão de origem e exigir a revisão vigente para atualizar ou publicar | Edição de anexo, tentativa posterior de geração e jobs retomados |
| Identidade ou procedência indevida | Ilustração entregue como escudo real, foto de outra variante, URL inventada | Vincular o arquivo a evidência confiável da entidade e do tipo de origem exigidos | Produto, pessoa, documento digitalizado, gráfico atribuído a uma fonte |
| Cobertura ou associação incorreta | Itens omitidos, repetidos ou emparelhados com o item errado | Conferir IDs, cardinalidade e relações exigidas individualmente | Legendas trocadas, antes/depois invertido, captura da aba errada |
| Artefato inválido, incompleto ou inutilizável | HTML com HTTP 200, imagem truncada, transparente, dimensões erradas, arquivo expirado | Validar conteúdo, formato, limites e disponibilidade conforme o pedido e a rota de entrega | Arquivo baixável com prévia quebrada, exportação com extensão errada, captura em branco |
| Captura, edição ou geração com conteúdo incorreto | Página desatualizada, recorte exclui o alvo, texto incorreto, elementos alterados fora da área solicitada | Usar metadados e checagens determinísticas quando disponíveis. Registrar checagem visual e incerteza nos demais casos | Prints de etapas, edição localizada, imagens com texto e materiais ilustrativos |
| Recuperação repete a mesma falha | Busca sem candidatos, 429, download interrompido | Distinguir causas, preservar resultados válidos e repetir apenas o passo recuperável com limite | Pesquisa, renderização, upload, download e reenvio |
| Resposta ou canal exagera o que foi entregue | Texto contradiz o resultado, anexo antigo, referência sem arquivo, prévia que o cliente falhou em renderizar | Gerar afirmações e anexos a partir do resultado verificado e distinguir disponibilidade de exibição no cliente | Chat normal, streaming, retorno de job e histórico |

## 4. Contrato, evidência e decisão

### Pedido e operações esperadas

Antes que o produtor execute, registrar no servidor a finalidade da imagem, o turno, a referência autorizada e as condições obrigatórias. Guardar também preferências e itens opcionais. Uma condição pode exigir identidade, origem, quantidade, ordem, posição relativa, formato, dimensões, texto ou preservação de uma região. Uma edição deve vincular as operações à versão e ao hash de origem, com IDs resolvidos pelo servidor quando disponíveis.

O cérebro propõe a interpretação estruturada do pedido. A interpretação fica persistida antes da execução, com referência aos trechos do pedido que sustentam as condições. O compilador valida campos, referências e operações, reaproveita fatos explícitos que o código já consegue verificar e aponta condições sem verificador disponível. A tool executora recebe o contrato persistido e não pode redefinir suas condições para acomodar o que conseguiu produzir. Uma edição solicitada com operações vazias ou inconsistentes pede nova interpretação dentro do turno e, se continuar sem solução, informa a limitação. Pedir esclarecimento quando a escolha entre interpretações mudar materialmente a entrega.

O contrato é uma representação do pedido, sujeita a erro de interpretação. A F0 inclui exemplos em que a interpretação perde um requisito ou aceita outra mudança qualquer. Uma checagem semântica auxiliar pode detectar omissões, usando o pedido original e o contrato. Seu parecer nunca substitui uma evidência de execução ou eleva uma condição incerta a verificada.

### Evidência por condição

| Condição | Evidência e verificação |
| --- | --- |
| Arquivo certo e acessível | Registro autorizado, hash ligado à versão, caminho por canal, bytes decodificáveis, formato real e limites de tamanho e pixels. A disponibilidade no servidor é distinta do carregamento no cliente. |
| Origem, identidade e atualidade | Evidência emitida pelo produtor confiável. Para web, vínculo da entidade com a mídia em fonte apropriada e com os bytes efetivamente coletados. Para captura, contexto do job, página ou janela e instante da captura. Para geração, registro do produtor e linhagem dos arquivos usados. |
| Mudança, preservação e composição | Comparar condições com o contrato anterior e com o recibo de saída. Usar IDs, regiões, caixas dos itens, ordem e resultados da renderização. Um hash diferente prova bytes diferentes. Mudanças só em metadados podem manter os pixels iguais e precisam de uma regra própria quando expressamente solicitadas. |
| Conteúdo sem prova estrutural | OCR, comparação de regiões ou inspeção visual conforme a condição. Registrar método e limite. Sem evidência suficiente, a condição fica inconclusiva. Visão pode descrever conteúdo aparente e jamais comprova autenticidade de uma fonte por semelhança. |

Cada condição obrigatória termina em **verificada**, **violada** ou **inconclusiva**, com seu motivo e referência de evidência. Um defeito de infraestrutura retorna um motivo recuperável distinto da ausência de candidatos ou da falta de evidência. O verificador decide se a entrega é completa, parcial ou bloqueada. Entrega parcial exige autorização aplicável ao pedido e indicação do que falta. Uma imagem criativa pode ser entregue como gerada, com suas incertezas declaradas, quando o contrato não exige garantia adicional. Um pedido de edição já satisfeito recebe o estado sem alteração necessária somente com evidência de que a origem já atende ao pedido.

### Estado persistido e recuperação

- Distinguir a última versão publicada do rascunho vigente. Atualizar e publicar com expectativa de revisão, sob a proteção transacional da sessão. Uma chamada obsoleta devolve o rascunho vigente e preserva a evidência acumulada. Voltar a uma versão anterior exige uma operação explícita de restauração ou derivação.
- Usar uma chave de idempotência por operação e revisão. Repetir a chamada pode devolver o resultado da tentativa anterior. Uma execução atrasada não publica quando sua revisão perdeu a vigência. Manter a proteção na publicação, inclusive se a renderização ocorrer fora da transação.
- Preservar os itens confirmados e tentar somente os pendentes. Sem candidatos, variar grafia, aliases, idioma ou fonte, priorizando referências com identidade conhecida. Para falha transitória, respeitar limites e espera do provedor. Se o orçamento terminar, registrar a causa e a pendência. Pedir ajuda ao usuário quando ele pode resolver identidade, obter acesso ou decidir sobre uma entrega parcial.

### Publicação e resposta

Reusar o catálogo e os adaptadores existentes. O candidato pode estar armazenado para edição ou reexecução antes de estar liberado para entrega. Vincular o recibo ao hash, à versão e ao arquivo efetivamente publicado. A validação de publicação cobre o artefato. A validação de entrega cobre referências, legenda, canal e destinatário. Em caminhos locais que dependem do cliente, reportar separadamente acesso autorizado, download e renderização quando houver confirmação do cliente.

O bloco de entrega deve ser renderizado a partir do veredito e das evidências. Para turnos de imagem, afirmar que uma condição foi cumprida e emitir anexos são funções desse bloco. Texto livre pode contextualizar, com controle de saída para impedir que afirmações contraditórias, links ou marcadores manuais contornem o veredito. Aplicar a mesma regra após as transformações de texto e antes de enviar o evento ao cliente. No streaming, reter confirmações de entrega e referências até a decisão final. Conferir tanto a resposta imediata quanto o histórico exibido.

Reaproveitar a autorização de URLs com sua identidade completa e a autorização de arquivos, incluindo reapresentação entre turnos. Vincular evidência ao usuário, sessão ou job e à revisão. O diário deve registrar códigos, referências internas, duração e estado das condições, sem incluir bytes de imagens privadas ou URLs com parâmetros sensíveis.

## 5. Fases e critérios de aceite

| Fase | Trabalho | Critério de aceite |
| --- | --- | --- |
| F0 · Inventário e linha de base | Mapear produtores, saídas, transformações e canais de chat, catálogo, jobs e clientes. Montar corpus com incidentes, casos válidos e falhas injetadas. Medir os resultados atuais no replay e nos diários. | Cada caminho tem responsável pela evidência, ponto de publicação e teste associado. Os incidentes têm resultados esperados e pelo menos um caso válido correspondente. |
| F1 · Contrato e veredito | Definir condições tipadas, evidência, erros recuperáveis e resultado por condição. Integrar catálogo, liberação da entrega e desfecho, inicialmente em observação nos caminhos migrados. | Casos offline distinguem íntegro, violado e inconclusivo. URLs, referências antigas autorizadas e anexos opcionais válidos continuam funcionando. Afirmações sem evidência aparecem no diário. |
| F2 · Edição e composição | Conectar o contrato do turno, rascunho vigente, operações, recibo e publicação. Cobrir layout e preservação. Tratar conflito e idempotência. | Replay prova que edição vazia, mudança irrelevante, versão concorrente e posicionamento incorreto não saem como sucesso. Edições válidas conservam os itens e as propriedades requeridos. |
| F3 · Origens e recuperação | Integrar web, capturas, anexos e produtores de geração ou edição disponíveis. Registrar proveniência, usar evidência de captura e tratar recuperação com orçamento. | Os casos de identidade falsa e entrega quebrada são contidos. Não encontrado e falha transitória produzem efeitos distintos. Falha recuperável preserva evidência confirmada, e ausência de evidência visual permanece explícita. |
| F4 · Resposta e clientes | Cobrir streaming, histórico, retorno de job, prévia e download. Exercitar referências inexistentes, arquivo errado, expiração, cliente sem prévia e erros de renderização. | Uma imagem aceita rende prévia ou download conforme o canal. Uma imagem recusada não reaparece por marcador, legenda, texto livre ou entrega tardia. Falha no cliente aparece como tal. |
| F5 · Ativação gradual | Ativar por origem e canal depois do replay, da observação e do E2E. Manter configuração em `neo.toml` e rollback por rota. | Zero falso sucesso no corpus obrigatório. Fluxos válidos e regressões de cliente passam. Documentar p50/p95, falsos bloqueios, tentativas e divergências observadas antes de ampliar a ativação. |

Medir por origem e canal a taxa de falso sucesso, os bloqueios indevidos, condições inconclusivas, publicação de imagem parcial, retrabalho por revisão e falhas de prévia ou download. Comparar p50/p95 e custo de verificação antes e depois. Fixar orçamento de latência, tentativas e chamadas de visão após a linha de base da F0. A ativação em observação deve preservar os controles de acesso e integridade que já existem.

## 6. Regressões e roteiro de E2E

| Caso | Como exercitar | Evidência de aceite |
| --- | --- | --- |
| Sessão dos emblemas | Replay com ajuste vazio, quatro bandeiras resolvidas, busca de Gana sem candidatos, ID obsoleto e nova tentativa com variante válida. | Preservar os quatro itens. Publicar somente quando cada bandeira estiver abaixo do emblema correspondente. Com busca esgotada, informar o pendente sem anexar a imagem anterior como resultado da edição. |
| Edição com remoção e ordem | Pedir que o Neo retire o segundo item e inverta os dois últimos. Injetar mudança só no fundo e alterações concorrentes no replay. | Exigir remoção e ordem certas, preservar os demais itens e impedir que uma execução atrasada publique. |
| Imagem real e ilustração | Usar um logo oficial no fixture, uma reprodução visualmente semelhante e uma fonte apontando para a entidade errada. Repetir o caso pedindo explicitamente uma ilustração. | A imagem oficial tem vínculo de origem. A reprodução é aceita somente quando compatível com o pedido e descrita como ilustração. |
| Captura e arquivo | Usar captura da aba errada, anexo antigo homônimo, arquivo expirado, extensão trocada, imagem truncada, transparente e URL com HTML em vez de bytes de imagem. | Evidência incompatível ou artefato inválido bloqueiam a entrega correspondente. A ausência de captura opcional não derruba o resultado principal. |
| Edição livre e geração | Em fixture, fazer recorte que exclui o assunto, trocar elementos fora da área solicitada, e gerar imagem cujo texto é diferente do pedido. | Comprovar condições verificáveis, declarar as inconclusivas e bloquear afirmação de edição validada quando uma condição obrigatória falhar. |
| Resposta final e canal | Injetar sucesso falso no texto livre, `[[IMAGE:file:NA]]`, troca de ID entre preview e download e falha de renderização no cliente. | O texto final e o histórico refletem o veredito. O anexo disponível aponta para o arquivo correto, e a interface distingue disponibilidade da prévia. |

Usar fixtures locais e determinísticas para falhas de rede, corrida e retornos de visão. Usar E2E no Desktop e no painel para conferir diário, recibo, imagem visível e arquivo baixado. Os prompts abaixo são para a rodada após a implementação. No caso de edição, executar o primeiro e o segundo na mesma conversa. Para a prova de origem, usar uma conversa nova.

```text
Monte uma imagem sem título com os emblemas das seleções de Bélgica, Países Baixos, França, Alemanha e Gana, nessa ordem.
```

```text
Coloque a bandeira de cada país logo abaixo do seu emblema. Preserve os cinco emblemas, a ordem e a ausência de título.
```

```text
Retire a segunda coluna inteira e troque de posição as duas últimas. Preserve a bandeira abaixo do emblema em todas as colunas.
```

```text
Mostre o escudo oficial da seleção japonesa de futebol e diga de qual fonte veio.
```

Registrar os IDs das conversas e confrontar o veredito de cada condição com o arquivo baixado. As falhas forçadas ficam no replay para que sua cobertura independa de problemas externos durante o E2E.
