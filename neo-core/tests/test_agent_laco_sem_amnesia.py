"""AgentExecutor: laço sem amnésia (docs/alcance-e-memoria-do-agente-plan.md, C1).

Session-ff2477c3 (28/11): o detector acusou laço e o executor recomeçou o agente do
zero, com só o pedido e o aviso. Três rodadas no mesmo turno: a 2ª esqueceu o plano
já achado e foi atrás de outro; a 3ª voltou a forçar tool depois de "Finalize
imediatamente" e pediu o job de navegador de novo. No corpus desde junho, 8 dos 9
recomeços voltaram sem nenhum resultado, e 5 turnos repetiram ferramenta com efeito
(browser_task, neo_bash_background, chamado_abrir, browser_local_task).

Testado pelo comportamento: o que cada ida ao modelo RECEBEU e o que rodou.
"""

from __future__ import annotations

from typing import Any

import pytest

from core.agent.agent_executor import AgentExecutor
from core.agent.context_manager import ContextManager
from core.agent.loop_detector import LoopDetector
from shared import ToolCall
from shared.types import AgentStep, LoopType, ToolResult, ToolSchema


class _Resp:
    def __init__(self, content: str | None = None, tool_calls: list[ToolCall] | None = None):
        self._content = content
        self._calls = tool_calls or []

    def get_content(self) -> str | None:
        return self._content

    def get_tool_calls(self) -> list[ToolCall]:
        return self._calls


class _Provider:
    def __init__(self, script: list[_Resp]):
        self.script = list(script)
        self.calls: list[dict[str, Any]] = []

    async def complete(self, **kwargs: Any) -> _Resp:
        i = len(self.calls)
        self.calls.append(kwargs)
        return self.script[i]


class _Router:
    def __init__(self, provider: _Provider):
        self.provider = provider

    def get_provider(self, _name: str | None = None) -> _Provider:
        return self.provider

    def get_default_model(self, _name: str | None = None) -> str:
        return "fake-model"

    def list_available_providers(self) -> list[str]:
        return ["fake"]


class _Tools:
    """Conta o que RODOU. ``fixo``: todo resultado igual (o "sem resultados" do Zion)."""

    def __init__(self, fixo: Any = None, por_nome: dict[str, Any] | None = None):
        self.fixo = fixo
        self.por_nome = por_nome or {}
        self.rodou: list[tuple[str, dict]] = []

    async def execute_tool_call(self, tc: ToolCall) -> ToolResult:
        self.rodou.append((tc.name, dict(tc.arguments)))
        if tc.name in self.por_nome:
            res = self.por_nome[tc.name]
        elif self.fixo is not None:
            res = self.fixo
        else:
            res = f"linhas de {tc.arguments.get('q')}"
        return ToolResult(tool_call_id=tc.id, name=tc.name, result=res, execution_time=0.0)


_BUSCA = ToolSchema(name="busca", description="busca", parameters={}, module="t")


def _call(q: str, nome: str = "busca") -> _Resp:
    return _Resp(tool_calls=[ToolCall(name=nome, arguments={"q": q})])


def _agent(provider: _Provider, tools: _Tools, *, modo: str = "continuar", **settings: Any) -> AgentExecutor:
    agent = AgentExecutor(llm_router=_Router(provider), tool_registry=None, tool_executor=tools)
    agent.settings = agent.settings.model_copy(
        update={"cognitive_reasoning_enabled": False, **settings}
    )
    # Independente do neo.toml de quem roda o teste.
    agent._recuperacao_de_laco = lambda: modo  # type: ignore[method-assign]
    agent._limites_de_repeticao = lambda: (3, 800)  # type: ignore[method-assign]
    return agent


async def _run(agent: AgentExecutor, **kw: Any) -> dict[str, Any]:
    return await agent.execute(
        task="me explica os pontos", provider="fake", model="fake-model",
        available_tools=[_BUSCA], **kw,
    )


def _texto(call: dict[str, Any]) -> str:
    return "\n".join(str(m.content or "") for m in call["messages"])


# ── chamada idêntica ────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_chamada_identica_nao_roda_de_novo_e_volta_com_o_resultado():
    prov = _Provider([_call("a"), _call("a"), _Resp(content="pronto")])
    tools = _Tools()
    result = await _run(_agent(prov, tools))

    assert result["status"] == "completed"
    assert tools.rodou == [("busca", {"q": "a"})]
    viu = _texto(prov.calls[2])
    assert "NÃO RODOU — chamada REPETIDA" in viu
    assert "linhas de a" in viu
    # Os passos do resultado são o que rodou de verdade.
    assert sum(len(p.tool_calls) for p in result["steps"]) == 1


