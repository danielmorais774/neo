"""Ferramenta do Neo não é programa de shell.

Um modelo que escreve comando (classificador, planejador, cérebro) às vezes põe o nome
de uma ferramenta na posição do programa: ``wm_read notas.txt && cat x``
(fai_20261208_rkf7), ``web_fetch --url https://…`` no Mac (sessão 4534743a). Nenhum
shell, o do usuário nem o do sandbox, tem esses programas: o comando sempre falha com
127, depois de abrir um card de permissão à toa. Quem confere é o código, antes de
despachar; o turno segue em quem tem a ferramenta na mesa.

Só casa nome EXATO do catálogo e só na posição de programa: o nome como argumento
(``grep -rn wm_read .``), dentro de aspas ou de um heredoc é texto e passa.
"""

from __future__ import annotations

import re
import shlex
from functools import lru_cache

_SEPARADORES = set(";&|()\n")
#: Palavras que vêm ANTES do programa sem ser ele.
_PREFIXOS = frozenset({
    "sudo", "env", "time", "nohup", "command", "exec", "nice", "xargs",
    "if", "then", "else", "elif", "do", "while", "until", "!", "{",
})
_ATRIBUICAO = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")


@lru_cache(maxsize=1)
def nomes_de_ferramenta() -> frozenset[str]:
    """Nomes que são ferramenta do Neo. Só os com ``_``: nenhum colide com programa.

    A tabela de risco já é obrigada a conhecer toda tool declarada
    (``tests/authority/test_risk_cobre_o_registry.py``); as três famílias que ela
    classifica por prefixo entram pelas próprias listas, para o nome ser exato.
    """
    from core.authority.risk import _BY_NAME
    from core.scheduler.tools import SCHEDULE_TOOLS
    from modules.datasets.tools import ALL_DATASET_TOOLS
    from modules.finance.tools import FINANCE_TOOLS

    nomes = set(_BY_NAME)
    for lista in (ALL_DATASET_TOOLS, FINANCE_TOOLS, SCHEDULE_TOOLS):
        nomes.update(t.name for t in lista)
    return frozenset(n for n in nomes if "_" in n)


def ferramenta_como_programa(comando: str | None) -> str | None:
    """O nome da ferramenta que ``comando`` tenta executar como programa, ou None.

    Comando que não dá para ler (aspa sem fechar) devolve None: o shell que decida.
    """
    # O corpo de um heredoc é dado, não comando.
    texto = str(comando or "").split("<<", 1)[0]
    lexer = shlex.shlex(texto, posix=True, punctuation_chars="();<>|&\n")
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    try:
        tokens = list(lexer)
    except ValueError:
        return None
    esperando_programa = True
    for token in tokens:
        if token and set(token) <= _SEPARADORES:
            esperando_programa = True
            continue
        if not esperando_programa:
            continue
        if token in _PREFIXOS or token.startswith("-") or _ATRIBUICAO.match(token):
            continue
        if token in nomes_de_ferramenta():
            return token
        esperando_programa = False
    return None
