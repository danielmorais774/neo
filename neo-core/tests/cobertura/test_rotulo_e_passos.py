"""Rótulo `conjunto` do classificador e os passos que o livro lê."""

from __future__ import annotations

from core.pipeline.decisao import HERDA, decisao_derivada
from core.router.intent_router import _conjunto
from modules.desktop.ai_service import _server_step
from shared import ToolResult
from shared.types import IntentType, RoutingDecision


def test_conjunto_normalizado():
    assert _conjunto("pasta") == "pasta"
    assert _conjunto("Anexos") == "anexos"
    assert _conjunto("busca-imagem") == "busca_imagem"
    assert _conjunto("não") == "nao"
    assert _conjunto("todos") is None and _conjunto(None) is None


def test_conjunto_herda_nas_continuacoes():
    assert "conjunto" in HERDA
    raiz = RoutingDecision(intent=IntentType.CLIENT_TOOL, confidence=0.9, conjunto="pasta")
    assert decisao_derivada(raiz, explanation="fim do plano").conjunto == "pasta"


def test_file_read_guarda_se_a_leitura_veio_inteira():
    conteudo = "x" * 9000
    tr = ToolResult(tool_call_id="c", name="file_read", execution_time=0.0, result={
        "content": conteudo, "start_line": 1, "end_line": 300, "has_more": False,
        "truncated_by_cap": False, "file_id": "f1", "name": "a.txt"})
    passo = _server_step("file_read", {"file_id": "f1"}, tr)
    assert passo["leitura"] == {"file_id": "f1", "nome": "a.txt", "completa": True}
    assert conteudo in passo["output"]  # além dos 4.000 de sempre
    cortado = ToolResult(tool_call_id="c", name="file_read", execution_time=0.0, result={
        "content": "x", "start_line": 1, "has_more": True, "file_id": "f1", "name": "a.txt"})
    assert _server_step("file_read", {"file_id": "f1"}, cortado)["leitura"]["completa"] is False
    outra = ToolResult(tool_call_id="c", name="wm_read", execution_time=0.0, result={"content": "y" * 9000})
    assert "leitura" not in _server_step("wm_read", {}, outra)
    assert len(_server_step("wm_read", {}, outra)["output"]) <= 4000
