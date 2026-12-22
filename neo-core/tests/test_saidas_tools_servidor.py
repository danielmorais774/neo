"""O caminho normal mantém dados internos, entrega prévia e confere o dono ao reler."""

from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

import core.tools.executor as modulo
from core.agent.context_manager import ContextManager
from core.authority.turn import turno_de_fundo
from core.session.session_manager import _render_tool_trace_note
from core.tools.executor import ToolExecutor
from core.tools.registry import ToolRegistry
from core.workbench.saidas_servidor import _BUSCAR, _INSERIR, _LIMPAR
from core.workbench.tools import WORKBENCH_TOOLS
from modules.desktop.ai_service import _server_step, _summarize_tool_call
from shared.ajustes import Ajustes, ToolOutput
from shared.types import ToolCall, ToolSchema


class Banco:
    def __init__(self):
        self.linhas = {}
        self.lido_por = []
        self.offline = False

    @asynccontextmanager
    async def get_session(self):
        if self.offline:
            raise OSError("fixture offline")
        yield self

    async def execute(self, sql, parametros=None):
        if sql is _LIMPAR:
            return
        if sql is _INSERIR:
            assert parametros["sessao_id"]
            self.linhas[parametros["id"]] = parametros
            return SimpleNamespace(rowcount=1)
        if sql is _BUSCAR:
            self.lido_por.append(parametros["dono"])
            linha = self.linhas.get(parametros["id"])
            corpo = linha["body"] if linha and linha["dono"] == parametros["dono"] else None
            return SimpleNamespace(scalar_one_or_none=lambda: corpo)
        raise AssertionError(sql)

    async def commit(self):
        pass


def _executores(monkeypatch, banco, dono=None):
    config = Ajustes(tool_output=ToolOutput(
        servidor=True, preview_max_bytes=1000, inline_max_chars=1000, contas=[dono] if dono else [],
    ))
    monkeypatch.setattr(modulo, "ajustes", lambda: config)
    monkeypatch.setattr(modulo, "gate_tool_call", AsyncMock(return_value=SimpleNamespace(blocked=False)))
    registro = ToolRegistry()
    registro.register(ToolSchema(
        name="web_fetch", description="Página", parameters={}, module="web", execution="server-side",
    ))
    registro.register(next(t for t in WORKBENCH_TOOLS if t.name == "output_query"))
    ex = ToolExecutor(registro, db=banco)
    cheio = {"ok": True, "text": "começo. " * 250 + "FIM-CODIGO-127"}
    ex.register_module_executor("web", SimpleNamespace(execute=AsyncMock(return_value=cheio)))
    sandbox = AsyncMock(return_value={"ok": True, "file": "workspace"})
    ex.register_module_executor("workbench", SimpleNamespace(execute=sandbox))
    return ex, cheio, sandbox


def chamada(tool, **argumentos):
    return ToolCall(id=str(uuid4()), name=tool, arguments=argumentos)


@pytest.mark.asyncio
async def test_saida_reaberta_entre_turnos_so_pelo_dono(monkeypatch):
    banco = Banco()
    dono, outra_conta = uuid4(), uuid4()
    ex, cheio, sandbox = _executores(monkeypatch, banco, dono)
    with turno_de_fundo(user_id=dono) as autoridade:
        autoridade.session_id = uuid4()
        original = await ex.execute_tool_call(chamada("web_fetch"))
    assert original.result == cheio
    assert original.output_ref in original.prompt_preview
    assert "FIM-CODIGO-127" not in original.prompt_preview
    assert len(original.prompt_preview) <= 1000
    assert "FIM-CODIGO-127" not in ContextManager._format_tool_results([original])

    passo = _server_step("web_fetch", {}, original)
    assert original.output_ref in passo["output"]
    nota = _render_tool_trace_note({"tool_trace": [_summarize_tool_call("web_fetch", {}, original)]})
    assert original.output_ref in nota

    consulta = chamada("output_query", output=original.output_ref, grep="fim-codigo", offset=0)
    with turno_de_fundo(user_id=outra_conta):
        recusada = await ex.execute_tool_call(consulta)
    with turno_de_fundo({"principal": "externo"}, user_id=dono):
        externa = await ex.execute_tool_call(consulta)
    with turno_de_fundo(user_id=dono) as autoridade:
        resultado = await ex.execute_tool_call(consulta)
        assert autoridade.tainted

    assert not recusada.result["ok"] and not externa.result["ok"]
    assert resultado.result["ok"] and "FIM-CODIGO-127" in resultado.result["text"]
    assert banco.lido_por == [outra_conta, dono]
    sandbox.assert_not_awaited()


@pytest.mark.asyncio
async def test_falha_de_gravacao_nao_descarta_nem_pede_consulta(monkeypatch):
    banco = Banco()
    banco.offline = True
    dono = uuid4()
    ex, cheio, _ = _executores(monkeypatch, banco, dono)
    with turno_de_fundo(user_id=dono) as autoridade:
        autoridade.session_id = uuid4()
        resultado = await ex.execute_tool_call(chamada("web_fetch"))
    assert resultado.result == cheio
    assert not resultado.output_ref and not resultado.prompt_preview


