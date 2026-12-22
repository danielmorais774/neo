---
name: zion
description: Consulte decisões, planos, falhas e entregas no Zion da sala da Oficina. Use para verificar o que foi decidido ou entregue num projeto e para obter referências em modo de leitura.
---

# Zion da sala

O domínio vem da sala da Oficina. Use somente o Zion que ela disponibiliza.

1. Use `memory_search` no domínio da sala. Para perguntas sobre a implementação ou entrega mais recente do projeto inteiro, comece com `sort: recent` e `kinds: ["session", "plan", "failure", "memory"]`, sem `query`. Use termos para aprofundar uma área ou um candidato. A data de atualização do registro ordena a busca, não comprova a data da mudança.
2. Para responder sobre implementação, verificação, publicação ou recência, abra os registros que sustentam a resposta com `record_get` antes de concluir. Compare os candidatos recentes pelos checkpoints das sessões, estados e evidências das fases dos planos e resolução ou verificação das falhas. Se a introdução do plano divergir de uma fase com evidência mais recente, siga o estado registrado da fase.
3. Se a pergunta disser só “implementação mais recente”, inclua mudanças já implementadas localmente. Compare a data da implementação comprovada por commit, evidência ou checkpoint. Se a implementação local mais recente e a última entrega confirmada em uso forem diferentes, apresente as duas com seus respectivos estados. Uma data de verificação, publicação ou edição de registro vale para esse evento, não para datar a implementação.
4. Diga o que mudou, o que segue pendente e cite os IDs, commits ou datas disponíveis. Limite a conclusão ao alcance das fontes consultadas. Se houver uma cópia Git, identifique o commit antes de atribuir a ela o estado atual do projeto. Se uma consulta falhar ou a fonte estiver indisponível, informe o motivo observado e o que foi possível confirmar.

O host registra a sessão do turno. Use as ferramentas de leitura disponíveis no chat.
