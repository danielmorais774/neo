"""Resposta só de pontuação não sai como resposta final (fai_20261129_rux2).

session-6bd0a5b2: o gpt-6-luna rodou 8 rodadas de tool sem erro e fechou com «...»,
que foi salvo e enviado. Nos diários de 29/11 foram 7 de 12 laços longos do luna
(0 de 41 nos outros modelos). Cada porta do laço testava ``strip()``, que aceita
pontuação. A classe: um predicado só (`sem_conteudo`) em toda porta que decide se
há resposta, uma devolução ao modelo com o estado real do turno e, se não vier
texto, uma resposta de recurso montada pelo código com o que rodou.
"""

from collections import Counter
from uuid import uuid4

import pytest

from core.agent.agent_executor import AgentExecutor
from core.bots.self.completion import TurnEnd
from core.cognitive import cognitive_tools_for
from core.entrega.turno import (
    FAILURE_MESSAGE,
    SEM_CONCLUSAO_PREFIXO,
    ValidationGuard,
    sem_conteudo,
    texto_sem_conclusao,
)
from shared import ToolCall, ToolResult
from shared.types import Message, MessageRole
from tests.test_agent_stall_and_rounds import _SQL, _Provider, _Resp as _AResp, _Tools, _agent, _call
from tests.test_cognitive_tool_loop import _FakeExecutor, _Resp, _svc


class _Gravador:
    """Provider roteirizado que guarda as mensagens de cada chamada."""

    def __init__(self, respostas):
        self.respostas = list(respostas)
        self.mensagens: list[list[Message]] = []

    async def complete(self, *, messages, tools=None, **kwargs):
        self.mensagens.append(list(messages))
        return self.respostas.pop(0)


class _Sequencia:
    """Executor que devolve um resultado por chamada, na ordem."""

    def __init__(self, resultados):
        self.resultados = list(resultados)
        self.calls = []

    async def execute_tool_call(self, tc):
        self.calls.append(tc.name)
        return ToolResult(tool_call_id=tc.id, name=tc.name, result=self.resultados.pop(0), execution_time=0.0)


def _busca(i="1", q="a"):
    return _Resp(tool_calls=[ToolCall(id=i, name="search_pks", arguments={"query": q})])


async def _laco(provider, executor, rounds=3):
    svc = _svc({"cognitive_max_tool_rounds": rounds})
    return await svc._run_cognitive_tool_loop(
        provider=provider, messages=[Message(role=MessageRole.USER, content="ache o áudio")],
        req_model=None, model_name="m", provider_name="p", tools=cognitive_tools_for(uuid4()),
        tool_executor=executor, slog=None, trace=None,
    )


# ── o predicado ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize("texto", ["", None, "   ", "\n\n", "...", "…", " . . . ", "—", "**", "?!", "``"])
def test_sem_conteudo_vazio_espaco_e_pontuacao(texto):
    assert sem_conteudo(texto)


@pytest.mark.parametrize("texto", ["Ok.", "👍", "42", "R$ 10", "Feito!", "[[FILE:a.mp3]]"])
def test_resposta_curta_valida_tem_conteudo(texto):
    assert not sem_conteudo(texto)


# ── laço cognitivo ──────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_reticencias_depois_de_tool_ok_volta_ao_modelo_com_o_estado_do_turno():
    p = _Gravador([_busca(), _Resp(content="..."), _Resp(content="Achei o mp3 da coruja.")])
    out = await _laco(p, _FakeExecutor({"found": True}))

    assert out == "Achei o mp3 da coruja."
    # A retentativa levou a resposta dele e o pedido com o que rodou de verdade.
    ultima = p.mensagens[-1]
    assert ultima[-2].role == MessageRole.ASSISTANT and ultima[-2].content == "..."
    assert ultima[-1].role == MessageRole.USER
    assert "search_pks" in ultima[-1].content and "«...»" in ultima[-1].content
    assert "nenhum arquivo foi entregue" in ultima[-1].content


@pytest.mark.asyncio
async def test_reticencias_de_novo_vira_resposta_de_recurso_e_nao_recusa_inventada():
    p = _Gravador([_busca(), _Resp(content="..."), _Resp(content="…")])
    out = await _laco(p, _FakeExecutor({"found": True}))

    assert out.startswith(SEM_CONCLUSAO_PREFIXO)
    assert "search_pks" in out and "Nenhum arquivo saiu" in out
    assert out != FAILURE_MESSAGE and "recusou" not in out
    # Uma devolução só por turno ([entrega] retentativas_sem_conteudo = 1).
    assert len(p.mensagens) == 3


@pytest.mark.asyncio
async def test_chamada_repetida_suprimida_e_depois_reticencias():
    """O caso de 6bd0a5b2: uma das rodadas foi repetição suprimida antes do «...»."""
    p = _Gravador([_busca("1"), _busca("2"), _Resp(content="..."), _Resp(content="...")])
    exe = _FakeExecutor({"found": False})
    out = await _laco(p, exe, rounds=4)

    assert len(exe.calls) == 1  # a 2ª igual não rodou
    assert out.startswith(SEM_CONCLUSAO_PREFIXO) and "search_pks" in out