@pytest.mark.asyncio
async def test_referencia_ausente_nao_vai_para_o_sandbox(monkeypatch):
    ex, _, sandbox = _executores(monkeypatch, Banco())
    with turno_de_fundo(user_id=uuid4()):
        resultado = await ex.execute_tool_call(chamada("output_query", output=f"saida-servidor:{uuid4()}"))
        outra = await ex.execute_tool_call(chamada("output_query", output="relatorio.json"))
    assert not resultado.result["ok"] and outra.result["ok"]
    sandbox.assert_awaited_once()


def test_rodadas_antigas_do_agente_usam_recibo_quando_a_consulta_esta_disponivel():
    from core.agent.token_counter import TokenCounter
    from shared.types import AgentStep, Message, MessageRole, ToolResult

    contexto = ContextManager(
        token_counter=TokenCounter(), config_saidas=ToolOutput(poda=True, poda_teto_tokens=100),
    )
    contexto.set_initial_messages([Message(role=MessageRole.USER, content="Leia as páginas.")])
    ref = f"saida-servidor:{uuid4()}"
    contexto.add_tool_results(AgentStep(step_number=1, tool_calls=[], tool_results=[
        ToolResult(tool_call_id="1", name="web_fetch", result={"text": "inteiro"},
                   prompt_preview="PREVIA " * 110, output_ref=ref, execution_time=0),
    ]))
    for passo in (2, 3):
        contexto.add_tool_results(AgentStep(step_number=passo, tool_calls=[], tool_results=[
            ToolResult(tool_call_id=str(passo), name="web_fetch",
                       result={"text": f"RECENTE-{passo}"}, execution_time=0),
        ]))

    mensagens = "\n".join(m.content for m in contexto.get_messages_sync())
    assert "Leia as páginas." in mensagens
    assert f"output_query(output={ref!r})" in mensagens
    assert "PREVIA" not in mensagens
    assert "RECENTE-2" in mensagens and "RECENTE-3" in mensagens


@pytest.mark.asyncio
async def test_retomada_do_desktop_religa_o_dono_e_a_procedencia(monkeypatch):
    from core.authority.turn import current_authority
    from modules.desktop.ai_service import AIService

    dono, sid = uuid4(), uuid4()
    ex, _, _ = _executores(monkeypatch, Banco(), dono)
    with turno_de_fundo(user_id=dono) as autoridade:
        autoridade.session_id = uuid4()
        original = await ex.execute_tool_call(chamada("web_fetch"))
    assert current_authority() is None

    svc = object.__new__(AIService)
    svc.sessions = SimpleNamespace(get_history=AsyncMock(return_value=[]))
    # A retomada monta o contexto do sistema numa função só (fai_20261207_8x4r).
    svc._contexto_do_sistema = AsyncMock(return_value=("", {}, False))

    async def handler(*args, **kwargs):
        assert current_authority().tainted
        consulta = await ex.execute_tool_call(chamada("output_query", output=original.output_ref, grep="FIM-CODIGO"))
        yield consulta.result["text"]

    svc._handle_direct_response = handler
    resultado = [texto async for texto in svc._reenter_cognitive(
        sid, user_message="Continue a leitura.", pend={"user_id": str(dono)},
        extra_note=None, slog=None, trace=None, steps=[_server_step("web_fetch", {}, original)],
    )]
    assert "FIM-CODIGO-127" in resultado[0]
    assert current_authority() is None


@pytest.mark.asyncio
async def test_conta_fora_do_piloto_preserva_o_resultado_sem_guardar(monkeypatch):
    banco = Banco()
    ex, cheio, _ = _executores(monkeypatch, banco, uuid4())
    with turno_de_fundo(user_id=uuid4()):
        resultado = await ex.execute_tool_call(chamada("web_fetch"))
    assert resultado.result == cheio
    assert not resultado.output_ref and not banco.linhas


def test_grep_literal_aceita_offset_para_procurar_outra_ocorrencia():
    from core.workbench.saidas_servidor import _recortar

    corpo = "chave: antiga\n" + "meio " * 80 + "\nChave: NOVA"
    trecho = _recortar(corpo, {"grep": "chave", "offset": 14}, 70)
    assert "Chave: NOVA" in trecho["text"]
    assert "antiga" not in trecho["text"]
    assert _recortar(corpo, {"lines": "1", "offset": 0}, 70)["text"] == "chave: antiga\n"


# ── grep e lines sobre a visão em linhas (fai_20261211_z3sj) ─────────────────
#
# Sessão 3db1659a (11/12): a página da Amazon guardada tinha "R$" no topo (a faixa do
# seguro) e o preço do ASUS no caractere 32.004 de 35.916. Seis greps com 'R\$|preço'
# devolveram sempre a janela da 1ª ocorrência, e a tabela saiu sem preço.

