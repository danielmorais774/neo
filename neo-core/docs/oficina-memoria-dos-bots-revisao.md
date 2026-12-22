# Oficina — revisão do teste de mesa e proposta de correção

15/12/2026 · Proposta para o [plano de memória](oficina-memoria-dos-bots-plan.md) e a [orquestração](oficina-orquestracao-plan.md). A numeração E1–E19 vem do [teste de mesa](oficina-memoria-dos-bots-teste-de-mesa.md). As decisões D1–D8 continuam vigentes.

**Recomendação.** Primeiro, provar que a equipe consegue fechar uma etapa com o aprendizado automático desligado. Depois, ligar a memória e medir se melhora a próxima etapa sem alterar as decisões da anterior. Se a equipe perde uma objeção quando a memória expira, falta estado no fluxo de planejamento.

## O que muda na leitura do Opus

- **Dois pareceres ainda não fazem um debate.** Em [panel.py](../core/crew/panel.py#L333), os leitores recebem o histórico anterior. Com alvos explícitos, selecionar só A e B desliga a síntese. É preciso incluir o Relator Neo para obtê-la. O Neo sozinho pode responder. Na síntese coletiva, o pedido é montado com histórico vazio e instruções da sala, e os pareceres chegam à parte ([montagem](../core/crew/panel.py#L324), [resposta](../core/crew/panel.py#L758)). Uma objeção antiga pode sumir mesmo com espaço sobrando.
- **Oito é a configuração atual** de tarefas filhas, não um limite de tamanho da equipe. A [API](../api/routes/crew.py#L595) restringe a seleção a um Neo. O [host](../../neo-desktop-tauri/src-tauri/crates/crew-host/src/panel.rs#L361) pede 1.500 caracteres, retém até 4.000 e só faz checkpoint se houver conexão Zion. O [histórico](../core/crew/panel.py#L65) recorta cada texto em 1.200. Não há uma perda fixa de 20%.
- **Existe risco de promoção falsa, sem garantia de promoção em uma rodada.** O §2.5 prevê feedback automático do Neo. Sete leitores externos não geram sete sucessos. O §2.1.1 ainda exige um mínimo e mistura sessões com agentes, enquanto o §9 configura sessões. O defeito é permitir que ausência de falha conte como prova sem aplicação demonstrada.
- **Uma revisão pode ensinar depois.** O §4.3 já admite correções e preferências. Falta ligar o achado do auditor ao resultado da implementação. O checkpoint genérico do painel sozinho não prova nada. Um teste de regressão vinculado pode ensinar sem exigir um clique em cada achado.

### Medição local do corte

Executei [chat_prompt](../core/crew/panel.py#L105) e [append_context](../core/crew/bot_access.py#L364) sem modelo. Seis turnos, pedido anterior de 200 caracteres, cada parecer e síntese com 1.200 caracteres ASCII, 12 notas de 500 caracteres, sem outras fontes. Todos os seis turnos couberam.

| Pareceres por turno | Pedido atual | Bytes antes das notas | Notas mantidas |
|---|---|---:|---:|
| 7 | Revisar | 63.561 | 12/12 |
| 8 | Revisar | 71.265 | 12/12 |
| 8 | 5.000 caracteres ASCII | 76.258 | 6/12 |

O histórico antigo sai primeiro se o pedido base exceder 80.000 bytes. Depois, a montagem das fontes remove itens em ordem inversa, começando pelo Zion quando presente, depois fontes e por último memórias. A síntese adiciona os pareceres [depois dessa montagem](../core/crew/panel.py#L512). Medir também o tamanho final por provedor. O ensaio mede corte, sem estimar latência ou frequência em produção.

## Como a etapa passaria pela sala

Caso `fai_20261211_tucp`. O [Core](../core/jobs/executor.py#L3432) marca o job cancelado e tenta interromper a tarefa local. O registro da falha relata atividade remota posterior. A regra simulada “entregue é o item com recibo” falha num teste simples. [record_delivery_item](../core/entrega/server.py#L101) produz [recibo](../core/entrega/adapter.py#L230) também para recusa e avanço parcial.

**Regra proposta para validação do responsável pelo produto.** Contar uma única vez cada item completo, aceito e persistido antes do cancelamento na autoridade que ordena as duas operações. Preservar observações parciais para auditoria. Separar o bloqueio de novas entregas da confirmação de parada remota. Se o objetivo exigir parada imediata, explicitar o prazo e o comportamento quando o serviço estiver inacessível.

| Etapa | Ação e saída esperada |
|---|---|
| 0. Guardião | Registra objetivo, conceitos, exclusões, critérios numerados e versão da etapa. Abre a dúvida sobre recibo parcial. A aprovação da regra cabe ao responsável. |
| 1. A e B independentes | A propõe cancelar por comando remoto com confirmação. B propõe verificar o estado periodicamente. Ambos declaram janela de corrida, custo, modo de falha e reversão. |
| 2. Réplica cruzada | A mostra que B pode aceitar um item entre consultas. B mostra que A perde o comando numa queda de rede. Cada um recebe a proposta integral identificada do outro e registra o que mudou. |
| 3. Auditores em paralelo | Idempotência reproduz reenvio e dois itens válidos no mesmo job. Concorrência força as duas ordens de gravação e cancelamento. Desempenho mede p95 até parada e consultas por segundo sob carga. Testes reproduz recibo parcial. Operação simula reinício e perda de confirmação. |
| 4. Relator e Guardião | O Relator propõe bloquear a gravação tardia na autoridade comum, enviar cancelamento e reconciliar pendências. O Guardião confronta cada critério com a revisão final. O sistema impede aprovação se faltar parecer obrigatório, houver bloqueio aberto ou a revisão tiver mudado. |
| 5. Aprovação e execução | O responsável aprova a versão e o conjunto explícito de decisões. Uma receita autorizada grava o plano. A implementação posterior anexa testes, versão e resultado a cada achado. |

**Resultado deste ensaio: etapa bloqueada.** Nenhuma das propostas isoladas garante a regra. Uma chave por tarefa pode servir para cancelar, mas eliminaria o segundo item válido se reutilizada para entregas. Usar uma identidade estável por item dentro do job e distinguir tentativas de execução para rejeitar um worker antigo. Definir onde a aceitação durável e o cancelamento são serializados. Um teste que consulta o estado e grava depois, sem proteção entre as operações, deve falhar. Polling de 2 s continua hipótese até medir carga e prazo de parada. Hoje as rodadas são manuais. O fluxo automático acima é proposto.

## Correções por responsabilidade

### Orquestração — E3, E4 e E16

Manter por sala, plano e etapa uma revisão com critérios, propostas, réplicas, achados, autor, evidência, gravidade, resolução e responsáveis. A carta é a visão dos critérios dessa revisão. A memória pode fixar sua referência. O Guardião aponta desvios e o código verifica os bloqueios estruturais. Se o resumo omitir um bloqueio, ele continua aberto. Se faltar espaço para o material obrigatório, dividir a revisão ou interromper com motivo.

O Markdown aprovado é a referência da entrega. Aprovar pelo hash da revisão, mostrando o que mudou. Reabrir os critérios afetados se a proposta mudar. Evitar publicar automaticamente cada decisão de novo como memória `owner`. O escopo Z4 descrito no plano não inclui `plan_save`. Manter a escrita na receita autorizada e registrar o vínculo com o plano.

### Memória — E1, E2, E5, E6, E14 e E17

- A conversa define o escopo. Uma menção pública seleciona quem responde. Extrair uma vez por mensagem de origem e separar trechos por finalidade. Na R3, “fica B” atualiza a proposta, “2 s está ok” registra uma avaliação local e “entregue” propõe mudar o critério. Nenhum trecho cria automaticamente uma preferência privada. Compartilhar fora da origem exige ação explícita e nova verificação de acesso e sensibilidade.
- Separar exposição, aplicação e resultado. Leitura, concordância e ausência de erro são neutras. Exigir evidência ligada à versão da lição, operação, alvo, ação aplicada e resultado esperado. Uma operação bem-sucedida no mesmo recurso pode não ter usado a lição. Falha sem relação demonstrada tampouco invalida a lição.
- Um achado confirmado por teste que falha antes e passa depois pode gerar uma candidata privada para o autor, com vínculo à correção. Só promover conforme §2.3 e Z2, usando evidências independentes posteriores. Contar uma prova por execução independente, sem multiplicar por bot, sessão derivada ou reenvio. Sem evidência observável, manter neutro. Distinguir falso positivo, risco aceito, duplicata e fora do escopo. Duas recusas não ensinam o auditor a omitir um risco.

### Persistência e acesso — E7 a E13, E15 e E18

- Chave estável por operação lógica, preservada entre tentativas, com escopo, origem e versão. Mesma chave com outro conteúdo gera conflito. Gravar evento e saída pendente na mesma transação. Se a resposta do Zion se perder, reconciliar pela chave no servidor. Nunca arquivar uma memória coletiva preexistente só porque uma contribuição privada foi retirada.
- Conferir versão, exclusão e duplicata na mesma transação da escrita. Compartilhar apenas referências e versões comuns à rodada. Revalidar autorização por bot antes do envio, inclusive na retomada. Se uma fonte obrigatória for revogada, suspender e recompor a rodada. Evitar copiar conteúdo apagável para `approval`.
- Preservar D4. Acesso extra a domínios amplia a exposição também pela síntese. Avaliar E18 separadamente se aparecer um caso indispensável. Git rastreado não comprova autoria ou confiança. Preservar a procedência de material importado. Manter a rastreabilidade por parecer e excluir checkpoints vazios da aprendizagem, sem fundir sessões por dia.

## Primeira entrega verificável — E19

Executar pela API da Oficina com os mesmos casos, primeiro sem aprendizado e depois com ele. Registrar no diário a revisão, pareceres ausentes, bytes omitidos por camada, tempo por rodada, operações repetidas e provas aceitas. Comparar custo e p95 com o painel atual sob a mesma carga.

1. Colocar uma objeção após o caractere 1.200, avançar sete turnos e reiniciar. A aprovação continua bloqueada até resolução explícita. Uma aprovação atrasada da versão anterior falha.
2. Reenviar a R3, interromper após a escrita remota e retomar. Uma decisão por trecho aplicável, nenhuma cópia privada indevida e nenhuma prova duplicada.
3. Expor a mesma memória a sete leitores e um relator. Esperar zero sucessos. Executar uma ação alheia no mesmo alvo e continuar em zero. Repetir um teste vinculado com a mesma identidade e contar no máximo uma prova.
4. Revogar uma fonte entre fila e envio e esquecer uma nota durante a extração. Nenhum envio posterior do conteúdo, nenhuma ressurreição, nenhuma exclusão da contribuição de outro autor.
5. Forçar as duas ordens de cancelamento e entrega, recibo parcial, duplicata, segundo item legítimo e retorno de worker antigo. Verificar o livro persistido e a parada remota separadamente.

Esses cinco casos são critérios propostos. Apenas o ensaio de montagem de prompt foi executado nesta revisão.
