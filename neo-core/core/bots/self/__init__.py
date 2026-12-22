"""O Neo delega para si mesmo: a sessão filha (docs/bots-sessao-filha-plan.md).

O bloco do canal (o pai) recebe o pedido, a porta em código decide delegar, a
filha (uma sessão ``neo-bot-step``) faz o trabalho com kit fechado de tools e
prompt de trabalho, e o pai só repassa a entrega em camadas. É o primeiro bot do
repasse entre bots, com o próprio Neo no papel do bot: as tabelas ``bot_run`` e
``bot_step`` já têm os nomes da O2 de ``bots-repasse-plan.md``.
"""

#: `conversation_session.service` da sessão filha: fora da lista Conversas (o filtro é por service).
SERVICE = "neo-bot-step"
#: `agent_job.kind` da etapa.
JOB_KIND = "bot_step"
#: `metadata.source` do turno da filha (o modo de turno, §4.3).
SOURCE = "bot_step"
#: Handle do bot. Na B0 dos bots vira `bots/neo/BOT.md`.
BOT = "neo"
#: Nome da tool que fecha a etapa.
DELIVER_TOOL = "step_deliver"
#: Nome com que a resposta "Continuo à parte" registra o job no `tool_trace`
#: (o `papel_da_mensagem` a lê como andamento, e o desktop a recolhe no ⓘ).
TRACE_TOOL = "delegate"
