"""Quem fecha um pedido que foi ao Mac pela rota do classificador é o cérebro (fai_20261208_ajh4).

Em 08/12, o mesmo pedido ("lista/dá uma olhada nos .txt da pasta X e me diz se as
ideias fazem sentido") caiu em caminhos que paravam antes de responder:

* b59977de — plano: o passo "ler o conteúdo" saiu sem comando, e o fim do plano é um
  molde que lista os passos (`build_final_response`), sem responder a pergunta;
* 894e7b85 — cascata: o `ls` estacionou no cliente e as ordens seguintes foram
  descartadas; a resposta disse que a listagem não mostra o conteúdo.

E a falha de um comando ia ao cérebro sem o metadado do turno, ou seja, sem as tools
que o desktop anunciou.
"""

from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

import pytest

from core.pipeline.orchestrator import PipelineOrchestrator
from core.pipeline.types import PipelineStep, StepOutcome
from core.planning.plan_manager import ExecutionPlan, PlanManager, PlanStep
from modules.desktop.ai_service import AIService, AIServiceResponse
from shared.types import IntentType

PEDIDO = "Lista os arquivos .txt da pasta ~/teste e me diz se as ideias deles fazem sentido"
LS = "ls -1 /Users/x/teste/*.txt"
SAIDA_LS = "/Users/x/teste/ideias.txt\n/Users/x/teste/numeros.txt"
CAT = "cat /Users/x/teste/ideias.txt /Users/x/teste/numeros.txt"
SAIDA_CAT = "1. Cartão fidelidade\n" + "linha de texto do arquivo\n" * 60 + "06h30-08h: 40 pessoas"
METADATA = {"client_tools": ["run_command", "request_user_file", "buscar_arquivos"], "home_dir": "/Users/x"}


class _Registro:
    def get_all(self):
        return [SimpleNamespace(name="run_command", execution="client-side")]


class _Planejador:
    def __init__(self, plano):
        self.plano = plano
        self.limpos = []

    def get_active_plan(self, session_id):
        return self.plano

    def clear_plans(self, session_id):
        self.limpos.append(session_id)

    def should_skip_llm(self, **kw):
        return {"decision": "continue"}

    async def build_final_response(self, plan, user_message):
        return "molde do planejador"

    build_plan_update = PlanManager.build_plan_update


class _Sessoes:
    async def add_message(self, **kw):
        return None

    async def get_or_create_session(self, **kw):
        return SimpleNamespace(id=kw.get("session_id"), user_id=None)

    async def get_history(self, *a, **kw):
        return []


def _svc(*, plano=None, shell_do_cerebro=True):
    svc = object.__new__(AIService)
    svc.settings = SimpleNamespace(neo_brain_shell_enabled=shell_do_cerebro, neo_file_actuation_enabled=False)
    svc.tools = _Registro()
    svc.planner = _Planejador(plano)
    svc.sessions = _Sessoes()
    svc._pending_actuations = {}
    svc._pending_traces = {}
    svc._live_sessions = set()
    svc._image_capable_sessions = set()
    svc._session_registers = {}
    svc._session_disk_evidence = {}
    chamadas: dict[str, list] = {"cerebro": [], "falha": []}

    async def _cerebro(session_id, **kw):
        chamadas["cerebro"].append(kw)
        yield AIServiceResponse(
            intent=IntentType.DIRECT_RESPONSE, session_id=session_id, message="resposta do cérebro", is_final=True,
        )

    async def _falha(session_id, **kw):
        chamadas["falha"].append(kw)
        yield AIServiceResponse(
            intent=IntentType.DIRECT_RESPONSE, session_id=session_id, message="cérebro", is_final=True,
        )

    async def _nao_chama(*a, **kw):
        raise AssertionError("o pedido continua no cérebro, não no seguimento nem no formatador")

    svc._reenter_cognitive = _cerebro
    svc._resume_after_command = _falha
    svc._check_followup_needed = _nao_chama
    svc._format_tool_result = _nao_chama
    return svc, chamadas


async def _resultado(svc, sid, *, comando, saida=None, erro=None, plano=False):
    return [
        r async for r in svc.process_tool_result(
            session_id=sid, tool_name="run_command", tool_call_id="t1",
            success=erro is None, result=saida, error=erro, user_message=PEDIDO,
            command=comando, tool_arguments={"command": comando}, _has_plan=plano,
            user_id=uuid4(),
        )
    ]


def _plano(*passos: PlanStep) -> ExecutionPlan:
    return ExecutionPlan(goal="Listar e analisar os .txt", pedido=PEDIDO, steps=list(passos))


