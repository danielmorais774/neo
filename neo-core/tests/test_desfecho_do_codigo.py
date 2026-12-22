"""Desfecho escrito pelo código chega ao usuário (F4, docs/composicao-como-tool-do-cerebro-plan.md).

A classe: a tool confere o resultado, mas a resposta final dependia de o modelo
copiar o texto dela. O recibo da composição dizia 4 de 5 e nada impedia a resposta
de omitir isso ou de dizer 5. Agora qualquer tool declara ``desfecho`` e os dois
laços (o cognitivo e o do agente) o garantem em toda saída, sem repetir o que o
modelo já disse.
"""
from __future__ import annotations

from uuid import uuid4

import pytest

from core.agent.agent_executor import AgentExecutor, ExecutionStatus
from core.entrega.turno import Desfecho, ValidationGuard, com_desfechos, desfecho_de
from shared import ToolCall, ToolResult
from shared.types import AgentStep
from tests.test_cognitive_fim_das_rodadas import _Provider, _Resp, _rodar, _svc

ESTADO = "Conferi **4 de 5 itens**.\n\nFaltam: Canadá.\n\nSegue a versão parcial.\n\n[[IMAGE:file:abc-123]]"


def _tr(result, name="composicao_montar", error=None):
    return ToolResult(tool_call_id="1", name=name, result=result, error=error, execution_time=0.0)


# ── o mecanismo ─────────────────────────────────────────────────────────────

def test_desfecho_omitido_e_anexado_inteiro():
    final, anexados = com_desfechos("Pronto, montei a imagem!", [ESTADO])
    assert final.startswith("Pronto, montei a imagem!\n\nConferi **4 de 5 itens**.")
    assert final.endswith("[[IMAGE:file:abc-123]]") and len(anexados) == 4


def test_desfecho_copiado_sem_formatacao_nao_se_repete():
    copiado = "Conferi 4 de 5 itens.\n\nFaltam: Canadá.\n\nSegue a versão parcial.\n\n[[IMAGE:file:abc-123|Escudos]]"
    assert com_desfechos(copiado, [ESTADO]) == (copiado, [])


def test_so_o_que_faltou_do_desfecho_entra():
    final, anexados = com_desfechos("Conferi 4 de 5 itens.\n\n[[IMAGE:file:abc-123]]", [ESTADO])
    assert anexados == ["Faltam: Canadá.", "Segue a versão parcial."]
    assert final.count("abc-123") == 1


def test_sem_texto_do_modelo_o_desfecho_e_a_resposta():
    assert com_desfechos("...", [ESTADO])[0] == ESTADO


def test_desfecho_vem_do_resultado_e_a_ultima_de_cada_chave_vale():
    chave, desfecho = desfecho_de("x", _tr({"desfecho": "feito"}))
    assert chave == "x" and desfecho.texto == "feito" and desfecho.partes == (("feito", ()),)
    assert desfecho_de("x", _tr({"desfecho": {"texto": "  "}})) is None
    assert desfecho_de("x", _tr({"desfecho": "feito"}, error="falhou")) is None
    guard = ValidationGuard(3)
    guard.record("composicao_montar", _tr({"ok": False, "desfecho": {"chave": "composicao", "texto": "1 de 5"}}))
    guard.record("composicao_montar", _tr({"ok": True, "desfecho": {"chave": "composicao", "texto": "5 itens"}}))
    assert [d.texto for d in guard.desfechos.values()] == ["5 itens"]


# ── paráfrase com os fatos (reteste de 30/11) ───────────────────────────────

def _pronto(n, fid="abc-123"):
    return Desfecho.de({"partes": [
        {"texto": f"Composição pronta. Os **{n} itens** aprovados estão no PNG.", "fatos": [str(n)]},
        {"texto": f"[[IMAGE:file:{fid}]]"},
    ]})


@pytest.mark.parametrize("resposta, n", [
    # As três respostas do reteste (8bd115b9, a243ee72, 2fd97478): o código repetia a contagem.
    ("Composição pronta. Os **5 emblemas** estão lado a lado, sem título.\n\n[[IMAGE:file:abc-123]]", 5),
    ("Composição pronta. Os **5 itens** estão no PNG.\n\n[[IMAGE:file:abc-123]]", 5),
    ("Composição pronta: as bandeiras dos 12 países da América do Sul, sem título.\n\n[[IMAGE:file:abc-123]]", 12),
    ("Pronto: os cinco logos numa fila só.\n\n[[IMAGE:file:abc-123]]", 5),
])
def test_parafrase_que_traz_os_fatos_nao_ganha_o_trecho_repetido(resposta, n):
    assert com_desfechos(resposta, [_pronto(n)]) == (resposta, [])


