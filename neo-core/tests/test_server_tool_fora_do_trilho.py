"""SERVER_TOOL com tool que esse trilho não executa volta ao cognitivo.

Falha fai_20261205_ibeh (sessão 690dd6ba, 05/12): depois de um turno de recall,
"não era essa conversa, procura outra" saiu do classificador como
SERVER_TOOL/`conversation_recall`. Essa tool é só do cérebro (CognitiveReadExecutor)
e não está no registry, então o agente do SERVER_TOOL não a recebeu. Ele chamou
`search_pks` duas vezes e respondeu "não tenho acesso à ferramenta
conversation_recall neste turno".

A guarda é a irmã da do CLIENT_TOOL (tool fora do catálogo → DIRECT_RESPONSE): o
nome tem de estar no que o agente do SERVER_TOOL recebe, que é o registry filtrado
por `server_tool_can_run` mais as tools de liberação.
"""

import json

from core.jobs.tools import JOB_TOOLS
from core.router.intent_router import IntentRouter
from core.tools.registry import ToolRegistry
from modules.release.tools import RELEASE_TOOLS
from shared import IntentType
from shared.types import ToolSchema

_EMAIL = ToolSchema(
    name="email_buscar", description="busca na caixa", parameters={},
    module="mailbox", execution="server-side",
)
_DATASET = ToolSchema(
    name="data_list", description="lista um cadastro", parameters={},
    module="datasets", execution="server-side",
)


def _router() -> IntentRouter:
    router = object.__new__(IntentRouter)
    registry = ToolRegistry()
    registry.register_many([_EMAIL, _DATASET, *JOB_TOOLS])
    router.tool_registry = registry
    return router


def _raw(tool_name, tool_arguments=None):
    return json.dumps({
        "speech_act": "imperative",
        "intent": "SERVER_TOOL",
        "confidence": 0.98,
        "tool_name": tool_name,
        "tool_arguments": tool_arguments or {},
        "raw_command": None,
        "explanation": "teste",
        "requires_approval": False,
        "needs_memory": False,
        "knowledge_keywords": [],
        "needs_plan": False,
        "tipo_tarefa": "simples",
        "skill_name": None,
    })


def test_tool_so_do_cerebro_volta_ao_cognitivo():
    decision = _router()._parse_classification(
        _raw("conversation_recall", {"query": "treino"}),
        user_message="não era essa conversa, procura outra",
    )
    assert decision.intent == IntentType.DIRECT_RESPONSE
    assert decision.tool_name is None
    assert not decision.tool_arguments


def test_nome_inventado_volta_ao_cognitivo():
    decision = _router()._parse_classification(_raw("buscar_tudo"), user_message="acha pra mim")
    assert decision.intent == IntentType.DIRECT_RESPONSE


def test_tool_gated_do_registry_volta_ao_cognitivo():
    """`data_list` está no registry, mas o agente do SERVER_TOOL não a recebe."""
    decision = _router()._parse_classification(_raw("data_list"), user_message="lista os itens")
    assert decision.intent == IntentType.DIRECT_RESPONSE


def test_tool_do_registry_que_o_trilho_executa_continua():
    decision = _router()._parse_classification(
        _raw("email_buscar", {"consulta": "boleto"}), user_message="acha o boleto no email",
    )
    assert decision.intent == IntentType.SERVER_TOOL
    assert decision.tool_name == "email_buscar"


def test_job_tool_continua():
    decision = _router()._parse_classification(
        _raw("browser_task", {"task": "abre o site"}), user_message="abre o site e me diz",
    )
    assert decision.intent == IntentType.SERVER_TOOL
    assert decision.tool_name == "browser_task"


def test_tool_de_liberacao_continua():
    """As de liberação não estão no registry: o trilho as acrescenta por fora."""
    nome = RELEASE_TOOLS[0].name
    decision = _router()._parse_classification(_raw(nome), user_message="preciso do dado")
    assert decision.intent == IntentType.SERVER_TOOL
    assert decision.tool_name == nome


def test_agente_sem_tool_escolhida_continua():
    for nome in (None, "agent"):
        decision = _router()._parse_classification(_raw(nome), user_message="resolve isso")
        assert decision.intent == IntentType.SERVER_TOOL


def test_router_sem_registry_nao_muda_nada():
    router = object.__new__(IntentRouter)
    decision = router._parse_classification(_raw("conversation_recall"), user_message="procura")
    assert decision.intent == IntentType.SERVER_TOOL