def _pagina_da_amazon() -> str:
    import json

    texto = (
        "Notebook ASUS Vivobook 15\n"
        "Faixa de R$3800,01 até R$4000 - Garantia Estendida\n"
        + "\n".join(f"Especificação {i}: valor qualquer da ficha técnica" for i in range(600))
        + "\nComparar com itens similares\nASUS Vivobook 15 | R$ 3.948,95 | até 12x sem juros\n"
    )
    return json.dumps({"ok": True, "url": "https://www.amazon.com.br/dp/X", "text": texto}, ensure_ascii=False, indent=2)


def test_grep_devolve_cada_linha_que_casa_mesmo_no_fim_da_pagina():
    from core.workbench.saidas_servidor import _recortar

    corpo = _pagina_da_amazon()
    assert corpo.count("\n") < 10  # a página inteira é uma linha do JSON
    r = _recortar(corpo, {"grep": r"R\$|preço", "offset": 0}, 8000)
    assert "Faixa de R$3800,01" in r["text"] and "R$ 3.948,95" in r["text"]
    numeros = [int(linha.split(":", 1)[0]) for linha in r["text"].splitlines()]
    assert len(numeros) == 2 and numeros[0] < numeros[1]
    assert r["next_offset"] is None and "note" not in r

    # O número da linha serve para ampliar o achado com lines, na mesma visão.
    n = numeros[1]
    contexto = _recortar(corpo, {"lines": f"{n - 1}-{n}"}, 8000)["text"]
    assert contexto == "Comparar com itens similares\nASUS Vivobook 15 | R$ 3.948,95 | até 12x sem juros\n"


def test_visao_em_linhas_nomeia_os_campos():
    import json

    from core.workbench.saidas_servidor import _visao_em_linhas

    corpo = json.dumps({"ok": True, "results": [{"title": "A", "snippet": "R$ 10"}, {"title": "B", "n": 2}], "vazio": {}})
    assert _visao_em_linhas(corpo) == [
        "ok: true", "results[0].title: A", "results[0].snippet: R$ 10", "results[1].title: B", "results[1].n: 2",
        "vazio: {}",
    ]


def test_pagina_sem_quebra_de_linha_vira_um_trecho_por_ocorrencia():
    import json

    from core.workbench.saidas_servidor import _recortar

    texto = "R$ 9,90 frete. " + "palavra " * 4400 + "Preço final R$ 3.948,95 à vista. " + "fim " * 50
    assert len(texto) > 35_000 and "\n" not in texto
    r = _recortar(json.dumps({"text": texto}), {"grep": r"R\$"}, 8000)
    trechos = r["text"].splitlines()
    assert len(trechos) == 2
    assert trechos[0].startswith("1: text: R$ 9,90") and trechos[0].endswith("…")
    assert trechos[1].startswith("1: …") and "R$ 3.948,95" in trechos[1]
    assert all(len(t) < 320 for t in trechos)


def test_teto_de_trechos_diz_quantos_sobram_e_o_offset_que_continua():
    from core.workbench.saidas_servidor import _recortar
    from shared.ajustes import ToolOutput

    corpo = "\n".join(f"item {i}: R$ {i},00" for i in range(1, 31))
    cfg = ToolOutput(grep_max_trechos=10)
    r = _recortar(corpo, {"grep": "R$"}, 8000, cfg)
    assert r["trechos"] == 10 and r["text"].splitlines()[-1] == "10: item 10: R$ 10,00"
    assert r["next_offset"] is not None and "Mais 20 ocorrência" in r["note"]
    assert f"offset={r['next_offset']}" in r["note"]

    seguinte = _recortar(corpo, {"grep": "R$", "offset": r["next_offset"]}, 8000, cfg)
    assert seguinte["text"].splitlines()[0] == "11: item 11: R$ 11,00"
    ultimo = _recortar(corpo, {"grep": "R$", "offset": seguinte["next_offset"]}, 8000, cfg)
    assert ultimo["text"].splitlines()[-1] == "30: item 30: R$ 30,00" and ultimo["next_offset"] is None

    # O teto em caracteres também vale: trechos que não cabem ficam para o offset.
    curto = _recortar(corpo, {"grep": "R$"}, 60, ToolOutput())
    assert len(curto["text"]) <= 60 and curto["next_offset"] is not None


def test_json_invalido_usa_as_linhas_do_corpo():
    from core.workbench.saidas_servidor import _recortar

    corpo = '{"quebrado": "sem fim\nlinha 2 com R$ 5\nlinha 3'
    r = _recortar(corpo, {"grep": "r$"}, 8000)
    assert r["text"] == "2: linha 2 com R$ 5"
    assert _recortar(corpo, {"lines": "3"}, 8000)["text"] == "linha 3\n"


def test_lines_e_offset_fora_da_visao_sao_recusados():
    from core.workbench.saidas_servidor import _recortar

    with pytest.raises(ValueError, match="2 linhas"):
        _recortar("a\nb", {"lines": "5-9"}, 100)
    with pytest.raises(ValueError, match="Offset"):
        _recortar("a\nb", {"grep": "a", "offset": 999}, 100)
    with pytest.raises(ValueError, match="lines sozinho"):
        _recortar("a\nb", {"lines": "1", "grep": "a"}, 100)