@pytest.mark.asyncio
async def test_identica_na_mesma_rodada_roda_uma_vez():
    dupla = _Resp(tool_calls=[
        ToolCall(name="busca", arguments={"q": "a"}),
        ToolCall(name="busca", arguments={"q": "a"}),
    ])
    prov = _Provider([dupla, _Resp(content="pronto")])
    tools = _Tools()
    await _run(_agent(prov, tools))
    assert tools.rodou == [("busca", {"q": "a"})]


@pytest.mark.asyncio
async def test_rodadas_so_repetindo_fecham_sem_tools():
    prov = _Provider([_call("a"), _call("a"), _call("a"), _call("a"), _Resp(content="o que eu tenho")])
    tools = _Tools()
    result = await _run(_agent(prov, tools))

    assert tools.rodou == [("busca", {"q": "a"})]
    final = prov.calls[-1]
    assert final["tools"] is None and "tool_choice" not in final
    assert "3 rodadas seguidas" in _texto(final)
    assert result["final_response"] == "o que eu tenho"
    assert result["status"] == "completed"
    assert result["metadata"]["encerrado_por"] == "repeticao"


# ── laço do detector: aviso na conversa, sem recomeçar ──────────────────────


@pytest.mark.asyncio
async def test_laco_poe_o_aviso_na_conversa_do_turno_sem_recomecar():
    # Três buscas diferentes com o mesmo "nada" → no_progress (como as buscas do Zion).
    prov = _Provider([_call("a"), _call("b"), _call("c"), _Resp(content="achei o plano")])
    tools = _Tools(fixo={"results": []})
    result = await _run(_agent(prov, tools, loop_max_no_progress=3))

    assert result["status"] == "completed"
    assert result["final_response"] == "achei o plano"
    # Nenhuma ida ao modelo recomeçou do zero: o contexto só cresce.
    tamanhos = [len(c["messages"]) for c in prov.calls]
    assert tamanhos == sorted(tamanhos)
    depois = _texto(prov.calls[3])
    assert "ATENÇÃO: As últimas iterações não produziram progresso" in depois
    # E ela ainda vê os três resultados (a rodada A da ff2477c3 se perdia aqui).
    assert depois.count("Tool: busca") == 3
    assert len(tools.rodou) == 3


@pytest.mark.asyncio
async def test_segundo_laco_fecha_numa_rodada_sem_tools():
    prov = _Provider([
        _call("a"), _call("b"), _call("c"),       # 1º laço → aviso
        _call("d"), _call("e"), _call("f"),       # 2º laço → rodada final
        _Resp(content="parei com o que tenho"),
    ])
    tools = _Tools(fixo={"results": []})
    result = await _run(_agent(prov, tools, loop_max_no_progress=3))

    final = prov.calls[-1]
    assert final["tools"] is None
    assert "os resultados das últimas rodadas foram iguais" in _texto(final)
    assert result["final_response"] == "parei com o que tenho"
    assert result["metadata"]["encerrado_por"] == "no_progress"
    assert len(prov.calls) == 7


@pytest.mark.asyncio
async def test_teto_de_chamadas_fecha_direto_sem_aviso_antes():
    dez = _Resp(tool_calls=[ToolCall(name="busca", arguments={"q": str(i)}) for i in range(10)])
    prov = _Provider([dez, _Resp(content="resumo")])
    tools = _Tools()
    result = await _run(_agent(prov, tools, loop_circuit_breaker_limit=10))

    assert len(prov.calls) == 2
    assert prov.calls[1]["tools"] is None
    assert "teto de chamadas" in _texto(prov.calls[1])
    assert result["metadata"]["encerrado_por"] == "circuit_breaker"


@pytest.mark.asyncio
async def test_teto_de_rodadas_responde_com_o_que_tem_em_vez_de_timeout():
    prov = _Provider([_call("a"), _call("b"), _Resp(content="até aqui")])
    tools = _Tools()
    result = await _run(_agent(prov, tools, max_iterations=3))

    assert result["status"] == "completed"
    assert result["final_response"] == "até aqui"
    assert prov.calls[2]["tools"] is None
    assert result["metadata"]["encerrado_por"] == "teto_de_rodadas"


# ── a rodada final diz o que ficou rodando ───────────────────────────────────


