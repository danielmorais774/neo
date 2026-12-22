"""Contexto de conversas antigas: v2 em sombra e ligado (docs/contexto-antigo-plan.md).

Medido em 02/12: 1.655 trechos de outras conversas em 14 dias; 15% eram o próprio pedido de
volta e, numa amostra lida, 1 de 25 turnos trouxe algo útil.
"""
from __future__ import annotations

from uuid import uuid4

import pytest

import shared.ajustes as mod_ajustes
from core.agent.contexto_antigo import Trecho, avaliar, referencia_ao_passado
from modules.desktop.ai_service import AIService
from shared.ajustes import ContextoAntigo, ajustes
from shared.types import ContextLayer, MemorySearchResult
from tests.test_context_selector import _make_decision, _make_selector

AJ = ContextoAntigo()


def _t(chave, texto, nota=0.7, papel="assistant"):
    return Trecho(chave=chave, texto=texto, nota=nota, papel=papel)


def _motivos(av):
    return {v.chave: v.motivo for v in av.vereditos}


def test_lixo_certo_sai_mesmo_com_referencia_ao_passado():
    pedido = "toca o meu mix 2 que pedi para lembrar"
    av = avaliar(pedido, [
        _t("eco", "toca o meu mix 2 que pedi para lembrar", 1.0, "user"),
        _t("cont", "[Continuação automática — não é mensagem do usuário.] Job: x", 0.8, "user"),
        _t("aviso", "Estou gerando o resumo das notícias de IA. Ele chega aqui assim que ficar pronto.", 0.75),
        _t("promessa", "Busquei e te trago o resultado assim que terminar.", 0.74),
        _t("recusa", "Não posso reproduzir a letra completa de Always.", 0.73),
        _t("util", "O último que você me passou foi o **Mix do YouTube 2** (ontem, 09:22). Tocando ele.", 0.67),
        _t("repetido", "O último que você me passou foi o Mix do YouTube 2 (ontem, 09:22). Tocando ele.", 0.66),
    ], AJ)
    assert av.referencia == "que pedi"
    assert _motivos(av) == {
        "eco": "eco", "cont": "continuacao", "aviso": "aviso", "promessa": "aviso",
        "recusa": "recusa", "util": "fica", "repetido": "repetido",
    }


def test_sem_referencia_ao_passado_nada_entra():
    av = avaliar("vamos focar em IA", [_t("a", "vamos abrir a correcao", 0.67, "user"),
                                      _t("b", "como vai?", 0.53, "user")], AJ)
    assert av.referencia is None and av.ficam == []
    assert set(_motivos(av).values()) == {"sem_referencia"}


def test_teto_pela_nota():
    textos = ["o treino de perna da segunda", "a viagem para Recife em março", "o orçamento da reforma",
              "o nome do gato da vizinha", "a senha do wi-fi da casa da praia"]
    trechos = [_t(str(i), t, 0.9 - i / 10, "user") for i, t in enumerate(textos)]
    av = avaliar("lembra daquele assunto?", trechos, AJ)
    assert av.ficam == ["0", "1", "2"] and _motivos(av)["3"] == "teto"


def test_aviso_do_usuario_nao_e_aviso_do_neo():
    av = avaliar("lembra o que eu disse?", [_t("u", "vou buscar meu filho às 18h", 0.7, "user")], AJ)
    assert _motivos(av)["u"] == "fica"


@pytest.mark.parametrize("pedido,aponta", [
    ("voce se lembra do Lorenzo?", True),
    ("toca o meu mix 2 que pedi para lembrar", True),
    ("coloca aquele ultimo mix que te passei para tocar", True),
    ("continua de onde parou", True),
    ("o que a gente falou ontem sobre o Kafka?", True),
    ("me lembra de comprar pão amanhã cedo", False),  # lembrete, não passado
    ("cria um lembrete pras 8h", False),
    ("vamos focar em IA", False),
    ("coloca a minha playlist para tocar", False),
    ("me conta o resumo das notícias", False),
])
def test_referencia_ao_passado(pedido, aponta):
    assert (referencia_ao_passado(pedido, AJ) is not None) is aponta


def test_toml_igual_ao_modelo():
    a = ajustes().contexto_antigo
    assert a.modo == "sombra"
    for campo in ("referencia_ao_passado", "aviso_do_neo", "recusa_do_neo", "rotulo"):
        assert getattr(a, campo) == getattr(AJ, campo), campo


def _memorias():
    sessao = uuid4()
    return [
        MemorySearchResult(content="vamos focar em IA", final_score=1.0, session_id=sessao, role="user",
                           message_id=uuid4()),
        MemorySearchResult(content="Estou gerando o resumo das notícias de IA.", final_score=0.68,
                           session_id=sessao, role="assistant", message_id=uuid4()),
        MemorySearchResult(content="como vai?", final_score=0.53, session_id=sessao, role="user",
                           message_id=uuid4()),
    ]


async def _montar(monkeypatch, modo, pedido="vamos focar em IA"):
    cfg = ajustes().model_copy(update={"contexto_antigo": AJ.model_copy(update={"modo": modo})})
    monkeypatch.setattr(mod_ajustes, "ajustes", lambda: cfg)
    sel = _make_selector()
    return await sel.build_prompt(
        user_message=pedido, user_id=None, decision=_make_decision(), system_context=None,
        recovered_context=_memorias(),
    )


@pytest.mark.asyncio
async def test_sombra_nao_muda_o_prompt_e_anota_o_v2(monkeypatch):
    prompt_sombra, trace = await _montar(monkeypatch, "sombra")
    prompt_antes, _ = await _montar(monkeypatch, "desligado")
    assert prompt_sombra == prompt_antes
    assert "Contexto de conversas anteriores relevantes" in prompt_sombra
    ret = [c for c in trace if c.layer == ContextLayer.RETRIEVED]
    assert all(c.included for c in ret)
    assert [c.detail["v2"]["motivo"] for c in ret] == ["eco", "aviso", "sem_referencia"]
    titulo, corpo = AIService._format_contexto_antigo(trace)
    assert titulo == "Contexto antigo: v2 (sombra)"
    assert "O v2 poria **0**" in corpo and "Aponta para o passado:** não" in corpo


@pytest.mark.asyncio
async def test_ligado_tira_o_lixo_e_rotula(monkeypatch):
    prompt, trace = await _montar(monkeypatch, "ligado")
    assert "Contexto de conversas anteriores" not in prompt and "como vai?" not in prompt
    ret = [c for c in trace if c.layer == ContextLayer.RETRIEVED]
    assert not any(c.included for c in ret)
    assert [c.skip_reason for c in ret] == ["v2:eco", "v2:aviso", "v2:sem_referencia"]

    prompt, trace = await _montar(monkeypatch, "ligado", pedido="lembra quando falamos de como vai?")
    assert AJ.rotulo in prompt and "como vai?" in prompt


@pytest.mark.asyncio
async def test_desligado_nao_anota(monkeypatch):
    _, trace = await _montar(monkeypatch, "desligado")
    assert all(c.detail is None for c in trace if c.layer == ContextLayer.RETRIEVED)
    assert AIService._format_contexto_antigo(trace) is None