def _ls_que_rodou() -> PlanStep:
    return PlanStep(
        index=0, description="Listar os .txt", tool_arguments={"command": LS}, raw_command=LS,
        status="completed", result=SAIDA_LS, rodou=True,
    )


@pytest.mark.asyncio
async def test_plano_que_terminou_fecha_no_cerebro_com_as_saidas_inteiras():
    cat = PlanStep(index=1, description="Ler os .txt", tool_arguments={"command": CAT}, raw_command=CAT, status="running")
    plano = _plano(_ls_que_rodou(), cat)
    svc, chamadas = _svc(plano=plano)
    sid = uuid4()
    svc._metadata_do_turno = {str(sid): METADATA}

    respostas = await _resultado(svc, sid, comando=CAT, saida=SAIDA_CAT, plano=True)

    assert [r.message for r in respostas if r.is_final] == ["resposta do cérebro"]
    assert any((r.metadata or {}).get("plan_update") for r in respostas), "a timeline do plano fecha"
    assert svc.planner.limpos
    chamada = chamadas["cerebro"][0]
    assert [(p["command"], p["output"]) for p in chamada["steps"]] == [(LS, SAIDA_LS), (CAT, SAIDA_CAT)]
    assert len(SAIDA_CAT) > 500, "a saída vai inteira, não o resumo de 500 caracteres do plano"
    assert chamada["extra_note"].startswith("## O PLANO DE PASSOS TERMINOU")
    assert chamada["pend"]["metadata"] == METADATA
    assert chamada["user_message"] == PEDIDO


@pytest.mark.asyncio
async def test_plano_com_passo_sem_comando_fecha_no_cerebro_com_o_que_falta():
    """O caso da b59977de: o passo 2 saiu sem comando e o 3 nunca rodou."""
    ls = PlanStep(index=0, description="Listar os .txt", tool_arguments={"command": LS}, raw_command=LS, status="running")
    ler = PlanStep(index=1, description="Ler o conteúdo de cada arquivo", tool_arguments={"command": ""})
    analisar = PlanStep(index=2, description="Analisar se as ideias fazem sentido", tool_arguments={"command": ""})
    svc, chamadas = _svc(plano=_plano(ls, ler, analisar))

    respostas = await _resultado(svc, uuid4(), comando=LS, saida=SAIDA_LS, plano=True)

    assert [r.message for r in respostas if r.is_final] == ["resposta do cérebro"]
    chamada = chamadas["cerebro"][0]
    assert [p["command"] for p in chamada["steps"]] == [LS]
    nota = chamada["extra_note"]
    assert nota.startswith("## O PLANO DE PASSOS PAROU")
    assert "- Ler o conteúdo de cada arquivo (não rodou: passo indespachável" in nota
    assert "- Analisar se as ideias fazem sentido" in nota


@pytest.mark.asyncio
async def test_plano_que_falhou_fecha_no_cerebro_com_o_erro():
    cat = PlanStep(index=1, description="Ler os .txt", tool_arguments={"command": CAT}, raw_command=CAT, status="running")
    svc, chamadas = _svc(plano=_plano(_ls_que_rodou(), cat))

    respostas = await _resultado(svc, uuid4(), comando=CAT, erro="cat: x: Permission denied\n[exit 1]", plano=True)

    assert [r.message for r in respostas if r.is_final] == ["resposta do cérebro"]
    passos = chamadas["cerebro"][0]["steps"]
    assert passos[0]["ok"] and not passos[1]["ok"]
    assert "Permission denied" in passos[1]["error"]


@pytest.mark.asyncio
async def test_sem_shell_do_cerebro_o_plano_fecha_no_molde():
    cat = PlanStep(index=1, description="Ler os .txt", tool_arguments={"command": CAT}, raw_command=CAT, status="running")
    svc, chamadas = _svc(plano=_plano(_ls_que_rodou(), cat), shell_do_cerebro=False)

    respostas = await _resultado(svc, uuid4(), comando=CAT, saida=SAIDA_CAT, plano=True)

    assert not chamadas["cerebro"]
    assert [r.message for r in respostas if r.is_final] == ["molde do planejador"]


@pytest.mark.asyncio
async def test_resto_da_cascata_vai_ao_cerebro_com_a_saida_do_comando():
    """O caso da 894e7b85: o `ls` era o 1º passo; a avaliação ficou na fila descartada."""
    svc, chamadas = _svc()
    sid = uuid4()
    svc._metadata_do_turno = {str(sid): METADATA}
    svc._restante_da_cascata = {str(sid): ["avaliar se as ideias dos arquivos fazem sentido"]}

    respostas = await _resultado(svc, sid, comando=LS, saida=SAIDA_LS)

    assert [r.message for r in respostas if r.is_final] == ["resposta do cérebro"]
    chamada = chamadas["cerebro"][0]
    assert [(p["command"], p["output"]) for p in chamada["steps"]] == [(LS, SAIDA_LS)]
    assert "- avaliar se as ideias dos arquivos fazem sentido" in chamada["extra_note"]
    assert chamada["pend"]["metadata"] == METADATA
    assert not svc._restante_da_cascata, "o resto vale uma vez"


