"""Conferência do formato de um link de mídia (F9).

Antes de oferecer "MP3" ao usuário, lê só o começo do arquivo (``Range``, poucos
bytes) e confere Content-Type e magic bytes. Link "mp3" que serve HTML é
recusado. O que não é arquivo (página do YouTube, do SoundCloud) ou não deu para
conferir sai ``não conferido``: nunca "conferido" por suposição.

Mesma política de rede do ``web_fetch``: host privado/local é bloqueado, a cada
redirect.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from urllib.parse import urljoin, urlparse

import httpx

from modules.web_search.fetch import _host_is_private, headers_for

logger = logging.getLogger(__name__)

NAO_CONFERIDO = "não conferido"
_MAX_REDIRECTS = 3

#: Extensão do caminho → família esperada. Só estas URLs apontam para arquivo.
_EXTENSOES = {
    **{e: "audio" for e in ("mp3", "m4a", "aac", "ogg", "oga", "opus", "wav", "flac")},
    **{e: "video" for e in ("mp4", "m4v", "webm", "mkv", "mov", "ogv")},
    **{e: "image" for e in ("jpg", "jpeg", "png", "gif", "webp", "svg", "avif")},
}


@dataclass(frozen=True)
class Formato:
    #: ``conferido`` | ``recusado`` | ``nao_conferido``
    estado: str
    #: mime detectado (``audio/mpeg``) quando conferido
    tipo: str = ""
    motivo: str = ""

    def rotulo(self) -> str:
        if self.estado == "conferido":
            return self.tipo
        return NAO_CONFERIDO


def familia_pela_url(url: str) -> str | None:
    """Família de arquivo que a extensão do caminho promete; ``None`` = é página."""
    caminho = urlparse(url).path.rsplit("/", 1)[-1]
    if "." not in caminho:
        return None
    return _EXTENSOES.get(caminho.rsplit(".", 1)[-1].lower())


def detectar(inicio: bytes) -> str | None:
    """Mime pelos magic bytes do começo do arquivo; ``None`` = não reconhecido."""
    b = inicio
    if b[:3] == b"ID3" or (len(b) > 1 and b[0] == 0xFF and (b[1] & 0xE0) == 0xE0):
        return "audio/mpeg"
    if b[:4] == b"OggS":
        return "audio/ogg"
    if b[:4] == b"fLaC":
        return "audio/flac"
    if b[:4] == b"RIFF" and b[8:12] == b"WAVE":
        return "audio/wav"
    if b[:4] == b"RIFF" and b[8:12] == b"WEBP":
        return "image/webp"
    if b[4:8] == b"ftyp":
        return "audio/mp4" if b[8:12] in (b"M4A ", b"M4B ") else "video/mp4"
    if b[:4] == b"\x1aE\xdf\xa3":
        return "video/webm"
    if b[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if b[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if b[:4] == b"GIF8":
        return "image/gif"
    return None


def _parece_texto(inicio: bytes) -> bool:
    cabeca = inicio.lstrip(b"\xef\xbb\xbf \t\r\n")[:64].lower()
    return cabeca.startswith((b"<", b"{", b"[")) or b"<html" in inicio[:200].lower()


def julgar(url: str, esperada: str | None, content_type: str, inicio: bytes) -> Formato:
    """Decide só com o que veio: Content-Type e os primeiros bytes."""
    tipo_http = (content_type or "").split(";")[0].strip().lower()
    mime = detectar(inicio)
    if mime:
        familia = mime.split("/")[0]
        if esperada and familia != esperada and not (
            mime == "video/mp4" and esperada == "audio"
        ):
            return Formato("recusado", mime, f"promete {esperada}, mas o arquivo é {mime}")
        return Formato("conferido", mime)
    # SVG é texto (começa com "<"): decide antes da regra de página.
    if tipo_http == "image/svg+xml" and b"<html" not in inicio[:200].lower():
        return Formato("conferido", "image/svg+xml")
    if tipo_http in ("text/html", "application/xhtml+xml") or _parece_texto(inicio):
        return Formato("recusado", tipo_http, "o link serve uma página (HTML/texto), não o arquivo")
    return Formato("nao_conferido", tipo_http, "Content-Type sem assinatura reconhecida")


async def conferir(
    url: str, *, esperada: str | None = None, prazo_s: float = 6.0, n_bytes: int = 512
) -> Formato:
    """Lê o começo do arquivo e julga. Erro de rede vira ``nao_conferido``."""
    esperada = esperada or familia_pela_url(url)
    try:
        return await asyncio.wait_for(_ler(url, esperada, n_bytes), timeout=prazo_s)
    except Exception as exc:  # noqa: BLE001 — conferir é extra: falhar não derruba a busca
        return Formato("nao_conferido", "", f"{type(exc).__name__}")


async def _ler(url: str, esperada: str | None, n_bytes: int) -> Formato:
    atual = url
    for _ in range(_MAX_REDIRECTS + 1):
        p = urlparse(atual)
        if p.scheme not in ("http", "https") or not p.hostname:
            return Formato("nao_conferido", "", "URL inválida")
        if await _host_is_private(p.hostname):
            return Formato("nao_conferido", "", "host privado bloqueado")
        cab = dict(headers_for(p.hostname))
        cab["Range"] = f"bytes=0-{n_bytes - 1}"
        async with httpx.AsyncClient(follow_redirects=False, timeout=6.0, headers=cab) as c:
            async with c.stream("GET", atual) as resp:
                if resp.status_code in (301, 302, 303, 307, 308):
                    destino = resp.headers.get("location")
                    if not destino:
                        return Formato("nao_conferido", "", "redirect sem Location")
                    atual = urljoin(atual, destino)
                    continue
                if resp.status_code >= 400:
                    return Formato("nao_conferido", "", f"HTTP {resp.status_code}")
                inicio = b""
                async for pedaco in resp.aiter_bytes():
                    inicio += pedaco
                    if len(inicio) >= n_bytes:
                        break
                return julgar(
                    url, esperada, resp.headers.get("content-type", ""), inicio[:n_bytes]
                )
    return Formato("nao_conferido", "", "redirects demais")
