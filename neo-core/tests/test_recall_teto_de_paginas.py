"""Teto de páginas de continuação do `conversation_recall` por turno.

Falha fai_20261205_jzy6 (sessão 5792fbc0, 05/12): depois de "não era essa
conversa, procura outra", o modelo encadeou o cursor da página 2 até a 9 no mesmo
turno (9 rodadas, 34 s) procurando um assunto que não aparecia, e não perguntou
nada ao usuário. O teto (`[indice].recall_paginas_por_turno`) recusa a continuação
sem buscar e sem gastar o cursor salvo: a próxima mensagem continua dali.
"""

from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from core.memory.conversation_recall import RecallSession
from modules.conversation_recall.executor import ConversationRecallExecutor
from modules.conversation_recall.render import render_recall_block, render_recall_summary
from shared.ajustes import IndiceDeContexto


def _montar(monkeypatch, teto: int, n_sessoes: int = 6):
    import core.memory.conversation_recall as recall_module
    import shared.ajustes as ajustes_module
    import shared.config as config_module

    dono, atual = uuid4(), uuid4()
    sessoes = [uuid4() for _ in range(n_sessoes)]
    cfg = IndiceDeContexto(
        modo="ligado", contas=[dono], busca_sombra_dono=str(dono), recall_paginas_por_turno=teto,
    )
    monkeypatch.setattr(recall_module, "ajustes", lambda: SimpleNamespace(indice=cfg))
    monkeypatch.setattr(ajustes_module, "ajustes", lambda: SimpleNamespace(indice=cfg))
    monkeypatch.setattr(config_module, "get_settings", lambda: SimpleNamespace(
        conversation_recall_include_current_session=True, conversation_recall_sessions_per_page=1,
    ))
    sessao = SimpleNamespace(user_id=dono, extra_metadata={})

    async def merge(sid, patch, *, user_id, expected):
        if expected and sessao.extra_metadata["recall"]["next_cursor"] != expected["recall"]["next_cursor"]:
            return False
        sessao.extra_metadata.update(patch)
        return True

    db = SimpleNamespace(get_conversation_session=AsyncMock(return_value=sessao), merge_session_metadata=merge)
    valores = [
        {"session_id": sid, "data": datetime(2026, 11, 1) - timedelta(days=i),
         "distancia": 0.1 + i / 100, "mensagem_id": uuid4()}
        for i, sid in enumerate(sessoes)
    ]

    async def vetor(*args, sessao=None, fim=None, sessoes_ja_exibidas=(), **kwargs):
        return [r for r in valores if r["session_id"] not in sessoes_ja_exibidas
                and (sessao is None or r["session_id"] == sessao)]

    indice = SimpleNamespace(
        buscar_por_palavra=AsyncMock(return_value=[]),
        embeddings_de_busca=AsyncMock(return_value=[[0.1]]),
        buscar_vetor=AsyncMock(side_effect=vetor),
    )

    async def preencher(rows, terms, per_session, result, **kwargs):
        for r in rows:
            result.window.append(RecallSession(
                session_id=r["session_id"], service="neo-desktop",
                first_hit_at=r["first_hit_at"], last_hit_at=r["last_hit_at"],
                hit_count=1, best_rank=r["best_rank"],
            ))

    def executor():
        execucao = ConversationRecallExecutor(db, indice=indice)
        execucao.set_context(dono, atual)
        execucao._current_turn_cutoff = AsyncMock(return_value=datetime(2026, 12, 5))
        execucao._search._fill_excerpts = preencher
        return execucao

    return executor, indice, sessao


