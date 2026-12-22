"""Escada de vias de acesso a uma matéria, com detector de completude e memória por host.

docs/noticias-plan.md §7. Quem decide a via é o CÓDIGO: a memória lembra, por
host, a via que já deu matéria completa, e essa via é a primeira tentativa da
próxima vez. Duas falhas seguidas nela sobem a escada inteira de novo, e a cada
`retestar_direto_dias` o acesso direto (o mais barato) é tentado primeiro.

O que foi medido da VPS em 21/11 (§1): Folha, Estadão, Valor e Gazeta abrem
inteiras pelo `direto` (o paywall é JS por cima do HTML); o JOTA abre pelo
extrator estruturado do `fetch_readable`; Wayback dá 429 e archive.ph não
responde (por isso `desligadas`); removepaywall.com é só uma casca dos dois.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Literal
from urllib.parse import urlparse

import httpx

from modules.web_search.fetch import FetchedPage, FetchError, fetch_readable

logger = logging.getLogger(__name__)

VIAS = ("direto", "jina", "wayback", "archive")
SO_MANCHETE = "so_manchete"
_MAX_CHARS = 60_000
_TENTATIVAS_GUARDADAS = 10

#: Frases que INTERROMPEM a matéria: valem em qualquer ponto do texto. Medido na
#: VPS em 22/11: o jina do Nexo traz o lead, "Para continuar lendo, torne-se um
#: assinante" na palavra 239 e depois 530 palavras de rodapé — olhando só o fim,
#: o detector dava "completo".
_PAYWALL_FORTE = re.compile(
    r"(para continuar lendo|torne-se (um |uma )?assinante|assine para (ler|continuar)|"
    r"fa[cç]a login para continuar|subscribe to (continue|read)|"
    r"this (article|story) is for subscribers)",
    re.I,
)
#: Frases de MENU e chamada: aparecem soltas pela página (o jina da Folha tem 6
#: "exclusivo para assinantes"/"já é assinante" com a matéria INTEIRA). Só contam
#: no fim do texto. "Assine" sozinho nunca conta (43 vezes no menu da Folha).
_PAYWALL_FRACO = re.compile(
    r"(exclusivo para assinantes|conte[uú]do exclusivo|j[aá] [eé] assinante)", re.I
)


@dataclass
class Veredito:
    status: Literal["completo", "parcial", "falhou"]
    motivo: str
    palavras: int


@dataclass
class Leitura:
    url: str
    via: str
    veredito: Veredito
    pagina: FetchedPage | None
    tentativas: list[dict] = field(default_factory=list)


def _aj() -> Any:
    from shared.ajustes import ajustes

    return ajustes().web.vias


def julgar(r: FetchedPage | FetchError, aj: Any) -> Veredito:
    """Completo, parcial ou falhou — e por quê. Puro: sem rede, sem LLM."""
    if isinstance(r, FetchError):
        return Veredito("falhou", f"{r.error}: {r.message[:120]}", 0)
    texto = r.text or ""
    n = len(texto.split())
    if n < aj.min_palavras_falha:
        return Veredito("falhou", f"texto curto demais ({n} palavras)", n)
    achou = _PAYWALL_FORTE.search(texto) or _PAYWALL_FRACO.search(texto[-aj.cauda_chars:])
    if achou:
        antes = len(texto[: achou.start()].split()) if _PAYWALL_FORTE.search(texto) else n
        return Veredito("parcial", f"paywall: {achou.group(0).lower()} (palavra {antes})", n)
    declaradas = getattr(r, "palavras_declaradas", None)
    if declaradas and n < aj.razao_declarada * declaradas:
        return Veredito("parcial", f"{n} de {declaradas} palavras declaradas", n)
    if n < aj.min_palavras_artigo:
        return Veredito("parcial", f"curto para matéria ({n} palavras)", n)
    return Veredito("completo", "", n)


# ── as vias ────────────────────────────────────────────────────────────────

_CABECALHO_JINA = re.compile(r"^(Title|URL Source|Markdown Content|Published Time|Warning):\s*(.*)$")


def _limpar_jina(bruto: str) -> tuple[str, str]:
    """(título, texto) do que o jina devolve, sem marcação de link/imagem nem URL solta."""
    titulo = ""
    linhas: list[str] = []
    for linha in bruto.splitlines():
        m = _CABECALHO_JINA.match(linha.strip())
        if m:
            if m.group(1) == "Title" and not titulo:
                titulo = m.group(2).strip()
            continue
        linhas.append(linha)
    texto = "\n".join(linhas)
    texto = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", texto)
    texto = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", texto)
    texto = re.sub(r"https?://\S+", " ", texto)
    texto = re.sub(r"[ \t]+", " ", texto)
    texto = re.sub(r"\n{3,}", "\n\n", texto).strip()
    return titulo, texto


async def _via_jina(url: str, aj: Any) -> FetchedPage | FetchError:
    try:
        async with httpx.AsyncClient(timeout=aj.jina_timeout_s, follow_redirects=True) as c:
            r = await c.get(
                f"https://r.jina.ai/{url}",
                headers={"X-Return-Format": "text", "Accept": "text/plain"},
            )
    except httpx.TimeoutException as e:
        return FetchError("transient", f"jina: tempo esgotado ({e})")
    except httpx.HTTPError as e:
        return FetchError("fetch_failed", f"jina: {e}")
    corpo = r.text or ""
    if r.status_code != 200 or corpo.lstrip().startswith('{"data":null'):
        return FetchError("fetch_failed", f"jina HTTP {r.status_code}: {corpo[:160]}")
    titulo, texto = _limpar_jina(corpo)
    return FetchedPage(
        title=titulo, text=texto[:_MAX_CHARS], truncated=len(texto) > _MAX_CHARS, url=url
    )


async def _executar(via: str, url: str, aj: Any) -> FetchedPage | FetchError:
    if via == "direto":
        return await fetch_readable(url, max_chars=_MAX_CHARS)
    if via == "jina":
        return await _via_jina(url, aj)
    if via == "wayback":
        return await fetch_readable(f"https://web.archive.org/web/2id_/{url}", max_chars=_MAX_CHARS)
    if via == "archive":
        return await fetch_readable(f"https://archive.ph/newest/{url}", max_chars=_MAX_CHARS)
    return FetchError("fetch_failed", f"via desconhecida: {via}")


# ── memória por host ───────────────────────────────────────────────────────


class MemoriaDeVias:
    """A via que funcionou em cada host (tabela ``web_via_host``). Nunca levanta."""

    def __init__(self, db: Any) -> None:
        self._db = db

    async def ler(self, host: str) -> dict | None:
        from sqlalchemy import text

        try:
            async with self._db.get_session() as s:
                row = (
                    await s.execute(text("SELECT * FROM web_via_host WHERE host = :h"), {"h": host})
                ).mappings().first()
            return dict(row) if row else None
        except Exception as exc:  # noqa: BLE001 — memória é otimização
            logger.warning("[vias] memória ilegível para %s: %s", host, exc)
            return None

    async def gravar(
        self, host: str, *, via: str, veredito: str, palavras: int,
        tentativa: dict, direto_testado: bool,
    ) -> None:
        from sqlalchemy import text

        try:
            atual = await self.ler(host)
            agora = datetime.utcnow()
            tentativas = list((atual or {}).get("tentativas") or [])
            tentativas.append({**tentativa, "quando": agora.isoformat(timespec="seconds")})
            tentativas = tentativas[-_TENTATIVAS_GUARDADAS:]
            if veredito == "completo":
                via_gravada, falhas = via, 0
            elif atual is not None:
                via_gravada = atual["via"]
                falhas = int(atual.get("falhas_seguidas") or 0) + (1 if via == atual["via"] else 0)
            else:
                via_gravada, falhas = via, 0
            direto_em = agora if direto_testado else (atual or {}).get("direto_testado_em")
            async with self._db.get_session() as s:
                await s.execute(
                    text(
                        "INSERT INTO web_via_host (host, via, veredito, palavras, verificado_em, "
                        "direto_testado_em, falhas_seguidas, tentativas) VALUES "
                        "(:host, :via, :veredito, :palavras, :agora, :direto_em, :falhas, "
                        "CAST(:tentativas AS JSONB)) "
                        "ON CONFLICT (host) DO UPDATE SET via = EXCLUDED.via, "
                        "veredito = EXCLUDED.veredito, palavras = EXCLUDED.palavras, "
                        "verificado_em = EXCLUDED.verificado_em, "
                        "direto_testado_em = EXCLUDED.direto_testado_em, "
                        "falhas_seguidas = EXCLUDED.falhas_seguidas, tentativas = EXCLUDED.tentativas"
                    ),
                    {
                        "host": host, "via": via_gravada, "veredito": veredito,
                        "palavras": int(palavras), "agora": agora, "direto_em": direto_em,
                        "falhas": falhas, "tentativas": json.dumps(tentativas, ensure_ascii=False),
                    },
                )
                await s.commit()
        except Exception as exc:  # noqa: BLE001
            logger.warning("[vias] não gravou a memória de %s: %s", host, exc)


# ── a escada ───────────────────────────────────────────────────────────────


def _ordem(lembrado: dict | None, aj: Any, agora: datetime) -> list[str]:
    ordem: list[str] = []
    if lembrado:
        via = lembrado.get("via")
        testado = lembrado.get("direto_testado_em")
        if via != "direto" and (
            testado is None or agora - testado > timedelta(days=aj.retestar_direto_dias)
        ):
            ordem.append("direto")
        if int(lembrado.get("falhas_seguidas") or 0) < aj.reaprender_apos_falhas and via:
            ordem.append(via)
    ordem += list(aj.ordem)
    vistas: list[str] = []
    for v in ordem:
        if v in VIAS and v not in vistas and v not in aj.desligadas:
            vistas.append(v)
    return vistas


async def ler_artigo(
    url: str, *, override: str | None = None, memoria: MemoriaDeVias | None = None, aj: Any = None,
) -> Leitura:
    """Lê a matéria pela melhor via. Nunca levanta."""
    aj = aj or _aj()
    host = (urlparse(url).hostname or "").lower()
    if override == SO_MANCHETE:
        return Leitura(url, SO_MANCHETE, Veredito("parcial", "fonte marcada só manchete", 0), None)
    if override in VIAS:
        ordem = [override]
    else:
        lembrado = await memoria.ler(host) if memoria is not None and host else None
        ordem = _ordem(lembrado, aj, datetime.utcnow())

    tentativas: list[dict] = []
    resultados: list[tuple[str, Veredito, FetchedPage | None]] = []
    for via in ordem:
        try:
            r = await _executar(via, url, aj)
        except Exception as exc:  # noqa: BLE001 — uma via quebrada não para a escada
            r = FetchError("fetch_failed", f"{type(exc).__name__}: {exc}")
        v = julgar(r, aj)
        tentativas.append({"via": via, "status": v.status, "motivo": v.motivo, "palavras": v.palavras})
        resultados.append((via, v, r if isinstance(r, FetchedPage) else None))
        if v.status == "completo":
            break

    completos = [x for x in resultados if x[1].status == "completo"]
    parciais = sorted((x for x in resultados if x[1].status == "parcial"), key=lambda x: -x[1].palavras)
    if completos:
        via, v, pagina = completos[0]
    elif parciais:
        via, v, pagina = parciais[0]
    elif resultados:
        via = resultados[-1][0]
        motivos = "; ".join(f"{t['via']}: {t['motivo']}" for t in tentativas)
        v, pagina = Veredito("falhou", motivos[:400], 0), None
    else:
        via, v, pagina = "", Veredito("falhou", "nenhuma via ligada", 0), None

    if memoria is not None and host and override not in VIAS and tentativas:
        await memoria.gravar(
            host, via=via, veredito=v.status, palavras=v.palavras,
            tentativa={"escolhida": via, "status": v.status, "passos": tentativas},
            direto_testado="direto" in ordem[: len(tentativas)],
        )
    return Leitura(url, via, v, pagina, tentativas)
