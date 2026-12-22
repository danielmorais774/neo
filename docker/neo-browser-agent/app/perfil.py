"""O perfil persistente do Chromium (volume /data/profiles): travas de processo morto."""

from __future__ import annotations

import logging
import os
import socket
from pathlib import Path

logger = logging.getLogger("neo-browser-agent")

#: As travas que o Chromium deixa no perfil enquanto roda.
_TRAVAS = ("SingletonLock", "SingletonCookie", "SingletonSocket")


def _processo_vivo(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def destravar_perfil(perfil: Path) -> bool:
    """Tira a trava de um Chromium que não existe mais. Devolve se tirou.

    Recriar o container troca o hostname, e o perfil persistente (volume) fica
    com a trava do processo antigo: o Chromium novo recusa o perfil ("in use by
    another Chromium process on another computer"), a porta de controle nunca
    abre e toda tarefa morre em 30 s (sessões 15dbf5e6 e 863cc4b0, 28/11). Um
    `kill -9` deixa a mesma trava. Só este container usa o volume, então trava
    de outro host, ou de um processo que não está vivo, é sempre resto.
    """
    trava = perfil / "SingletonLock"
    try:
        alvo = os.readlink(trava)
    except OSError:
        return False
    host, _, pid = alvo.rpartition("-")
    if host == socket.gethostname() and pid.isdigit() and _processo_vivo(int(pid)):
        return False
    for nome in _TRAVAS:
        try:
            (perfil / nome).unlink()
        except FileNotFoundError:
            pass
        except OSError as exc:
            logger.warning("não consegui tirar %s de %s: %s", nome, perfil, exc)
    logger.info("trava velha tirada do perfil %s (era de %s)", perfil.name, alvo)
    return True
