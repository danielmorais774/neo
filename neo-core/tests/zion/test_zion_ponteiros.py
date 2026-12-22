"""O resultado do Zion na língua do Neo (docs/alcance-e-memoria-do-agente-plan.md, C2).

Medido 28/11: 36 dicas (``next``/``omitted``) em 5 turnos, NENHUMA executável pelo
Neo — ``record_related`` não existia aqui, ``sort``/``limit``/``full`` não eram
argumentos, e "read that file" mandava ler um .md do Mac. Na session-ff2477c3 o Neo
foi ler o plano pelo navegador com file://, com o corpo guardado no Zion.

O contrato travado aqui: toda dica que chega ao modelo é uma chamada que o próprio
Neo aceita (``traduzir`` não levanta), nos nomes e argumentos dele.
"""

from __future__ import annotations

import json
import os
from typing import Any

import pytest

from core.zion import ZION_TOOL_NAMES, ZION_TOOLS, ZionToolExecutor
from core.zion.tools import KINDS, normalizar_kinds, traduzir, traduzir_ponteiros
from shared import ajustes as mod_ajustes

_ARGS = {t.name: set(t.parameters) for t in ZION_TOOLS}
_PATH = "/Users/usuario/Documents/projects/neo/neo-core/docs/bots-sessao-filha-plan.md"

#: As formas reais que o Zion devolveu (S0, 28/11), sem o conteúdo.
BUSCA_VAZIA = {
    "query": "plano pontos 4.2 4.4", "results": [], "confidence": "none",
    "unmatched_terms": ["plano"],
    "next": [{"tool": "memory_search", "args": {"sort": "recent", "kinds": ["pln"], "limit": 5},
              "why": "no word matched; list the latest records"}],
}
BUSCA_BAIXA = {
    "query": "x", "results": [{"id": "mem_1"}], "confidence": "low",
    "next": [{"tool": "record_related", "args": {"id": "mem_1"}, "why": "records tied"}],
}
PLANO = {
    "id": "pln_20261128_25a9", "kind": "plan", "title": "O Neo delega para si mesmo",
    "source_path": _PATH, "source_relpath": "neo-core/docs/bots-sessao-filha-plan.md",
    "body": "", "phases": [],
    "omitted": {"body": {"chars": 21500, "reason": f"copy of {_PATH}; read that file",
                         "call": {"tool": "record_get", "args": {"id": "pln_20261128_25a9", "full": True}}}},
}
SESSAO = {
    "id": "ses_1", "kind": "session", "body": "",
    "omitted": {"dirty_files": {"count": 20, "call": {"tool": "record_get", "args": {"id": "ses_1", "full": True}}}},
}
RESUMO = {"domain": "neo", "brief": '+39 more → memory_search(sort="recent", kinds=["session"], domain="neo")\n'
                                     "Details: memory_search(query) · record_related(id) · record_get(id)."}


def _dicas(valor: dict[str, Any]) -> list[dict[str, Any]]:
    saida = list(valor.get("next") or [])
    for corte in (valor.get("omitted") or {}).values():
        for chave in ("call", "alt"):
            if isinstance(corte, dict) and corte.get(chave):
                saida.append(corte[chave])
    return saida


@pytest.mark.parametrize("valor", [BUSCA_VAZIA, BUSCA_BAIXA, PLANO, SESSAO])
def test_toda_dica_traduzida_e_uma_chamada_que_o_neo_aceita(valor):
    traduzido = traduzir_ponteiros(valor)
    for dica in _dicas(traduzido):
        assert dica["tool"] in ZION_TOOL_NAMES
        assert set(dica["args"]) <= _ARGS[dica["tool"]]
        traduzir(dica["tool"], dica["args"], limite_busca=8)  # não levanta


def test_dica_sem_equivalente_sai():
    assert "next" not in traduzir_ponteiros(BUSCA_BAIXA)


def test_kind_do_prefixo_do_id_vira_o_tipo():
    dica = traduzir_ponteiros(BUSCA_VAZIA)["next"][0]
    assert dica == {"tool": "zion_search", "args": {"sort": "recent", "kinds": ["plan"], "limit": 5},
                    "why": "no word matched; list the latest records"}


