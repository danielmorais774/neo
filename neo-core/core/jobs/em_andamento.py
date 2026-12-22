"""O que o turno pode fazer e dizer com uma tarefa ainda viva.

O resultado de uma tarefa chega sozinho ao chat. Na sessão 7df0763a o cérebro
não encerrou o turno: ficou 158 s em ``sleep`` no sandbox e ``job_status``,
abriu três tarefas e não respondeu nada. Nas bb009a8f e bc253143 respondeu
"entrei no Campus" segundos depois de enfileirar uma tarefa que morreu no
login. As duas coisas são decididas aqui, em código.
"""

from __future__ import annotations

import re

#: Estados em que a tarefa ainda vai dar notícia sozinha. ``waiting`` fica de
#: fora: ela está parada esperando o Daniel.
VIVOS = ("queued", "running")

#: Tools que abrem tarefa de navegador — é o que se alega ter "entrado".
TOOLS_DE_NAVEGADOR = ("browser_task", "browser_local_task")

ESPERA_RECUSADA = (
    "Não espere aqui: há uma tarefa em andamento nesta conversa e o resultado dela "
    "chega SOZINHO no chat. Encerre o turno agora com uma frase dizendo que avisa "
    "quando terminar."
)
LEITURA_RECUSADA = (
    "Você já olhou essa tarefa neste turno e ela continua em andamento. O resultado "
    "chega SOZINHO no chat: encerre o turno agora com uma frase, sem consultar de "
    "novo nem abrir outra."
)
AINDA_NAO_TERMINOU = "A tarefa ainda não terminou: o resultado chega aqui quando ela acabar."

_SEPARADOR = re.compile(r"\|\||&&|[;\n|&]")
_INERTES = frozenset({"sleep", "echo", "true", "date", "wait", ":", "printf"})

#: Resultado que só a própria tarefa poderia ter visto. Fechada e medida em 301
#: respostas dadas com tarefa viva (28/11): só as duas falsas casam. "Abri" fica
#: de fora (abrir a tarefa é verdade); "achei" também (aparece negado ou futuro).
_FEITO_NA_PAGINA = re.compile(
    r"\b(?:entrei|loguei|autentiquei|preenchi|cliquei"
    r"|fiz\s+(?:o\s+)?login"
    r"|login\s+(?:foi\s+)?(?:feito|realizado|conclu[ií]do)"
    r"|(?:estou|to|tô)\s+(?:logad[oa]|dentro))\b",
    re.IGNORECASE,
)
#: Negação ou condição regendo a frase ("ainda não entrei", "quando eu entrar").
_NAO_E_FATO = re.compile(r"\b(?:n[aã]o|nem|se|quando|assim\s+que|antes\s+de)\b", re.IGNORECASE)
#: O texto que sobrou já diz que o resultado vem depois: não repetir.
_JA_AVISA = re.compile(
    r"\b(?:te\s+aviso|aviso\s+(?:quando|assim)|quando\s+(?:ela\s+)?terminar|assim\s+que\s+"
    r"(?:ela\s+)?(?:terminar|sair|acabar))\b",
    re.IGNORECASE,
)
_FRASE = re.compile(r"[^.!?\n]*[.!?\n]+|[^.!?\n]+$")


def e_so_espera(comando: str) -> bool:
    """O comando não faz nada além de dormir (``sleep 60; echo waited``)?"""
    partes = [p.split() for p in _SEPARADOR.split(str(comando or "")) if p.strip()]
    if not partes or any(p[0] not in _INERTES for p in partes):
        return False
    return any(p[0] == "sleep" for p in partes)


def cortar_alegacoes(texto: str) -> tuple[str, list[str]]:
    """Tira as frases que afirmam o que só a tarefa veria: ``(texto, cortadas)``."""
    cortadas: list[str] = []
    ficam: list[str] = []
    for frase in _FRASE.findall(texto or ""):
        achado = _FEITO_NA_PAGINA.search(frase)
        if achado and not _NAO_E_FATO.search(frase[: achado.start()]):
            cortadas.append(frase.strip())
            if frase.endswith("\n"):
                ficam.append("\n")
        else:
            ficam.append(frase)
    if not cortadas:
        return texto, []
    resto = "".join(ficam).strip()
    if resto and _JA_AVISA.search(resto):
        return resto, cortadas
    return (f"{resto}\n\n{AINDA_NAO_TERMINOU}" if resto else AINDA_NAO_TERMINOU), cortadas