@pytest.mark.asyncio
async def test_continuacao_alem_do_teto_nao_busca_nem_gasta_o_cursor(monkeypatch):
    novo_executor, indice, sessao = _montar(monkeypatch, teto=2)

    # Turno 1: a busca nova não conta como continuação.
    p1 = await novo_executor().execute("conversation_recall", {"query": "treino"})
    assert p1["tem_mais"] and p1["proxima_busca_cursor"]

    # Turno 2 ("procura outra"): duas páginas passam, a terceira é recusada.
    turno = novo_executor()
    p2 = await turno.execute("conversation_recall", {"query": "treino", "cursor": p1["proxima_busca_cursor"]})
    p3 = await turno.execute("conversation_recall", {"query": "treino", "cursor": p2["proxima_busca_cursor"]})
    assert p2["erro"] is None and p3["erro"] is None
    chamadas = indice.buscar_vetor.await_count
    cursor_salvo = sessao.extra_metadata["recall"]["next_cursor"]

    p4 = await turno.execute("conversation_recall", {"query": "treino", "cursor": p3["proxima_busca_cursor"]})
    assert p4["erro"] == "teto_de_paginas_no_turno"
    assert p4["total_conversas"] == 3  # 6 conversas, 3 já exibidas
    assert "pergunte ao usuário se ele quer ver mais" in p4["bloco"]
    assert indice.buscar_vetor.await_count == chamadas
    assert sessao.extra_metadata["recall"]["next_cursor"] == cursor_salvo
    # A marca deixa o "pode continuar" do turno seguinte reabrir a busca.
    assert sessao.extra_metadata["recall"]["parou_no_teto"] is True

    # Turno 3: a continuação segue do cursor que ficou salvo, e a página nova
    # grava um cursor sem a marca.
    p5 = await novo_executor().execute("conversation_recall", {"query": "treino", "cursor": cursor_salvo})
    assert p5["erro"] is None and p5["encontrou"]
    assert "parou_no_teto" not in sessao.extra_metadata["recall"]

    # Uma busca nova no turno que bateu no teto ainda roda.
    nova = await turno.execute("conversation_recall", {"query": "corrida"})
    assert nova["erro"] is None


@pytest.mark.asyncio
async def test_teto_de_uma_pagina(monkeypatch):
    novo_executor, _, _ = _montar(monkeypatch, teto=1)
    p1 = await novo_executor().execute("conversation_recall", {"query": "treino"})
    turno = novo_executor()
    p2 = await turno.execute("conversation_recall", {"query": "treino", "cursor": p1["proxima_busca_cursor"]})
    p3 = await turno.execute("conversation_recall", {"query": "treino", "cursor": p2["proxima_busca_cursor"]})
    assert p2["erro"] is None
    assert p3["erro"] == "teto_de_paginas_no_turno"


def test_before_da_proxima_pagina_conta_e_before_novo_nao(monkeypatch):
    """No trilho por palavra a página seguinte vem pelo `before` que o turno devolveu."""
    import shared.ajustes as ajustes_module

    cfg = IndiceDeContexto(recall_paginas_por_turno=1)
    monkeypatch.setattr(ajustes_module, "ajustes", lambda: SimpleNamespace(indice=cfg))
    execucao = ConversationRecallExecutor(db=None)
    proxima = datetime(2026, 10, 1, 12, 0)
    execucao._proximas_before.add(proxima)

    assert execucao._teto_de_paginas("", datetime(2026, 8, 1), None) is False  # recorte novo
    assert execucao._teto_de_paginas("", proxima, None) is False  # 1ª continuação
    assert execucao._teto_de_paginas("", proxima, None) is True   # passou do teto
    assert execucao._teto_de_paginas("tok", None, "abc123") is False  # focada numa conversa


def test_texto_do_teto():
    from core.memory.conversation_recall import RecallResult

    r = RecallResult(query="treino", terms=[], total_sessions=4, error="teto_de_paginas_no_turno")
    assert "Ainda há 4 conversa(s)" in render_recall_block(r)
    assert "nada foi buscado" in render_recall_summary(r)


@pytest.mark.parametrize("texto", [
    "pode continuar", "Sim", "continua", "segue", "mostra mais", "quero ver as próximas",
    "pode sim, continua procurando",
])
def test_pedido_para_seguir(texto):
    from core.memory.recall_triggers import is_pedido_para_seguir

    assert is_pedido_para_seguir(texto)