@pytest.mark.asyncio
async def test_falha_fora_de_plano_vai_ao_cerebro_com_o_metadado_e_o_dono_do_turno():
    svc, chamadas = _svc()
    sid = uuid4()
    svc._metadata_do_turno = {str(sid): METADATA}

    await _resultado(svc, sid, comando=CAT, erro="cat: x: No such file or directory\n[exit 1]")

    pend = chamadas["falha"][0]["pend"]
    assert pend["metadata"] == METADATA
    assert pend["user_id"]


@pytest.mark.asyncio
async def test_orquestrador_guarda_as_ordens_descartadas_ao_estacionar():
    def passo(texto, intent=IntentType.CLIENT_TOOL):
        return PipelineStep(intent=intent, input_text=texto, origin="classifier", depth=0)

    async def runner(step):
        yield "pedido ao desktop", None
        yield None, StepOutcome(ok=True, parked=True)

    orq = PipelineOrchestrator(runner)
    [r async for r in orq.run([passo("listar os .txt"), passo("avaliar as ideias", IntentType.COGNITIVE)])]

    assert [p.input_text for p in orq.descartados] == ["avaliar as ideias"]


# ── Fila do lote: a rodada pediu duas ações na máquina ───────────────────────
#
# 6f2b48d6 (08/12): o cérebro listou os dois .txt e só um subiu; a resposta ignorou o
# segundo. Quando a rodada traz duas ações no Mac, só a primeira ia; a outra sumia
# sem aviso, e o cérebro respondia com o que tinha.

LER_A = {"command": "cat /Users/x/teste/ideias.txt"}
LER_B = {"command": "cat /Users/x/teste/numeros.txt"}


@pytest.mark.asyncio
async def test_rodada_com_duas_acoes_leva_a_segunda_na_fila():
    from core.cognitive import cognitive_tools_for
    from modules.desktop.ai_service import ClientActuationRequested
    from modules.desktop.tools import DESKTOP_TOOLS
    from shared import ToolCall
    from shared.types import Message, MessageRole
    from tests.test_cognitive_url_de_memoria_e_imagem import _Provider, _Resp
    from tests.test_cognitive_url_de_memoria_e_imagem import _svc as _svc_laco

    provider = _Provider([_Resp(tool_calls=[
        ToolCall(id="1", name="run_command", arguments=LER_A),
        ToolCall(id="2", name="run_command", arguments=LER_B),
    ])])
    with pytest.raises(ClientActuationRequested) as pausa:
        await _svc_laco()._run_cognitive_tool_loop(
            provider=provider,
            messages=[Message(role=MessageRole.USER, content=PEDIDO)],
            req_model=None, model_name="m", provider_name="p",
            tools=[*cognitive_tools_for(uuid4()), *DESKTOP_TOOLS],
            tool_executor=None, slog=None, trace=None, server_steps=[],
        )
    assert pausa.value.arguments == LER_A
    assert pausa.value.resto == [{"name": "run_command", "arguments": LER_B, "id": "2"}]


@pytest.mark.asyncio
async def test_retomada_despacha_a_acao_seguinte_do_lote_sem_nova_rodada():
    from modules.desktop.ai_service import ClientActuationRequested
    from tests.test_actuation_transcript import _collect
    from tests.test_actuation_transcript import _svc as _svc_retomada

    svc = _svc_retomada()
    svc.settings = SimpleNamespace(neo_brain_shell_enabled=True)
    sid = uuid4()

    async def _sem_cerebro(*a, **kw):
        raise AssertionError("a segunda ação já estava decidida: não chama o modelo de novo")
        yield  # pragma: no cover

    svc._handle_direct_response = _sem_cerebro
    car = ClientActuationRequested(
        "run_command", LER_A, "1", resto=[{"name": "run_command", "arguments": LER_B, "id": "2"}],
    )
    await _collect(svc._emit_client_actuation(
        car, session_id=sid, user_message=PEDIDO, user_id=None, metadata=METADATA,
        trace=None, slog=None, depth=0, steps=[],
    ))
    pend = svc._pending_actuations.pop(str(sid))
    assert pend["command"] == LER_A["command"]

    respostas = await _collect(svc._resume_after_command(
        sid, success=True, result="1. Cartão fidelidade", error=None,
        user_message=PEDIDO, pend=pend, slog=None, trace=None,
    ))

    segunda = svc._pending_actuations[str(sid)]
    assert segunda["command"] == LER_B["command"]
    assert [p["command"] for p in segunda["steps"]] == [LER_A["command"]]
    assert any(r.command_request for r in respostas), "a segunda leitura foi pedida ao desktop"
    assert not svc._fila_do_lote.get(str(sid))


