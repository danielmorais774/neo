"""Nenhuma função do neo-core usa um nome que não existe.

Um nome indefinido só quebra quando o ramo roda, e a suíte quase nunca passa por todos
os ramos. Em 07/12 a variável `attachments_manifest` mudou de lugar e uma linha do
`process_user_input` continuou a usá-la: todo turno morreu com `NameError` e a suíte
passou inteira. A mesma varredura achou o ramo de permissão do diagnóstico de comando
lendo `command` e `tool_arguments` que não recebia, desde abril (fai_20261207_5q82), e
`time` sem import em `mark_device_online`.

Lê a tabela de símbolos de cada arquivo, sem importar nada. Anotação entre aspas não
entra na tabela, então tipos só do verificador (`"SessionFileLogger | None"`) passam.
"""

import builtins
import symtable
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
FORA = {"tests", ".venv", "venv", "alembic", "logs", "__pycache__", "node_modules"}
DO_MODULO = {"__file__", "__name__", "__doc__", "__spec__", "__path__", "__builtins__",
             "__loader__", "__package__", "__annotations__"}


def _tabelas(tabela):
    yield tabela
    for filha in tabela.get_children():
        yield from _tabelas(filha)


def _arquivos():
    for caminho in sorted(RAIZ.rglob("*.py")):
        if not FORA & set(caminho.relative_to(RAIZ).parts):
            yield caminho


def _soltos(caminho: Path, raiz_do_repo: Path = RAIZ) -> list[str]:
    fonte = caminho.read_text(encoding="utf-8")
    raiz = symtable.symtable(fonte, str(caminho), "exec")
    definidos = {
        s.get_name() for s in raiz.get_symbols()
        if s.is_assigned() or s.is_imported() or s.is_namespace()
    } | set(dir(builtins)) | DO_MODULO
    return [
        f"{caminho.relative_to(raiz_do_repo)}:{t.get_lineno()} {t.get_name()} usa {s.get_name()}"
        for t in _tabelas(raiz)
        if t.get_type() != "module"
        for s in t.get_symbols()
        if s.is_global() and s.is_referenced() and s.get_name() not in definidos
    ]


def test_varredura_cobre_o_codigo_de_producao():
    arquivos = {str(c.relative_to(RAIZ)) for c in _arquivos()}
    assert "modules/desktop/ai_service.py" in arquivos
    assert "db/async_client.py" in arquivos
    assert not any(a.startswith("tests/") for a in arquivos)


def test_nenhum_arquivo_importa_com_estrela():
    """`from x import *` define nomes que a tabela de símbolos não vê."""
    com_estrela = [
        str(c.relative_to(RAIZ)) for c in _arquivos()
        if "import *" in c.read_text(encoding="utf-8")
    ]
    assert com_estrela == []


def test_todo_nome_global_usado_existe():
    soltos = [achado for caminho in _arquivos() for achado in _soltos(caminho)]
    assert soltos == []


def test_a_varredura_pega_o_caso_de_07_12(tmp_path):
    """A forma do defeito: a variável foi para outra função e o uso ficou."""
    exemplo = tmp_path / "exemplo.py"
    exemplo.write_text(
        "def montar():\n"
        "    attachments_manifest = 'x'\n"
        "    return attachments_manifest\n"
        "\n"
        "def turno():\n"
        "    return not attachments_manifest\n",
        encoding="utf-8",
    )
    assert _soltos(exemplo, tmp_path) == ["exemplo.py:5 turno usa attachments_manifest"]
