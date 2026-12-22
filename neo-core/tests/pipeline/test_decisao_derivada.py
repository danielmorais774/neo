"""A continuação e os desvios para o cérebro herdam o que o classificador disse.

docs/busca-por-item-plan.md §4.7 · session-c3659794. O primeiro teste é a trava da
classe: rótulo novo no ``RoutingDecision`` que ninguém classificou como "herda" ou "zera"
falha aqui, em vez de sumir calado na continuação.
"""

import pytest

from core.pipeline.decisao import HERDA, ZERA, decisao_derivada
from core.pipeline.types import Handoff, PipelineStep
from shared.types import IntentType, RoutingDecision


def _raiz(**kw) -> RoutingDecision:
    base = dict(
        intent=IntentType.CLIENT_TOOL, confidence=0.7, tool_name="run_command",
        tool_arguments={"command": "ls"}, raw_command="ls", requires_approval=True,
        needs_plan=True, needs_memory=False, knowledge_keywords=["cachorro"],
        consulta_anterior={"modo": "anterior"},
        onde="sandbox", midia="nenhuma", tipo_tarefa="criacao", gravity="alta",
        register_hint="protocolo", speech_act="question", navegador_do_usuario=True,
        skill_name="home_assistant", skill_hint="music",
        classifier_raw="{}", classifier_payload={"a": 1},
    )
    return RoutingDecision(**{**base, **kw})


def test_todo_campo_da_decisao_esta_em_uma_das_listas():
    campos = set(RoutingDecision.model_fields)
    assert not HERDA & ZERA
    assert campos == HERDA | ZERA, (
        f"sem classificar: {sorted(campos - HERDA - ZERA)}; "
        f"não existem mais: {sorted((HERDA | ZERA) - campos)}"
    )


def test_herda_o_pedido_e_zera_a_acao():
    raiz = _raiz()
    dec = decisao_derivada(raiz, explanation="x")
    for campo in HERDA:
        assert getattr(dec, campo) == getattr(raiz, campo), campo
    padrao = RoutingDecision(intent=IntentType.DIRECT_RESPONSE)
    for campo in ZERA - {"intent", "confidence", "explanation"}:
        assert getattr(dec, campo) == getattr(padrao, campo), campo
    assert dec.intent == IntentType.DIRECT_RESPONSE


def test_mudanca_vence_a_heranca():
    dec = decisao_derivada(_raiz(), explanation="x", needs_memory=True, navegador_do_usuario=False)
    assert dec.needs_memory is True and dec.navegador_do_usuario is False


@pytest.mark.parametrize("geracoes", [1, 3])
def test_a_raiz_atravessa_a_cadeia_de_continuacoes(geracoes):
    raiz = _raiz()
    passo = PipelineStep(intent=IntentType.DIRECT_RESPONSE, input_text="pedido", decision=raiz)
    for n in range(geracoes):
        passo = PipelineStep.from_handoff(
            Handoff(IntentType.DIRECT_RESPONSE, f"ordem {n}", is_self=True), parent=passo
        )
    assert passo.raiz is raiz
    assert PipelineStep.self_correction(passo, kind="close").raiz is raiz


def test_passo_de_skill_continua_isolado():
    pai = PipelineStep(intent=IntentType.DIRECT_RESPONSE, input_text="pedido", decision=_raiz())
    assert PipelineStep.from_handoff(Handoff(IntentType.MUSIC, "toca algo"), parent=pai).raiz is None