def test_corpo_do_plano_aponta_para_a_copia_do_zion_e_nao_para_o_mac():
    traduzido = traduzir_ponteiros(PLANO)
    corte = traduzido["omitted"]["body"]
    assert "read that file" not in corte["reason"]
    assert corte["call"]["tool"] == "zion_get" and "secao" in corte["call"]["args"]
    assert corte["alt"] == {"tool": "zion_get", "args": {"id": "pln_20261128_25a9", "full": True}}
    assert "não abre" in traduzido["source_onde"]


def test_resumo_cita_as_tools_do_neo():
    brief = traduzir_ponteiros(RESUMO)["brief"]
    assert "zion_search(" in brief and "zion_get(" in brief
    assert "memory_search(" not in brief and "record_get(" not in brief


def test_kinds():
    assert normalizar_kinds(["pln", "plan", "Falhas", ""]) == ["plan", "failure"]
    assert normalizar_kinds("rule, gotcha") == ["rule", "gotcha"]
    with pytest.raises(ValueError) as erro:
        normalizar_kinds(["planilha"])
    assert all(k in str(erro.value) for k in KINDS)


def test_traducao_dos_argumentos_novos():
    assert traduzir("zion_search", {"sort": "recent", "kinds": ["pln"]}, limite_busca=8) == (
        "memory_search", {"limit": 8, "sort": "recent", "kinds": ["plan"]},
    )
    assert traduzir("zion_search", {"query": "x", "limit": 99, "since": "2026-11-20", "status": "active"}, limite_busca=8)[1] == {
        "limit": 20, "query": "x", "since": "2026-11-20", "status": ["active"],
    }
    assert traduzir("zion_get", {"id": "pln_1", "secao": "4.2"}, limite_busca=8) == ("record_get", {"id": "pln_1", "full": True})
    assert traduzir("zion_get", {"id": "ses_1", "checkpoints": 5}, limite_busca=8) == ("record_get", {"id": "ses_1", "checkpoints": 5})
    with pytest.raises(ValueError, match="sort='recent'"):
        traduzir("zion_search", {}, limite_busca=8)


# ── executor: seção e corpo grande ────────────────────────────────────────────

_CORPO = "# Plano\n\n## 4. O desenho\n\n### 4.2 O que a filha recebe\n\nbriefing\n\n### 4.4 A alteração vai à filha\n\nalteração\n\n" + (
    "## 9. Anexo\n\n" + ("linha de anexo muito longa\n" * 400)
)


class _Cliente:
    def __init__(self, respostas: dict[str, Any]):
        self.respostas = respostas
        self.chamadas: list[tuple[str, dict]] = []

    async def chamar(self, tool: str, args: dict) -> Any:
        self.chamadas.append((tool, dict(args)))
        return self.respostas[tool]


@pytest.fixture
def ligado(tmp_path, monkeypatch):
    caminho = tmp_path / "neo.toml"
    caminho.write_text('[zion]\nconsulta_habilitada = true\nmax_chars = 3000\n', encoding="utf-8")
    antes = caminho.stat().st_mtime_ns
    os.utime(caminho, ns=(antes + 10**9, antes + 10**9))
    monkeypatch.setenv("NEO_AJUSTES", str(caminho))
    monkeypatch.setattr(mod_ajustes, "_cache", None)


def _executor(cliente: _Cliente) -> ZionToolExecutor:
    ex = ZionToolExecutor()
    ex._cliente_para = lambda url, timeout_s: cliente  # type: ignore[method-assign]
    return ex


@pytest.mark.asyncio
async def test_secao_pelo_numero_vem_inteira_e_so_ela(ligado):
    cliente = _Cliente({"record_get": {**PLANO, "body": _CORPO, "omitted": None}})
    res = await _executor(cliente).execute("zion_get", {"id": "pln_20261128_25a9", "secao": "4.2"})
    assert res["ok"] is True
    z = res["zion"]
    assert z["secao"].startswith("4.2") and z["texto"].startswith("### 4.2") and "briefing" in z["texto"]
    assert "4.4" not in z["texto"]
    assert cliente.chamadas == [("record_get", {"id": "pln_20261128_25a9", "full": True})]