@pytest.mark.asyncio
async def test_resposta_curta_valida_nao_e_barrada():
    p = _Gravador([_busca(), _Resp(content="Ok.")])
    out = await _laco(p, _FakeExecutor({"found": True}))
    assert out == "Ok."
    assert len(p.mensagens) == 2  # nenhuma retentativa


@pytest.mark.asyncio
async def test_reticencias_na_rodada_final_sem_tools_tambem_volta():
    p = _Gravador([_busca(), _Resp(content="..."), _Resp(content="Resumo: não achei.")])
    out = await _laco(p, _FakeExecutor({"found": False}), rounds=1)
    assert out == "Resumo: não achei."
    # Sem tools na rodada: o pedido não manda chamar ferramenta.
    assert "chame a ferramenta" not in p.mensagens[-1][-1].content


@pytest.mark.asyncio
async def test_erro_que_nao_e_de_validacao_nao_vira_frase_de_recusa():
    p = _Gravador([_busca(), _Resp(content="..."), _Resp(content="...")])
    out = await _laco(p, _FakeExecutor({"ok": False, "error": "timeout lendo a página"}))
    assert out != FAILURE_MESSAGE
    assert out.startswith(SEM_CONCLUSAO_PREFIXO) and "1 com erro" in out


@pytest.mark.asyncio
async def test_recusa_de_validacao_superada_nao_vira_frase_de_recusa():
    p = _Gravador([_busca("1", "a"), _busca("2", "b"), _Resp(content="..."), _Resp(content="...")])
    exe = _Sequencia([{"ok": False, "error": "argumento inválido"}, {"found": True}])
    out = await _laco(p, exe, rounds=4)
    assert out != FAILURE_MESSAGE and out.startswith(SEM_CONCLUSAO_PREFIXO)


@pytest.mark.asyncio
async def test_vazio_depois_de_tool_tambem_ganha_resposta_de_recurso():
    p = _Gravador([_busca(), _Resp(content=""), _Resp(content="")])
    out = await _laco(p, _FakeExecutor({"found": True}))
    assert out.startswith(SEM_CONCLUSAO_PREFIXO)


@pytest.mark.asyncio
async def test_vazio_sem_tool_nenhuma_continua_vazio_para_o_fallback_do_chamador():
    p = _Gravador([_Resp(content=""), _Resp(content="")])
    assert await _laco(p, _FakeExecutor({})) == ""


def test_guarda_conta_o_que_rodou():
    g = ValidationGuard(2)
    g.record("web_fetch", ToolResult(tool_call_id="1", name="web_fetch", result={"ok": True}, execution_time=0))
    g.record("web_fetch", ToolResult(tool_call_id="2", name="web_fetch", result={"ok": True}, execution_time=0))
    g.record("neo_bash", ToolResult(tool_call_id="3", name="neo_bash", result=None, error="exit 1", execution_time=0))
    texto = g.sem_resposta(entregues=1)
    assert "web_fetch ×2" in texto and "neo_bash" in texto and "1 com erro" in texto
    assert "anexado abaixo" in texto
    assert g.final("...") == "..."  # erro que não é de validação não vira recusa


# ── agente do SERVER_TOOL ───────────────────────────────────────────────────


async def _agente(script):
    prov = _Provider(script)
    result = await _agent(prov, _Tools()).execute(
        task="faz um select", provider="fake", model="fake-model", available_tools=[_SQL]
    )
    return result, prov


@pytest.mark.asyncio
async def test_agente_reticencias_volta_ao_modelo():
    result, prov = await _agente([_call("tabelas"), _AResp(content="..."), _AResp(content="Achei 3 tabelas.")])
    assert result["final_response"] == "Achei 3 tabelas."
    assert "sql_query_ro" in prov.calls[-1]["messages"][-1].content


@pytest.mark.asyncio
async def test_agente_reticencias_de_novo_nao_diz_tarefa_concluida():
    result, _ = await _agente([_call("tabelas"), _AResp(content="..."), _AResp(content="...")])
    assert result["final_response"].startswith(SEM_CONCLUSAO_PREFIXO)
    assert "sql_query_ro" in result["final_response"]


@pytest.mark.asyncio
async def test_agente_vazio_depois_de_tool_nao_diz_tarefa_concluida():
    result, _ = await _agente([_call("tabelas"), _AResp(content=None)])
    assert result["final_response"] != "Tarefa concluída."
    assert result["final_response"].startswith(SEM_CONCLUSAO_PREFIXO)


# ── sessão filha ────────────────────────────────────────────────────────────


def test_filha_nao_toma_reticencias_nem_recurso_por_conclusao():
    assert not TurnEnd(final_text="...").normal
    assert not TurnEnd(final_text=texto_sem_conclusao(feitas=Counter({"web_fetch": 2}))).normal
    assert TurnEnd(final_text="Ok.").normal