@pytest.mark.asyncio
async def test_chamada_do_lote_que_nao_vai_a_maquina_volta_como_aviso():
    from tests.test_actuation_transcript import _collect
    from tests.test_actuation_transcript import _svc as _svc_retomada

    svc = _svc_retomada()
    sid = uuid4()
    svc._fila_do_lote = {str(sid): [{"name": "file_read", "arguments": {"file_id": "abc"}, "id": "2"}]}
    notas = []

    async def _contexto(*a, **kw):
        return ""

    async def _cerebro(*a, _resume_note=None, **kw):
        notas.append(_resume_note)
        yield AIServiceResponse(intent=IntentType.DIRECT_RESPONSE, session_id=sid, message="ok", is_final=True)

    svc._contexto_da_rodada = _contexto
    svc._handle_direct_response = _cerebro
    await _collect(svc._reenter_cognitive(
        sid, user_message=PEDIDO, pend={"metadata": {}, "depth": 0}, extra_note="o arquivo chegou",
        slog=None, trace=None, steps=[],
    ))

    assert notas[0].startswith("o arquivo chegou")
    assert "NÃO rodaram" in notas[0] and '`file_read` {"file_id": "abc"}' in notas[0]


@pytest.mark.asyncio
async def test_passo_que_rodou_numa_pasta_chega_ao_cerebro_com_a_pasta():
    """session-66c3cfee: `find .` na pasta do pedido devolveu `./a.txt`, e o cérebro não
    tinha o caminho; pediu o arquivo pelo seletor."""
    find = PlanStep(
        index=0, description="Listar os .txt",
        tool_arguments={"command": "find . -maxdepth 1 -iname '*.txt'", "working_dir": "/Users/x/teste"},
        raw_command="find . -maxdepth 1 -iname '*.txt'", status="running",
    )
    svc, chamadas = _svc(plano=_plano(find))

    await _resultado(svc, uuid4(), comando="find . -maxdepth 1 -iname '*.txt'", saida="./ideias.txt", plano=True)

    assert chamadas["cerebro"][0]["steps"][0]["command"] == "cd /Users/x/teste && find . -maxdepth 1 -iname '*.txt'"


# ── Caminho não visto: o cérebro confere antes; o seletor só se ele insistir ──

@pytest.mark.asyncio
async def test_caminho_nao_visto_volta_ao_cerebro_para_conferir_antes_do_seletor():
    """session-8593b6c2: o nome veio de um upload antigo e o seletor abriu na tela."""
    from modules.desktop.ai_service import ClientActuationRequested
    from tests.test_actuation_transcript import _collect, _spy_reenter
    from tests.test_actuation_transcript import _svc as _svc_retomada

    svc = _svc_retomada()
    svc.settings = SimpleNamespace(neo_brain_shell_enabled=True)
    vistos: list[dict] = []
    _spy_reenter(svc, vistos)

    async def _nao_visto(*a, **kw):
        return False

    svc._file_path_is_grounded = _nao_visto
    sid = uuid4()
    caminho = "/Users/x/teste/ideias.txt"
    car = ClientActuationRequested("request_user_file", {"mode": "path", "path": caminho}, "1")

    respostas = await _collect(svc._emit_client_actuation(
        car, session_id=sid, user_message=PEDIDO, user_id=None, metadata=METADATA,
        trace=None, slog=None, depth=0, steps=[],
    ))

    assert not any(r.tool_request for r in respostas), "nenhum seletor abriu"
    assert "## ESSE ARQUIVO NÃO SUBIU" in vistos[0]["extra_note"]
    aviso = vistos[0]["steps"][-1]
    assert aviso["kind"] == "nudge" and aviso["command"] == f"request_user_file {caminho}"

    # Ele insiste no mesmo caminho: agora o usuário escolhe.
    de_novo = ClientActuationRequested("request_user_file", {"mode": "path", "path": caminho}, "2")
    respostas = await _collect(svc._emit_client_actuation(
        de_novo, session_id=sid, user_message=PEDIDO, user_id=None, metadata=METADATA,
        trace=None, slog=None, depth=1, steps=vistos[0]["steps"],
    ))
    pedido = next(r for r in respostas if r.tool_request)
    assert '"mode": "pick"' in pedido.tool_request["arguments"]
    assert svc._pending_actuations[str(sid)]["downgraded_path"] == caminho
