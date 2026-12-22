# Idempotência das operações de navegador

Implementação de 28/11/2026, motivada pelo bug `fai_20261128_acu2` e pela sessão
`052d3052-8a9a-4c50-9e4b-0f73e3686d78`. Uma autorização abriu dois jobs no mesmo
turno: o primeiro realizou o efeito; o segundo encontrou o estado pronto, mas
seu juiz reprovou a tentativa e publicou uma mensagem contraditória.

## Identidade e escopo

`core/jobs/operations.py` contém o `OperationManager`. A identidade UUIDv5 é
derivada de usuário, sessão da conversa, mensagem persistida que abriu o turno
e slot do plano inicial. Não depende de `task`, `context`, título, URL, perfil,
`tool_call.id` ou de um `operation_id` fornecido pelo modelo.

O AIService sobrescreve a identidade recebida por metadata depois de salvar a
mensagem. Os metadados internos acompanham a atuação no cliente e sua retomada.
O caminho cognitivo e o SERVER_TOOL recebem a mesma identidade. O disparo direto
de tool pela agenda usa o id do job da agenda, preservando a identidade se esse
disparo for reconstituído.

Por padrão há **um workflow de navegador por turno**, que pode visitar vários
alvos. As etapas do plano inicial recebem slots distintos por código. Handoffs,
troca de trilho, autocorreção e reformulações herdam o slot de origem; pedir um
handoff não permite abrir outra operação. Um novo pedido persistido do usuário
tem outra identidade, mesmo que o texto seja igual. Isso não tenta decidir por
semelhança textual se dois pedidos independentes significam a mesma coisa.

Uma etapa que precise de várias consultas deve reuni-las na tarefa de navegador
ou declará-las como etapas distintas no plano inicial. O modelo não dispõe de
parâmetro de tool para criar slots, limpar a identidade ou forçar nova tentativa.

## Persistência e concorrência

`agent_job.operation_id` é opcional para compatibilidade com jobs antigos e
outros tipos de trabalho. O índice único `ux_agent_job_operation_id` garante
um job por operação. A migração é `op1d2e3m4a5n`.

Os dois navegadores consultam o gerenciador antes de preparar uma nova tarefa.
`create_agent_job` usa `INSERT ... ON CONFLICT DO NOTHING`, depois devolve o
registro vencedor. A leitura prévia melhora a resposta, mas a garantia contra
concorrência está no índice do PostgreSQL, não num lock em memória.

O reuso preserva instruções, resultado, status e `notified_at`. Vale para jobs
rodando e terminais: sucesso, falha, timeout ou cancelamento não geram outra
execução silenciosa. Somente a criação vencedora chama `poke`. A resposta da
tool traz `operation_id`, `job_id`, estado e resultado existentes. O dispatcher
continua entregando o único job normalmente, sem nova notificação pelo reuso.

Falha na consulta ou gravação da operação interrompe o enqueue; não há fallback
que crie outro job quando o banco estiver indisponível. Usuário e sessão são
conferidos ao retornar um registro existente.

O escopo é a criação de jobs `browser` e `browser_local` pelo AIService. Outros
tipos de job continuam com seu comportamento anterior. Construtores internos
sem `operation_turn_id` conservam compatibilidade; um novo chamador de produção
deve fornecer a identidade estável do seu evento. O índice não garante execução
exatamente uma vez de cada efeito externo após falhas de rede ou do site, nem
substitui a verificação de resultado do navegador.

## Validação

`tests/test_browser_operations.py` reproduz duas chamadas reformuladas no loop
cognitivo e verifica um único job, reuso entre executores e após estados
terminais, falha fechada, isolamento de usuário/sessão, troca local/servidor,
slots independentes e herança de identidade nas correções e handoffs.

`python scripts/check_browser_operations.py` testa os métodos reais no
PostgreSQL: 12 criações concorrentes produzem um job; o reuso após sucesso/falha
não altera dados ou entrega; novos turnos/slots criam jobs distintos; jobs sem
operação continuam permitidos. Usa schema descartável com cópia da estrutura,
remove-o em `finally` e não aciona worker, navegador, modelo ou dados do usuário.

Para o próximo teste no chat, usar uma consulta somente leitura e fornecer o id
da sessão para inspeção. Mesmo se o cérebro repetir `browser_task` com prosa
diferente no mesmo workflow, os retornos devem apontar para o mesmo `job_id` e
`operation_id`. Não repetir uma submissão real para validar idempotência.

## Implantação e limites restantes

O schema aditivo foi preparado antes de salvar o modelo novo, pois o core
sincroniza com o VPS e recarrega automaticamente. A migração Alembic registra a
mesma alteração de forma idempotente. Nenhum restart do wrapper é necessário.
Rollback de código pode manter a coluna e o índice; jobs antigos usam NULL.

Esta correção impede o segundo job do caso reproduzido. O diagnóstico do juiz
para um objetivo já satisfeito e a mensagem genérica de falha continuam sendo
problemas separados: não foram substituídos por aceitação cega de relatos nem
por repetição automática de efeitos. A deduplicação textual antiga fica apenas
para chamadores legados sem identidade de turno.