def test_parafrase_sem_os_fatos_ganha_o_trecho():
    # Recibo 4 de 5 e a resposta diz 5: falta o 4, e o trecho conferido entra.
    parcial = Desfecho.de({"partes": [
        {"texto": "Conferi **4 de 5 itens**. Segue a versão parcial.", "fatos": ["4", "5"]},
        {"texto": "Faltam: Canadá.", "fatos": ["Canadá"]},
    ]})
    final, anexados = com_desfechos("Os 5 itens estão no PNG.", [parcial])
    assert anexados == ["Conferi **4 de 5 itens**. Segue a versão parcial.", "Faltam: Canadá."]
    # Sem acento e por extenso também é dizer; número dentro de outro (1500) não é.
    assert com_desfechos("Conferi quatro de cinco; faltou o Canada.", [parcial])[1] == []
    assert com_desfechos("Imagem de 1500 px.", [_pronto(5)])[1][0].startswith("Composição pronta")
    assert com_desfechos("Pronto, montei a imagem!", [_pronto(5)])[1] == [
        "Composição pronta. Os **5 itens** aprovados estão no PNG.", "[[IMAGE:file:abc-123]]"]


# ── os dois laços ───────────────────────────────────────────────────────────

class _Montar:
    async def execute_tool_call(self, tool_call):
        return _tr({"ok": True, "estado": "partial", "desfecho": {"chave": "composicao", "texto": ESTADO}},
                   name=tool_call.name)


def _chamada():
    return ToolCall(id="1", name="search_pks", arguments={"query": "monta"})


@pytest.mark.asyncio
async def test_laco_cognitivo_anexa_o_desfecho_que_o_modelo_omitiu():
    provider = _Provider([_Resp(tool_calls=[_chamada()]), _Resp(content="Pronto! As 5 imagens estão lá.")])
    out = await _rodar(_svc(max_rounds=4), provider, _Montar())
    assert out.startswith("Pronto! As 5 imagens estão lá.") and "Conferi **4 de 5 itens**." in out
    assert "[[IMAGE:file:abc-123]]" in out


@pytest.mark.asyncio
async def test_laco_cognitivo_sem_texto_responde_com_o_desfecho():
    """Antes, o turno fechava com "Parei sem conseguir fechar uma resposta"."""
    provider = _Provider([_Resp(tool_calls=[_chamada()]), _Resp(content=""), _Resp(content="")])
    out = await _rodar(_svc(max_rounds=4), provider, _Montar())
    assert out == ESTADO


def test_laco_do_agente_anexa_o_desfecho():
    step = AgentStep(step_number=1, tool_calls=[_chamada()])
    step.tool_results = [_tr({"desfecho": {"chave": "composicao", "texto": ESTADO}})]
    agent = object.__new__(AgentExecutor)
    result = agent._build_result(ExecutionStatus.COMPLETED, "Feito.", [step], 2, uuid4())
    assert result["final_response"] == "Feito.\n\n" + ESTADO
    sem = agent._build_result(ExecutionStatus.COMPLETED, "Feito.", [], 1, None)
    assert sem["final_response"] == "Feito."



@pytest.mark.parametrize("lista, resposta", [
    # session-c7490d7a: a resposta dizia e o código repetia a mesma frase.
    ({"grupo": None, "conferida": False, "faltando": []},
     "A grade está pronta, com 12 bandeiras. Não consegui verificar se a lista está completa."),
    ({"grupo": "América do Sul", "conferida": True, "faltando": []},
     "São 12 bandeiras. Conferi a lista: nenhum país ficou de fora."),
])
def test_conferencia_da_lista_dita_com_outras_palavras_nao_se_repete(lista, resposta):
    from core.composition.reply import outcome_desfecho

    result = {"state": "complete", "present": ["x"] * 12, "missing": [], "file_id": "abc-123"}
    resposta += "\n\n[[IMAGE:file:abc-123]]"
    assert com_desfechos(resposta, [Desfecho.de(outcome_desfecho(result, lista))]) == (resposta, [])
    omissa = "São 12 bandeiras.\n\n[[IMAGE:file:abc-123]]"
    assert len(com_desfechos(omissa, [Desfecho.de(outcome_desfecho(result, lista))])[1]) == 1


def test_reparo_sem_evidencia_nova_preserva_os_dados_da_tabela():
    guard = ValidationGuard(3, guardar_evidencia=True)
    primeiro = {"linhas": ["Janeiro", "Fevereiro"]}
    guard.record("buscar", _tr(primeiro, name="buscar"))
    guard.guardar(
        "| Mês |\n| --- |\n| Janeiro |\n| Fevereiro |\nO arquivo inexistente está salvo.",
        lambda texto: "arquivo inexistente" in texto,
    )
    guard.record("buscar", _tr(primeiro, name="buscar"))
    assert guard.resposta("Tentei novamente.") == "| Mês |\n| --- |\n| Janeiro |\n| Fevereiro |"
    guard.record("gravar", _tr({"ok": False, "error": "falhou"}, name="gravar"))
    assert guard.resposta("Não gravei o arquivo.") == "Não gravei o arquivo."
    guard.record("buscar", _tr({"linhas": ["Março"]}, name="buscar"))
    assert guard.resposta("O dado novo é Março.") == "O dado novo é Março."
