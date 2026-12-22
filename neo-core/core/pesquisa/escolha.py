"""O que a pesquisa precisa para existir e o que cada profundidade significa.

docs/pesquisa-web-implementacao-plan.md §2.5. Há um motor só (GPT Researcher no
``neo-research``) e uma tool só (``web_pesquisa``). Sem o que o motor precisa, a
tool sai da paleta: oferecer o que só pode falhar é pior que não oferecer.

Tudo aqui é puro (lê só os ajustes e as settings), para ser testado sozinho, sem banco.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import datetime
from typing import Any, Iterable

#: Gravado em ``spec_json.motor``: é o que o reconcile reata (``job_reatavel``).
MOTOR = "gptr"
TOOL = "web_pesquisa"

PROFUNDIDADES = ("curta", "completa", "profunda")
RECORTES = ("geral", "noticias")
ESCOPOS = ("web", "fontes_cadastradas", "fontes_e_web")

#: Escopo da tool → modo do retriever (api/routes/pesquisa_interna.py).
MODO_DO_ESCOPO = {"web": "web", "fontes_cadastradas": "cadastro", "fontes_e_web": "cadastro_e_web"}

#: Nomes antigos (quick/standard/deep) que tarefas já gravadas na agenda mandam.
_PROFUNDIDADE_ANTIGA = {"quick": "curta", "standard": "completa", "deep": "profunda"}
#: A coluna `research_task.depth` e a aba Pesquisas usam os nomes antigos.
DEPTH_DA_PROFUNDIDADE = {"curta": "quick", "completa": "standard", "profunda": "deep"}


def _aj() -> Any:
    from shared.ajustes import ajustes

    return ajustes().pesquisa


def pesquisa_disponivel(aj: Any = None) -> bool:
    """O motor tem do que precisar: rotas internas ligadas, segredo e busca web."""
    from shared.config import get_settings

    aj = aj or _aj()
    s = get_settings()
    return bool(aj.internos and getattr(s, "neo_research_token", "") and getattr(s, "web_search_enabled", False))


def sem_pesquisa_indisponivel(tools: Iterable[Any]) -> list[Any]:
    """Tira a ``web_pesquisa`` da paleta quando ela não pode funcionar."""
    if pesquisa_disponivel():
        return list(tools)
    return [t for t in tools if getattr(t, "name", None) != TOOL]


def normalizar_profundidade(valor: Any) -> str:
    v = str(valor or "").strip().lower()
    v = _PROFUNDIDADE_ANTIGA.get(v, v)
    return v if v in PROFUNDIDADES else "curta"


def limites(profundidade: str, aj: Any = None) -> dict:
    """O que a profundidade significa, em números do ``neo.toml``."""
    aj = aj or _aj()
    p = normalizar_profundidade(profundidade)
    palavras = int(getattr(aj, f"palavras_{p}"))
    subconsultas = int(getattr(aj, f"subconsultas_{p}"))
    fontes = int(getattr(aj, f"fontes_{p}"))
    return {
        "prazo_s": int(getattr(aj, f"prazo_{p}_s")),
        "palavras": palavras,
        "subconsultas": subconsultas,
        "fontes_max": fontes,
        # Fontes por subconsulta que somam o teto SEM esgotá-lo antes da última: o
        # SDK busca também a pergunta original (subconsultas + 1 buscas). Com
        # teto ÷ subconsultas, o smoke fb40a145 esgotou as 30 fontes na 6ª busca e
        # "quando escolher cada um", a pergunta, não leu nada.
        "resultados_por_subconsulta": max(1, -(-fontes // (subconsultas + 1))),
        "tokens_max": int(getattr(aj, f"tokens_{p}")),
        "leitura_max_chars": int(getattr(aj, f"leitura_{p}")),
        "tokens_redacao": tokens_da_redacao(palavras),
    }


def tokens_da_redacao(palavras: int) -> int:
    """``max_tokens`` da chamada que redige: as palavras em português (~1,6 token
    cada), os links Markdown (~40% dos caracteres no E2E 438ff5dd) e folga. Nunca
    abaixo dos 12.000 que o GPT Researcher usa por padrão."""
    return max(12000, int(palavras * 3) + 3000)


def chave_do_tema(tema: str) -> str:
    """Tema comparável: sem acento, caixa e pontuação ("Kafka x RabbitMQ?" = "kafka x rabbitmq")."""
    t = unicodedata.normalize("NFKD", tema or "").encode("ascii", "ignore").decode().lower()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", t).split())


_ARTIGOS = {"a", "o", "as", "os", "um", "uma", "uns", "umas"}


def item_pontual(tema: str, aj: Any = None) -> str:
    """O item que o tema pede ("letra", "link"…) quando ele é de ACHAR, não de pesquisar.

    Vazio quando o tema é uma pergunta ou um assunto. Só a PRIMEIRA palavra do tema
    (sem artigo) conta: "letra completa da música X" é item; "a história da letra
    cursiva" não começa por ele... e "impacto dos vídeos" também não. Lista em
    ``[pesquisa].item_pontual`` do neo.toml.
    """
    aj = aj or _aj()
    palavras = [p for p in chave_do_tema(tema).split() if p not in _ARTIGOS]
    if not palavras:
        return ""
    tipos = {chave_do_tema(t) for t in getattr(aj, "item_pontual", [])}
    return palavras[0] if palavras[0] in tipos else ""


def agora_com_fuso(agora: datetime | None = None, fuso: str | None = None) -> str:
    """"01/12/2026 00:10 (America/Fortaleza, UTC-03:00)": o prompt precisa da hora E do fuso."""
    from core.scheduler.timing import get_tz
    from shared.config import get_settings

    tz = get_tz(fuso or getattr(get_settings(), "scheduler_timezone", None))
    momento = (agora or datetime.now(tz)).astimezone(tz)
    desvio = momento.strftime("%z")
    return f"{momento.strftime('%d/%m/%Y %H:%M')} ({tz.key}, UTC{desvio[:3]}:{desvio[3:]})"
