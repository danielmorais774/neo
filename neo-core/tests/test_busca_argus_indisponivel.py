"""Busca local sem o Argus: o Neo diz que o motor está fora, nunca "não encontrei".

Caso real: sessão 67d984d0 (19/12). O Desktop não achou o runtime do Argus,
toda busca voltou `argus_indisponivel`, e o Neo respondeu "Não encontrei um
arquivo que corresponda aos filtros" três vezes, repetindo a busca a cada turno.
"""

import json
from types import SimpleNamespace
from uuid import uuid4

import pytest

from modules.desktop.ai_service import (
    AIService,
    _argus_fora_do_ar,
    _argus_nao_rodou,
    _desfecho_da_busca_local,
    _render_file_tool_result,
)


def _argus_vazio(corte: str, **extra):
    # Formato do `empty_argus` do Desktop (busca_arquivos/argus.rs).
    return {"status": "ok", "motor": "argus", "argus_status": "failed", "resultados": [],
            "total": 0, "parcial": True, "cortes": [corte],
            "escopo": {"pasta": None, "recursivo": True}, **extra}


def _passo(payload):
    return {"tool": "buscar_arquivos", "command": "buscar_arquivos", "ok": True, "output": json.dumps(payload)}


def test_argus_indisponivel_vira_aviso_e_nao_ausencia():
    texto = _desfecho_da_busca_local([_passo(_argus_vazio("argus_indisponivel"))])
    assert texto.startswith("O Argus está indisponível neste Desktop")
    assert "não posso dizer que eles não existem" in texto
    assert "Tentar de novo não adianta" in texto
    assert "Não encontrei" not in texto
    assert "pasta específica" not in texto


@pytest.mark.parametrize("corte", ["nenhuma_raiz_local_disponivel", "filtros_exatos_indisponiveis"])
def test_recusa_do_pedido_diz_o_motivo_sem_dizer_que_o_argus_caiu(corte):
    texto = _desfecho_da_busca_local([_passo(_argus_vazio(corte))])
    assert texto.startswith("O Argus não rodou:")
    assert "Tentar de novo" not in texto
    assert not _argus_fora_do_ar([_passo(_argus_vazio(corte))])


def test_falha_sem_corte_conhecido_ainda_nao_vira_ausencia():
    assert _argus_nao_rodou(_argus_vazio("algo_novo")) == "A busca do Argus falhou."


def test_busca_que_rodou_e_nao_achou_mantem_o_desfecho_de_ausencia():
    rodou = {"status": "ok", "motor": "argus", "argus_status": "completed", "resultados": [],
             "total": 0, "parcial": False, "cortes": [],
             "cobertura": [{"pasta": "Downloads", "outcome": "completed"}]}
    assert _argus_nao_rodou(rodou) == ""
    assert _desfecho_da_busca_local([_passo(rodou)]).startswith("Não encontrei um arquivo")


def test_varredura_local_com_resultado_nao_e_argus_parado():
    # Sem o Argus, busca só por nome cai na varredura local e funciona.
    varredura = {"status": "ok", "motor": "varredura_local", "fallback": "argus_indisponivel",
                 "resultados": [{"caminho": "/Users/x/Downloads/relatorio.pdf"}], "total": 1}
    assert _argus_nao_rodou(varredura) == ""
    assert not _argus_fora_do_ar([_passo(varredura)])


def test_trava_so_liga_com_o_argus_fora_de_verdade():
    assert _argus_fora_do_ar([_passo(_argus_vazio("argus_indisponivel"))])
    assert _argus_fora_do_ar([_passo(_argus_vazio("argus_desativado"))])
    assert not _argus_fora_do_ar([])


def test_nota_do_cerebro_manda_dizer_que_o_argus_esta_fora():
    _saida, nota = _render_file_tool_result(
        "buscar_arquivos", _argus_vazio("argus_indisponivel"), None, "",
    )
    assert nota.startswith("O Argus está indisponível neste Desktop")
    assert "não afirme que o arquivo não existe" in nota


@pytest.mark.asyncio
async def test_resposta_do_turno_fala_do_argus_mesmo_quando_o_modelo_diz_nao_encontrei():
    async def gravar(*args, **kwargs):
        pass

    async def formatar(*args, **kwargs):
        return "Não encontrei um arquivo que corresponda aos filtros da busca."

    svc = object.__new__(AIService)
    svc.sessions = SimpleNamespace(add_message=gravar)
    svc._format_tool_result = formatar
    passos = [_passo(_argus_vazio("argus_indisponivel"))]
    respostas = [
        resp async for resp in svc._answer_from_steps(
            uuid4(), "acha o relatório de vendas", passos,
            motivo="O Argus está indisponível neste Desktop.", slog=None,
        )
    ]
    assert respostas[-1].message.startswith("O Argus está indisponível neste Desktop")
