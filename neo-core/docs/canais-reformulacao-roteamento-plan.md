# Reformulação do roteamento de blocos dos canais

Objetivo: reduzir correções manuais, preservar a continuidade da conversa e fazer o “Vai para” representar o destino efetivo do envio. Escopo: compositor Tauri, prévia HTTP, roteamento do turno, leitura de evidências no PostgreSQL, juiz e cache. A primeira entrega é um laboratório local.

## F0 — Linha de base reproduzível

A partir de neo-core, rode:

```sh
.venv/bin/python -m pytest -v tests/channels/lab/cenarios.py --tb=short
.venv/bin/python -m pytest -q tests/channels
```

O primeiro comando executa critérios de aceitação da reformulação e retorna erro enquanto houver divergências. O arquivo é opt-in para permitir comparação lado a lado com a suíte vigente. Oito cenas exercitam o roteador de código com relógio fixo e evidência lexical fornecida. Duas exercitam as funções de prévia e de turno do juiz com histórico em memória e modelo programado. Não há acesso a serviço externo.

| Cena sintética | Esperado | Observado na linha de base |
|---|---|---|
| “liga o ar” depois de o Neo perguntar se deve mostrar versões do cartaz | Novo | R2 escolhe Cartaz como resposta |
| “refaz aquela segunda opção usando cores mais claras” | Cartaz, onde o Neo ofereceu duas versões | R6 abre novo |
| “coloca a mala na segunda versão” | Editar Cartaz | R3 escolhe Viagem pela palavra “mala” no corpo antigo |
| Entre a prévia e o envio, Viagem passa a ser o último bloco a oferecer duas opções | Reavaliar a referência | R4 reutiliza Cartaz com cached=true |

Seis controles passaram: afirmativa, elipse curta, retomada explícita de assunto antigo, duas escolhas manuais e reutilização com contexto idêntico. As três primeiras divergências da tabela medem a etapa determinística. O juiz pode corrigir a R6 no envio. A quarta mede o destino decidido após consultar o cache. Este recorte foi escolhido para revelar defeitos e não estima frequência em produção.

Na suíte existente, 158 passaram e um falhou: test_turno_vai_para_o_bloco_que_o_modelo_escolheu recebeu R6 onde esperava R4. A fixture usa 27/11/2026 e o serviço consulta o relógio corrente. Repetir com o relógio do turno fixado na fixture antes de usar o resultado como regressão.

## F1 — Formar o conjunto de avaliação

Usar as correções explícitas do diário como amostras de origem/destino e revisar também uma amostra de mensagens sem movimentação. A estatística de route_stats mede movimentações observadas. Quem desistiu, corrigiu pelo seletor antes do envio ou tolerou um destino ruim pode não aparecer nela. Reconstruir o estado anterior ao envio; quando faltar histórico suficiente, marcar indeterminado. Levar para o repo apenas equivalentes sintéticos. Reservar conversas inteiras para avaliação cega, fora da calibração.

Cada cena deve identificar canal/tipo, tempos, autor e conteúdo dos últimos turnos, seleção explícita, candidatos, evidência retornada pela busca, eventos entre digitação/prévia/envio, destino esperado e motivo. Incluir pares com o mesmo texto em contextos opostos. Expandir para dois interlocutores perguntando em blocos distintos, aviso automático recente, retorno após pausa, canal personalizado, agenda, ponte intencional/acidental, bloco removido/movido, voz e repetição. Registrar casos genuinamente ambíguos com mais de um resultado aceitável.

Saída: relatório por família e regra com numerador/denominador, destino real/esperado e motivo da divergência. Distinguir candidato ausente, candidato presente porém mal posicionado, decisão do juiz e reutilização de decisão antiga.

## F2 — Comparar políticas no laboratório

Hoje router.route retorna a primeira regra aplicável. R2 pode encerrar a busca por uma pergunta recente; R3 pesa coincidências até no corpo antigo; R5 só considera o foco recente do usuário para texto curto. judge.candidates inclui atividade recente, mas o último bloco em que o usuário falou pode ficar fora se o teto já foi preenchido. Comparar três políticas nos mesmos snapshots: atual, preferência simples pelo último bloco e uma política que combina sinais. A segunda serve para medir quanto uma preferência excessiva erra na mudança de assunto.

