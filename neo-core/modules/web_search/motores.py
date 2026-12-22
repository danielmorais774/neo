"""Registro de motores por categoria do ``web_search`` (F9, §2.7 do plano).

O par **conteúdo × natureza** é decidido no código: a natureza é a tool
(``web_search`` = descoberta), o conteúdo é a categoria. Aqui fica a ordem dos
backends habilitados por categoria e o par que vai para o diário, para que
ninguém precise adivinhar por que uma busca de música não passou pelo ``ddgs``.
"""

from __future__ import annotations

#: Categorias de mídia: o resultado ganha miniatura/duração/autor e o formato
#: dos links que apontam para arquivo é conferido em código.
MIDIA = ("images", "videos", "music")

#: Família de arquivo que cada categoria de mídia espera.
FAMILIA = {"images": "image", "videos": "video", "music": "audio"}

#: Período que a ``recency`` cobre de verdade, dito no resultado. ``month`` do
#: SearXNG é janela móvel de 30 dias: no dia 1º, "neste mês" fica fora dela.
PERIODO = {
    "day": "últimas 24 h",
    "week": "últimos 7 dias",
    "month": "últimos 30 dias (janela móvel, não o mês do calendário)",
    "any": "sem filtro de data",
}

_CAMPO_ORDEM = {
    "news": "ordem_noticias",
    "images": "ordem_imagens",
    "videos": "ordem_videos",
    "music": "ordem_musica",
}


def ordem_da_categoria(categoria: str) -> tuple[str, ...]:
    """Nomes dos backends na ordem configurada; vazio = a ordem geral do .env."""
    campo = _CAMPO_ORDEM.get(categoria)
    if not campo:
        return ()
    try:
        from shared.ajustes import ajustes

        return tuple(getattr(ajustes().web, campo))
    except Exception:  # noqa: BLE001 — ajuste ilegível: a ordem geral
        return ()


def par_conteudo_natureza(tool: str, categoria: str) -> str:
    """``conteudo×natureza`` para o diário (``imagem×descoberta``)."""
    natureza = {"web_search": "descoberta", "web_fetch": "extração"}.get(tool, tool)
    conteudo = {
        "images": "imagem", "videos": "vídeo", "music": "música",
        "news": "notícia", "science": "ciência", "general": "página",
    }.get(categoria, categoria)
    return f"{conteudo}×{natureza}"