@pytest.mark.asyncio
async def test_rodada_final_lista_o_job_que_o_turno_abriu():
    job = {"ok": True, "job_id": "db47", "title": "Ler seções 4.2 e 4.4", "status": "queued"}
    status_job = {"ok": True, "job_id": "velho", "title": "outro", "status": "running"}
    prov = _Provider([
        _Resp(tool_calls=[ToolCall(name="browser_local_task", arguments={"task": "ler"})]),
        _Resp(tool_calls=[ToolCall(name="job_status", arguments={"job_id": "velho"})]),
        _Resp(tool_calls=[ToolCall(name="job_status", arguments={"job_id": "velho"})]),
        _Resp(tool_calls=[ToolCall(name="job_status", arguments={"job_id": "velho"})]),
        _Resp(tool_calls=[ToolCall(name="job_status", arguments={"job_id": "velho"})]),
        _Resp(content="está rodando"),
    ])
    tools = _Tools(por_nome={"browser_local_task": job, "job_status": status_job})
    await _run(_agent(prov, tools))

    final = _texto(prov.calls[-1])
    assert "job_id=db47" in final and "Ler seções 4.2 e 4.4" in final
    # job_status só olha um job que já existia: não é tarefa aberta pelo turno.
    assert "job_id=velho" not in final
    assert [n for n, _ in tools.rodou].count("browser_local_task") == 1


@pytest.mark.asyncio
async def test_rodada_final_sem_texto_o_codigo_responde():
    job = {"ok": True, "job_id": "j1", "title": "Baixar", "status": "queued"}
    prov = _Provider([
        _Resp(tool_calls=[ToolCall(name="browser_task", arguments={"task": "x"})]),
        _Resp(tool_calls=[ToolCall(name="browser_task", arguments={"task": "x"})]),
        _Resp(tool_calls=[ToolCall(name="browser_task", arguments={"task": "x"})]),
        _Resp(tool_calls=[ToolCall(name="browser_task", arguments={"task": "x"})]),
        _Resp(content=None),
    ])
    tools = _Tools(por_nome={"browser_task": job})
    result = await _run(_agent(prov, tools))

    texto = result["final_response"]
    assert texto.startswith("Parei aqui")
    assert "browser_task" in texto and "«Baixar»" in texto


# ── forçamento e passos do turno ─────────────────────────────────────────────


@pytest.mark.asyncio
async def test_nao_forca_tool_depois_do_primeiro_passo_nem_no_modo_antigo():
    # Modo antigo: o laço recomeça a tentativa. A tentativa nova já tem passo no
    # turno, então não força tool (era o "Finalize imediatamente" com required).
    prov = _Provider([_call("a"), _call("a"), _Resp(content="pronto")])
    tools = _Tools()
    result = await _run(_agent(prov, tools, modo="recomecar"), force_tool_first=True)

    assert prov.calls[0].get("tool_choice") == "required"
    assert all("tool_choice" not in c for c in prov.calls[1:])
    # O modo antigo roda a repetida de novo (é o rollback, igual a antes)…
    assert len(tools.rodou) == 2
    # …mas o resultado devolve os passos do turno inteiro, não os da última tentativa.
    assert sum(len(p.tool_calls) for p in result["steps"]) == 2


# ── peças ────────────────────────────────────────────────────────────────────


def _passo(nome: str, q: str, res: str = "r") -> AgentStep:
    tc = ToolCall(name=nome, arguments={"q": q})
    return AgentStep(
        step_number=1, tool_calls=[tc],
        tool_results=[ToolResult(tool_call_id=tc.id, name=nome, result=res, execution_time=0.0)],
    )


def test_detector_depois_do_aviso_conta_so_o_que_veio_depois():
    from shared import get_settings

    det = LoopDetector(get_settings().model_copy(update={"loop_max_identical_calls": 2}))
    det.record_step(_passo("busca", "a"))
    det.record_step(_passo("busca", "a"))
    assert det.check() == LoopType.GENERIC_REPEAT
    det.acknowledge()
    assert det.check() is None
    det.record_step(_passo("busca", "b"))
    assert det.check() is None
    det.record_step(_passo("busca", "a"))
    assert det.check() == LoopType.GENERIC_REPEAT


def test_contexto_junta_resultados_e_avisos_na_mesma_mensagem():
    ctx = ContextManager()
    ctx.set_initial_messages([])
    ctx.add_tool_results(_passo("busca", "a", "achou"), avisos=["Tool: busca\nResult: NÃO RODOU — x"])
    ctx.add_tool_results(AgentStep(step_number=2, tool_calls=[]), avisos=["Tool: busca\nResult: NÃO RODOU — y"])
    primeira, segunda = ctx.get_messages_sync()
    assert "Result: achou" in primeira.content and "NÃO RODOU — x" in primeira.content
    assert segunda.content.startswith("Tool execution results:")
    assert "No tool results" not in segunda.content