A proposta para a terceira política:

1. Honrar escolha explícita válida, incluindo bloco novo. Distinguir seleção manual, chip e prévia automática na trilha.
2. Garantir espaço entre candidatos para a última troca do usuário no canal e o bloco da última resposta relevante do Neo. Manter id, idade, autor, trechos recentes e origem automática de avisos. “Último” significa a troca à qual se pode estar respondendo; atividade de fundo deve ser identificável.
3. Comparar continuação, retomada antiga, assunto novo e ponte. Dar peso à pergunta **compatível** com a resposta, a referências como “a segunda versão”, às entidades do pedido e aos turnos recentes. Registrar separadamente ocorrência no título, últimas falas e corpo antigo. Medir diferença entre primeiro e segundo destinos, inclusive a opção novo.
4. Código resolve escolha explícita e casos com evidência suficiente. Nos ambíguos, juiz lê um conjunto limitado de trechos e aponta a evidência; o código valida o destino e aplica o critério de aceitação. Medir fallback com juiz indisponível, orçamento de voz e sem evidência do banco. Preservar as regras de agenda e o contexto de origem de pontes. Calibrar pesos, janelas e margens em neo.toml depois do replay.

Para cada destino, mostrar no relatório quais sinais pesaram a favor e contra e se o último bloco estava entre os candidatos. Rodar a camada SQL com PostgreSQL descartável e histórico semeado para validar IDF, corpo longo e falha de leitura. Repetir separadamente com juiz real para medir variação, latência e custo.

## F3 — Fazer a prévia e o envio compartilharem a mesma decisão válida

Hoje judge._key usa usuário, canal e texto normalizado. O TTL configurado é 120 s. O destino guardado é procurado de novo entre os candidatos; um ID que ainda existe pode ter perdido o sentido depois de uma resposta. No Tauri, o efeito da prévia depende de texto, canal e escolha; o componente conserva a prévia anterior durante o debounce. No envio, o destino da prévia serve de rótulo e o turno recalcula pelo core. A divergência visual é uma hipótese para teste de interface.

Prototipar recibo de prévia emitido pelo core e associado ao rascunho. Vincular a usuário, canal, texto normalizado, escolha, revisão dos blocos relevantes e versão da política. Validar também a próxima expiração temporal das evidências. Com tudo válido, o envio usa a decisão mostrada. Com alteração, o core recalcula, devolve a causa e o desktop atualiza o destino efetivo. Escolha manual tem precedência. Limitar tamanho e duração do cache. Um processo reiniciado deve poder recalcular com segurança.

No compositor, associar a resposta à versão do rascunho e do contexto, mostrar estado pendente ao mudar e descartar respostas atrasadas. Exercitar digitação rápida, envio durante debounce, duas janelas, troca de canal, edição só de pontuação, expiração, exclusão de destino e correção manual. Comparar cache ligado/desligado no mesmo replay. Critério: zero reaproveitamentos obsoletos e paridade entre prévia válida e envio.

## F4 — Medir no fluxo completo e liberar gradualmente

Fazer E2E local de compositor → HTTP → turno → bloco persistido. Conferir a trilha no diário e o bloco visível depois de mover, repetir e reabrir. Rodar a política candidata em sombra na mesma entrada da vigente, sem gravar mensagens adicionais. Comparar acerto rotulado, taxa de correções por 100 envios automáticos, anexações indevidas, novos blocos indevidos, pontes indevidas, continuidade perdida, chamadas ao juiz e latência p50/p95. Separar texto/voz e regras determinísticas/juiz.

Portões propostos: passar todos os casos críticos do laboratório e a suíte vigente com relógio controlado; preservar escolhas manuais e isolamento de canais em 100% dos testes; reduzir anexações erradas no conjunto cego sem aumentar quebras de continuidade. Fixar orçamento de latência e alvo de correções após medir a linha de base. Só então habilitar por canal sob flag, comparar com a janela anterior e reverter pela flag se qualquer invariante falhar. Versionar o cache pela política para que o rollback também descarte recibos incompatíveis.
