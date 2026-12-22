"""Saída cortada do neo_bash (Portwatch, 25/11).

`curl … && cat tracker.json` (274 KB) chegou ao modelo cortado em 60 KB; o aviso
"…[saída truncada]" vinha no fim e `history`/`changes` (o ranking) nunca chegaram.
Ele analisou pela notícia antiga do topo e anunciou o líder errado em toda execução.
"""

import json

from core.workbench.executor import WorkbenchExecutor
from core.workbench.sandbox import SandboxResult, _truncate, json_outline

TRACKER = {
    "updated": "2026-11-25T19:08:07.442Z",
    "news": [{"title": "Belobug takes #1", "body": "x" * 300} for _ in range(40)],
    "efforts": [{"id": f"e{i}"} for i in range(39)],
    "history": [{"date": "2026-11-25", "leader": 78.7, "leaderId": "doomsday"}],
    "changes": [{"text": "DexNom takes #1 at 78%"}],
}


def test_outline_diz_quais_chaves_nao_chegaram() -> None:
    completo = json.dumps(TRACKER, indent=2)
    visto, cortou = _truncate(completo, 4000)
    assert cortou
    linha = json_outline(completo, visto)
    assert "news (40)" in linha and "history (1)" in linha
    assert linha.endswith("NÃO chegaram até você: efforts, history, changes")


def test_outline_so_para_json() -> None:
    assert json_outline("linha 1\nlinha 2", "linha 1") is None
    assert json_outline('{"a": 1', '{"a"') is None  # JSON quebrado: sem outline
    assert json_outline("[1, 2, 3]", "[1") == "uma lista JSON com 3 itens"


def test_aviso_de_corte_vem_antes_da_saida() -> None:
    resultado = SandboxResult(exit_code=0, stdout="{...", stderr="", truncated=True,
                              size_bytes=274000, outline="objeto JSON com as chaves: a")
    payload = WorkbenchExecutor._result_payload(resultado)
    assert list(payload)[:5] == ["ok", "exit_code", "truncated", "note", "json"]
    assert "274000 bytes" in payload["note"] and "jq" in payload["note"]
    assert list(payload).index("stdout") > list(payload).index("note")


def test_saida_inteira_nao_ganha_aviso() -> None:
    payload = WorkbenchExecutor._result_payload(SandboxResult(exit_code=0, stdout="ok", stderr=""))
    assert "note" not in payload and "truncated" not in payload and payload["stdout"] == "ok"
