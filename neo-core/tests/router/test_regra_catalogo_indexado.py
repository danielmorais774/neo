"""A regra de roteamento da F9b só existe com `[indice] arquivos` ligado (fai_20261207_pitp).

Ela entrou fixa no prompt principal do classificador: valia para todo mundo com a F9b
desligada, e desligar a flag não desfazia a mudança de roteamento.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from core.router.intent_router import ROUTER_SYSTEM_PROMPT, regra_catalogo_indexado
from shared.ajustes import IndiceDeContexto
from tests.router.test_classifier_truncation import _GOOD_JSON, FakeResponse, build_router

_ANCORA = "válvula BX-42"


def _flag(monkeypatch, **indice):
    config = SimpleNamespace(indice=IndiceDeContexto(**indice))
    monkeypatch.setattr("shared.ajustes.ajustes", lambda: config)


def test_prompt_fixo_nao_tem_a_regra():
    assert _ANCORA not in ROUTER_SYSTEM_PROMPT


@pytest.mark.asyncio
@pytest.mark.parametrize(("indice", "entra"), [
    ({}, False),
    ({"arquivos": True, "modo": "desligado"}, False),
    ({"arquivos": True, "modo": "sombra"}, True),
    ({"arquivos": True, "modo": "ligado"}, True),
])
async def test_regra_do_catalogo_segue_a_flag(monkeypatch, indice, entra):
    _flag(monkeypatch, **indice)
    assert bool(regra_catalogo_indexado()) is entra
    router, provider = build_router([FakeResponse(_GOOD_JSON)])
    await router.classify("qual PDF que te mandei fala da inspeção?")
    sistema = provider.calls[0]["messages"][0].content
    assert (_ANCORA in sistema) is entra
