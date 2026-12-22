"""Recall exclui textos entregues e mantém textos omitidos pesquisáveis."""
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from core.memory.conversation_recall import ConversationRecallSearch
from core.memory.indice import _BUSCAR_TERMOS_RECALL, _BUSCAR_RECALL
from core.session.session_manager import PersistentSessionManager
from shared.ajustes import IndiceDeContexto


@pytest.mark.asyncio
async def test_indice_exclui_visiveis_antes_da_cascata(monkeypatch):
    import core.memory.conversation_recall as modulo
    dono, atual, visivel, antiga, achado = (uuid4() for _ in range(5))
    cfg = IndiceDeContexto(modo="ligado", contas=[dono], busca_sombra_dono=str(dono))
    monkeypatch.setattr(modulo, "ajustes", lambda: SimpleNamespace(indice=cfg))
    hits = [dict(session_id=atual, data=datetime(2026, 1, 1), mensagem_id=visivel),
            dict(session_id=antiga, data=datetime(2025, 1, 1), mensagem_id=achado, distancia=.1)]

    async def filtrar(valores, sessao=None, exceto_sessao=None, mensagens_excluidas=(), **kwargs):
        return [x for x in valores if x['mensagem_id'] not in mensagens_excluidas
                and (sessao is None or x['session_id'] == sessao)
                and x['session_id'] != exceto_sessao]
    async def palavra(*args, **kwargs):
        return await filtrar(hits[:1], **kwargs)
    async def vetor(*args, **kwargs):
        return await filtrar(hits[1:], **kwargs)
    indice = SimpleNamespace(buscar_por_palavra=AsyncMock(side_effect=palavra),
                             embeddings_de_busca=AsyncMock(return_value=[[.1]]),
                             buscar_vetor=AsyncMock(side_effect=vetor))
    busca = ConversationRecallSearch(None, indice=indice)
    busca._fill_excerpts = AsyncMock()
    resultado = await busca.search(user_id=dono, query="treino", exclude_session_id=atual,
                                   current_session_before=datetime(2026, 12, 1),
                                   excluded_message_ids=(visivel,))
    assert resultado.track == "indice_vetor"
    assert busca._fill_excerpts.await_args.args[0][0]["session_id"] == antiga
    assert "mensagem_id <> ALL" in str(_BUSCAR_TERMOS_RECALL)
    assert "mensagem_id <> ALL" in str(_BUSCAR_RECALL)


def test_marcador_de_omissao_nao_recebe_id():
    marker = PersistentSessionManager._elision_marker({"role": "assistant", "content": "análise", "_message_id": str(uuid4())}, 5000)
    assert "_message_id" not in marker


def test_trilho_legado_filtra_ids_antes_da_agregacao():
    mid = uuid4()
    busca = ConversationRecallSearch(None)
    busca._excluded_message_ids = (mid,)
    params = {}
    where = busca._common_filters(params, None, uuid4(), datetime(2026, 12, 1))
    assert "cm.id <> ALL" in where
    assert params["excluded_message_ids"] == [mid]
