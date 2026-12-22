"""`file_offer` de arquivo de OUTRA conversa, anterior ao pedido (caso 61fe8479, 02/12).

"pesquisa para mim a letra e coloca no pdf": sem buscar nada, o Neo ofereceu o PDF de
RESUMO E ANÁLISE que a conversa 9dbdc459 tinha gerado. Mesma classe do `file_save` de
sobra do /workspace (fai_20261202_gasb), pela porta do catálogo.
"""
from __future__ import annotations

import time
from datetime import datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest

from core.authority import TurnAuthority, bind_authority, reset_authority
from core.cognitive import cognitive_tools_for
from modules.desktop.ai_service import _AVISO_OFERTA_DE_OUTRA_CONVERSA, _oferta_de_outra_conversa
from shared import ToolCall
from shared.types import Message, MessageRole
from tests.test_cognitive_url_de_memoria_e_imagem import _Executor, _Provider, _Resp, _svc

_AQUI, _LA = uuid4(), uuid4()


def _entrada(sessao, horas_atras):
    return SimpleNamespace(session_id=sessao, created_at=datetime.utcnow() - timedelta(hours=horas_atras),
                           name="Always — Bon Jovi (resumo e análise).pdf")


def test_so_pega_o_de_outra_conversa_e_de_antes():
    agora = time.time()
    assert _oferta_de_outra_conversa(_entrada(_LA, 9), _AQUI, agora) is not None
    assert _oferta_de_outra_conversa(_entrada(_AQUI, 9), _AQUI, agora) is None  # desta conversa
    assert _oferta_de_outra_conversa(_entrada(_LA, -0.01), _AQUI, agora) is None  # feito agora
    assert _oferta_de_outra_conversa(_entrada(None, 9), _AQUI, agora) is None
    assert _oferta_de_outra_conversa(_entrada(_LA, 9), None, agora) is None  # fora de turno
    assert _oferta_de_outra_conversa(None, _AQUI, agora) is None


class _Store:
    def __init__(self, entrada):
        self.entrada = entrada

    async def get(self, file_id):
        return self.entrada


async def _rodar(entrada, chamadas):
    svc = _svc()
    svc.file_store = _Store(entrada)
    fid = "eadca372-31da-400b-aea7-6682af8236d5"
    respostas = [_Resp(tool_calls=[ToolCall(id=str(i), name="file_offer", arguments={"file_id": fid})])
                 for i in range(chamadas)] + [_Resp(content="pronto")]
    provider = _Provider(respostas)
    token = bind_authority(TurnAuthority(session_id=_AQUI))
    try:
        await svc._run_cognitive_tool_loop(
            provider=provider, messages=[Message(role=MessageRole.USER, content="coloca no pdf")],
            req_model=None, model_name="m", provider_name="p", tools=cognitive_tools_for(uuid4()),
            tool_executor=_Executor({"offered": True, "file_id": fid}, nome="file_offer"),
            slog=None, trace=None, pedido="pesquisa para mim a letra e coloca no pdf",
        )
    finally:
        reset_authority(token)
    return [r[-1].content for r in provider.rodadas[1:]]


@pytest.mark.asyncio
async def test_primeira_oferta_de_outra_conversa_nao_roda_e_a_segunda_igual_passa():
    resultados = await _rodar(_entrada(_LA, 9), chamadas=2)
    aviso = _AVISO_OFERTA_DE_OUTRA_CONVERSA.split("{", 1)[0]
    assert aviso in resultados[0] and "OUTRA conversa" in resultados[0]
    assert aviso not in resultados[1] and "offered" in resultados[1]


@pytest.mark.asyncio
async def test_arquivo_desta_conversa_passa_direto():
    resultados = await _rodar(_entrada(_AQUI, 1), chamadas=1)
    assert "OUTRA conversa" not in resultados[0] and "offered" in resultados[0]
