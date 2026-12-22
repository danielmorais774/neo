"""Domínio de uso de uma credencial: UM lugar para ler o que está no cofre.

O campo é texto livre no painel e chega de todo jeito: ``github.com``,
``*.mes.com.br``, ``https://portal.faculdade.br/`` (colado da barra de
endereço). Cada consumidor limpava do seu jeito, e o do navegador do servidor
repassava a URL inteira à browser-use, que não casa padrão com barra: o
``<secret>…</secret>`` foi digitado como TEXTO, tentativa após tentativa, sem
aviso nenhum (sessões bb009a8f e bc253143). Quem precisa do domínio, para
gravar ou para usar, passa por aqui.
"""

from __future__ import annotations

import re

_ESQUEMA = re.compile(r"^([a-z*]+)://")
_FIM_DO_HOST = re.compile(r"[/?#]")


def _partes(raw: str) -> tuple[str, str]:
    """``(esquema, host)`` — o host ainda com o glob, sem caminho, usuário ou porta."""
    valor = (raw or "").strip().lower()
    esquema = ""
    achado = _ESQUEMA.match(valor)
    if achado:
        esquema, valor = achado.group(1), valor[achado.end() :]
    valor = _FIM_DO_HOST.split(valor, maxsplit=1)[0]
    valor = valor.rsplit("@", 1)[-1].split(":")[0]
    return esquema, valor.rstrip(".")


def host_limpo(raw: str) -> str:
    """``'https://*.mes.com.br/x'`` → ``'mes.com.br'``; ``""`` se não sobra um host."""
    host = _partes(raw)[1].lstrip("*.")
    if not host or "*" in host or any(c.isspace() for c in host):
        return ""
    return host


def host_casa(host: str, dominio: str) -> bool:
    """O host da aba é o domínio da credencial (ou um subdomínio dele)?"""
    alvo = host_limpo(dominio)
    host = (host or "").strip().lower().split(":")[0]
    return bool(alvo) and bool(host) and (host == alvo or host.endswith("." + alvo))


def padrao_do_navegador(raw: str) -> str:
    """O padrão que a browser-use entende: ``*.host`` (só https, apex e subdomínios).

    Esquema diferente de https escrito por quem cadastrou (``http*://interno``)
    é mantido: é uma escolha. ``""`` quando o valor não nomeia um host — um
    ``*`` solto deixaria a senha disponível em qualquer página.
    """
    limpo = host_limpo(raw)
    if not limpo:
        return ""
    esquema, host = _partes(raw)
    if esquema in ("", "https"):
        return f"*.{limpo}"
    return f"{esquema}://{host}"


def para_guardar(raw: str) -> str:
    """O que vai para o banco: só o host (e o esquema, quando não é https)."""
    limpo = host_limpo(raw)
    if not limpo:
        return ""
    esquema, host = _partes(raw)
    return limpo if esquema in ("", "https") else f"{esquema}://{host}"
