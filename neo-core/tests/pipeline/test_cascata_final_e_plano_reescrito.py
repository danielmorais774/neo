"""Cascata declarada: o passo que ainda tem sucessor não fecha o stream, e o plano
não sobrevive à guarda que devolveu o turno ao cérebro (fai_20261206_erjf).

Sessão cf8eec41 (06/12): "pega o anexo do email mais recente ... e salva em <pasta>".
O classificador declarou ``email_inbox → email_anexo → save_generated_file``
(SERVER_TOOL, SERVER_TOOL, CLIENT_TOOL). O router devolveu o turno ao cognitivo
("SERVER_TOOL(email_inbox) para assunto da skill 'financas'"), mas o plano ficou na
decisão: o passo 1 rodou como SERVER_TOOL, o agente do servidor respondeu que não
conseguia gravar, e a resposta saiu com ``is_final``. O desktop deu ``break`` no
primeiro final; o passo 2 abriu e o servidor viu "ExecuteTask cancelled by client".
Duas causas: o plano sobreviveu à reescrita da intenção, e a cascata não adiava o
final dos passos que ainda tinham sucessor.
"""

import pytest

from core.pipeline.orchestrator import PipelineOrchestrator
from core.pipeline.policy import adiar_final
from core.pipeline.types import PipelineStep, StepOutcome
from shared.types import IntentType, PipelineStepSpec, RoutingDecision


class _Resp:
    def __init__(self, message, is_final=True, metadata=None):
        self.message = message
        self.is_final = is_final
        self.metadata = metadata or {}


def _step(text, intent=IntentType.SERVER_TOOL):
    return PipelineStep(intent=intent, input_text=text, origin="classifier", depth=0)


async def _roda(passos, runner=None):
    async def padrao(step):
        yield _Resp(f"fala: {step.input_text}"), None
        yield None, StepOutcome(ok=True, final_text=step.input_text)

    orch = PipelineOrchestrator(runner or padrao)
    return [r async for r in orch.run(list(passos))]


# ── final adiado ────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_so_o_ultimo_passo_da_cascata_fecha_o_stream():
    out = await _roda([_step("a"), _step("b"), _step("c", IntentType.CLIENT_TOOL)])
    assert [r.is_final for r in out] == [False, False, True]
    # Os adiados são fala real: viram bolha própria no desktop.
    assert out[0].metadata["persist_reply"] is True and out[1].metadata["persist_reply"] is True
    assert "persist_reply" not in out[2].metadata


@pytest.mark.asyncio
async def test_turno_de_um_passo_continua_final():
    out = await _roda([_step("a")])
    assert [r.is_final for r in out] == [True]
    assert "persist_reply" not in out[0].metadata


@pytest.mark.asyncio
async def test_passo_que_estaciona_no_cliente_para_a_fila_sem_virar_final():
    async def runner(step):
        yield _Resp(f"fala: {step.input_text}", is_final=False), None
        yield None, StepOutcome(ok=True, final_text=None, parked=step.input_text == "a")

    out = await _roda([_step("a"), _step("b")], runner)
    assert [r.message for r in out] == ["fala: a"] and out[0].is_final is False


def test_adiar_final_preserva_o_metadata_e_ignora_o_que_nao_e_final():
    r = _Resp("x", metadata={"files": ["f"]})
    adiar_final(r)
    assert r.is_final is False and r.metadata == {"files": ["f"], "persist_reply": True}
    nao_final = _Resp("y", is_final=False)
    adiar_final(nao_final)
    assert nao_final.metadata == {}
    assert adiar_final("texto solto") == "texto solto"


# ── plano reescrito pela guarda do router ───────────────────────────────────


def _svc():
    from modules.desktop.ai_service import AIService

    svc = object.__new__(AIService)

    class _S:
        pipeline_cascade_enabled = True

    svc.settings = _S()
    return svc


PLANO = [
    PipelineStepSpec(intent=IntentType.SERVER_TOOL, input_text="buscar o e-mail mais recente com anexo"),
    PipelineStepSpec(intent=IntentType.SERVER_TOOL, input_text="extrair o anexo"),
    PipelineStepSpec(intent=IntentType.CLIENT_TOOL, input_text="salvar o anexo na pasta"),
]


def test_decisao_devolvida_ao_cerebro_nao_roda_a_cascata_do_classificador():
    decisao = RoutingDecision(intent=IntentType.DIRECT_RESPONSE, pipeline_plan=list(PLANO))
    steps = _svc()._seed_steps(decisao, "pega o anexo do email e salva na pasta")
    assert [(s.intent, s.input_text) for s in steps] == [
        (IntentType.COGNITIVE, "pega o anexo do email e salva na pasta"),
    ]


@pytest.mark.parametrize("intencao", [IntentType.SERVER_TOOL, IntentType.CLIENT_TOOL])
def test_decisao_que_consta_no_plano_segue_em_cascata(intencao):
    decisao = RoutingDecision(intent=intencao, pipeline_plan=list(PLANO))
    steps = _svc()._seed_steps(decisao, "pedido")
    assert [s.intent for s in steps] == [s.intent for s in PLANO]


def test_guarda_que_remapeia_o_passo_preserva_a_cascata():
    """A guarda de mídia troca o passo do vídeo por COGNITIVE e mantém o resto."""
    plano = [
        PipelineStepSpec(intent=IntentType.COGNITIVE, input_text="transcrever o vídeo"),
        PipelineStepSpec(intent=IntentType.WHATSAPP_MESSAGING, input_text="mandar pro fulano"),
    ]
    decisao = RoutingDecision(intent=IntentType.COGNITIVE, pipeline_plan=plano)
    assert len(_svc()._seed_steps(decisao, "pedido")) == 2