@pytest.mark.parametrize("texto", [
    "não precisa", "não, pode parar", "pode parar", "já chega", "para aí", "deixa pra lá", "obrigado", "",
    "continua o documento que a gente estava escrevendo ontem sobre a reforma da casa",
])
def test_nao_e_pedido_para_seguir(texto):
    from core.memory.recall_triggers import is_pedido_para_seguir

    assert not is_pedido_para_seguir(texto)


@pytest.mark.asyncio
@pytest.mark.parametrize("keep", [True, False])
async def test_marca_do_teto_vale_um_turno(keep):
    """O desconto de turnos do cursor tira a marca, renovando ou não o cursor."""
    from modules.desktop.ai_service import AIService

    cursor = {"query": "treino", "next_cursor": "abc", "turns_left": 3, "parou_no_teto": True}
    sessao = SimpleNamespace(extra_metadata={"recall": dict(cursor)}, session_metadata=None)
    gravado = {}

    async def merge(sid, patch, *, expected=None, user_id=None):
        assert expected == {"recall": cursor}
        gravado.update(patch)
        return True

    service = object.__new__(AIService)
    service.db = SimpleNamespace(
        get_conversation_session=AsyncMock(return_value=sessao), merge_session_metadata=merge,
    )
    await service._touch_recall_cursor(uuid4(), keep=keep)
    assert "parou_no_teto" not in gravado["recall"]
    assert gravado["recall"]["next_cursor"] == "abc"


def test_trace_do_recall_guarda_o_erro_e_a_checagem_do_teto_le():
    """Sessão 87bba110: com o teto atingido, o verificador de promessa abria um passo
    a mais. O código lê o teto pelo trace e não deixa o turno se autocontinuar."""
    from modules.desktop.ai_service import _parou_num_teto, _summarize_tool_call

    teto = SimpleNamespace(error=None, result={
        "assinatura_acertos": None, "resumo": "teto de páginas deste turno atingido",
        "bloco": "…", "erro": "teto_de_paginas_no_turno",
    })
    pagina = SimpleNamespace(error=None, result={
        "assinatura_acertos": "abc", "resumo": "3 conversa(s)", "bloco": "…", "erro": None,
    })
    args = {"query": "treino", "cursor": "x"}

    resumo_teto = _summarize_tool_call("conversation_recall", args, teto)
    resumo_pagina = _summarize_tool_call("conversation_recall", args, pagina)
    assert resumo_teto["erro"] == "teto_de_paginas_no_turno"
    assert "erro" not in resumo_pagina

    assert _parou_num_teto([resumo_pagina, resumo_teto]) == "recall"
    assert not _parou_num_teto([resumo_pagina])
    assert not _parou_num_teto(None)
    # Outro erro do recall não fecha a autocontinuação.
    outro = _summarize_tool_call("conversation_recall", args, SimpleNamespace(
        error=None, result={"erro": "cursor_vetorial_indisponivel"},
    ))
    assert not _parou_num_teto([outro])

@pytest.mark.asyncio
async def test_continuacao_conserva_exclusoes_do_historico(monkeypatch):
    novo_executor, indice, sessao = _montar(monkeypatch, teto=2)
    primeiro, segundo = uuid4(), uuid4()
    turno1 = novo_executor()
    turno1._history_ids = (primeiro,)
    pagina = await turno1.execute("conversation_recall", {"query": "treino"})
    assert sessao.extra_metadata["recall"]["history_ids"] == [str(primeiro)]
    turno2 = novo_executor()
    turno2._history_ids = (segundo,)
    await turno2.execute("conversation_recall", {"query": "treino", "cursor": pagina["proxima_busca_cursor"]})
    assert set(indice.buscar_vetor.await_args.kwargs["mensagens_excluidas"]) == {primeiro, segundo}