@pytest.mark.asyncio
async def test_corpo_grande_volta_como_sumario_nunca_cortado_no_comeco(ligado):
    cliente = _Cliente({"record_get": {**PLANO, "body": _CORPO, "omitted": None}})
    res = await _executor(cliente).execute("zion_get", {"id": "pln_20261128_25a9", "full": True})
    z = res["zion"]
    assert "body" not in z and "zion_cortado" not in res
    assert any(l.strip().startswith("4.4 A alteração") for l in z["sumario"])
    assert "secao=" in z["aviso"]


@pytest.mark.asyncio
async def test_secao_que_nao_existe_traz_o_sumario_e_lista_as_que_existem(ligado):
    cliente = _Cliente({"record_get": {**PLANO, "body": _CORPO, "omitted": None}})
    res = await _executor(cliente).execute("zion_get", {"id": "pln_20261128_25a9", "secao": "7.3"})
    # Não é erro: o modelo recebe o que dá para ler e a lista (a versão de erro
    # cortava a lista em 600 caracteres).
    assert res["ok"] is True
    z = res["zion"]
    assert "7.3" in z["aviso_secao"] and "4.2 O que a filha recebe" in z["aviso_secao"]
    assert any(l.strip().startswith("4.4 A alteração") for l in z["sumario"])


@pytest.mark.asyncio
async def test_secao_pedida_em_registro_sem_titulos_traz_o_corpo(ligado):
    """session-2d66817b: memória curta, sem títulos, e o modelo pedindo 'contexto',
    o título do registro… A resposta era "Seções: " com a lista vazia."""
    memoria = {"id": "mem_1", "kind": "memory", "title": "Estado", "body": "Primeira linha.\nSegunda linha."}
    cliente = _Cliente({"record_get": memoria})
    res = await _executor(cliente).execute("zion_get", {"id": "mem_1", "secao": "contexto"})
    assert res["ok"] is True
    z = res["zion"]
    assert z["body"].startswith("Primeira linha") and "não tem seções" in z["aviso_secao"]


@pytest.mark.asyncio
async def test_registro_grande_sem_titulos_traz_o_comeco(ligado):
    memoria = {"id": "mem_2", "kind": "memory", "title": "Longa", "body": "linha comprida de texto\n" * 400}
    cliente = _Cliente({"record_get": memoria})
    res = await _executor(cliente).execute("zion_get", {"id": "mem_2", "full": True})
    z = res["zion"]
    assert z["body"].startswith("linha comprida") and "começo" in z["aviso"]
    assert len(json.dumps(res, ensure_ascii=False)) <= 3000 + 200


@pytest.mark.asyncio
async def test_busca_traz_assinatura_dos_ids_mesmo_cortada(ligado):
    acertos = {"results": [{"id": "ses_1", "snippet": "x" * 4000}, {"id": "mem_2", "snippet": "y"}]}
    cliente = _Cliente({"memory_search": acertos})
    a = await _executor(cliente).execute("zion_search", {"query": "tarefa"})
    acertos_reordenados = {"results": list(reversed(acertos["results"]))}
    cliente.respostas["memory_search"] = acertos_reordenados
    b = await _executor(cliente).execute("zion_search", {"query": "outra coisa"})
    assert "zion_cortado" in a
    assert a["assinatura_acertos"] == b["assinatura_acertos"]


def test_fronteira_pela_origem_e_nao_pelo_assunto():
    from core.zion import ZION_TOOLS

    for tool in ZION_TOOLS:
        assert "vida pessoal" not in tool.description
        assert "tarefa pessoal que ele" in tool.description or tool.name == "zion_get"


@pytest.mark.asyncio
async def test_kind_invalido_e_erro_antes_de_ir_ao_zion(ligado):
    cliente = _Cliente({})
    res = await _executor(cliente).execute("zion_search", {"query": "x", "kinds": ["planilha"]})
    assert res["ok"] is False and "plan" in res["error"]
    assert cliente.chamadas == []
