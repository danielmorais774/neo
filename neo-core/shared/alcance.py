"""O que cada ferramenta ALCANÇA, conferido antes do efeito (C4 de
docs/alcance-e-memoria-do-agente-plan.md).

Session-ff2477c3 e session-134ed20c (28/11): o Neo pediu ao navegador local para
abrir ``file:///Users/usuario/…/plano.md``. O driver recusa ``file://`` no 1º passo,
mas o job já tinha nascido, avisado o Daniel com popup e perguntado a ele "qual o
endereço do Zion?". A recusa existia; vinha DEPOIS do efeito.

Aqui a pergunta "esta ferramenta chega neste alvo?" é feita no ``gate_tool_call``,
o funil por onde passa toda chamada de tool em todo trilho
(``tests/authority/test_portao_em_todo_executor.py``). A resposta é um fato de
capacidade, não de autoridade: vale em sombra ou em enforce.

Tabela, como a de risco (``core/authority/risk.py``): um lugar só para dizer o que
cada uma abre. Só entra o que foi medido: no corpus de 28/11, 1 job ``file://`` em
286 de navegador local, e 12 com ``localhost`` — legítimos, porque o navegador do
Mac abre o localhost do Mac. Por isso a regra olha o ESQUEMA do alvo, nunca "parece
local"; e caminho solto no texto ("salva em ~/Downloads") é destino, não alvo.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

#: Onde mora um caminho absoluto, pelo começo dele. O neo-core roda na VPS: o que
#: começa com /Users/ (macOS) ou ~ é da máquina do Daniel, fora do alcance do
#: servidor; /workspace é o sandbox do cérebro.
MAC = "mac"
SANDBOX = "sandbox"
DESCONHECIDO = "desconhecido"


def lugar_do_caminho(caminho: str) -> str:
    c = (caminho or "").strip()
    if c.startswith("file://"):
        c = urlsplit(c).path or c[len("file://"):]
    if c.startswith(("/Users/", "~/", "~")):
        return MAC
    if c == "/workspace" or c.startswith("/workspace/"):
        return SANDBOX
    return DESCONHECIDO


_INSTEAD_ARQUIVO = (
    "Um arquivo do disco do Daniel não é página: o navegador só abre http(s). Se o que "
    "você precisa é o CONTEÚDO do arquivo, use a cópia que as suas ferramentas já "
    "alcançam — o catálogo de arquivos, ou um registro que guarda o documento (o Zion "
    "guarda o corpo dos planos: zion_get com secao=… ou full=true) — ou o caminho que lê "
    "o disco dele (read_user_file). Não abra tarefa no navegador para ler arquivo."
)


@dataclass(frozen=True)
class Alcance:
    #: Esquemas de URL que a ferramenta abre.
    esquemas: frozenset[str]
    #: Argumentos que SÃO o alvo (uma URL). Vazio, o alvo vai no texto da tarefa.
    campos_alvo: tuple[str, ...] = ()
    #: O que fazer no lugar, quando o alvo está fora.
    instead: str = ""


_HTTP = frozenset({"http", "https"})

_POR_NOME: dict[str, Alcance] = {
    # O navegador do Mac: abre a web e o localhost do próprio Mac; arquivo, não.
    "browser_local_task": Alcance(_HTTP, ("start_url",), _INSTEAD_ARQUIVO),
    # O navegador da VPS: a mesma coisa, e o "disco" dele nem é o do Daniel.
    "browser_task": Alcance(_HTTP, (), _INSTEAD_ARQUIVO),
    "web_fetch": Alcance(_HTTP, ("url",), _INSTEAD_ARQUIVO),
}


def _textos(valor: Any) -> list[str]:
    """Os textos de um argumento (string, ou strings dentro de lista/dict)."""
    if isinstance(valor, str):
        return [valor]
    if isinstance(valor, dict):
        return [t for v in valor.values() for t in _textos(v)]
    if isinstance(valor, (list, tuple)):
        return [t for v in valor for t in _textos(v)]
    return []


def fora_do_alcance(tool_name: str, arguments: dict[str, Any] | None) -> tuple[str, str] | None:
    """(motivo, o que fazer no lugar) quando o alvo da chamada está fora; senão ``None``."""
    alcance = _POR_NOME.get(tool_name)
    if alcance is None:
        return None
    args = arguments or {}
    for campo in alcance.campos_alvo:
        alvo = str(args.get(campo) or "").strip()
        if not alvo:
            continue
        esquema = urlsplit(alvo).scheme.lower()
        if esquema and esquema not in alcance.esquemas:
            return (f"o alvo em `{campo}` é {esquema}://, e {tool_name} só abre "
                    + "/".join(sorted(alcance.esquemas)), alcance.instead)
    if "file" not in alcance.esquemas:
        for texto in _textos(args):
            if "file://" in texto.lower():
                return (f"a tarefa pede um endereço file://, e {tool_name} só abre "
                        + "/".join(sorted(alcance.esquemas)), alcance.instead)
    return None
