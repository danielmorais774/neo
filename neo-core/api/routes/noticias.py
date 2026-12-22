"""Lista de faixas do resumo de notícias, para o player do desktop (docs/noticias-plan.md §15.6).

``GET /api/v1/noticias/faixas[?categorias=politica,ia]``: o CÓDIGO escolhe qual
resumo toca (a edição mais nova dentro de ``idade_max_horas``; com categorias, a
linha mais nova de cada uma) e devolve as faixas cujo arquivo ainda existe. O
modelo nunca vê file_id: quem chama é o Rust do desktop, que baixa cada faixa por
``/api/v1/files/{id}/download`` com o mesmo header de dono.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from api.auth import Principal, owner_of, require_owner

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/noticias", tags=["noticias"])


def _deps() -> tuple[Any, Any, Any]:
    """(db, registry, store) já montados no bootstrap das rotas de cadastro e de arquivos."""
    from api.routes import datasets as ds_routes
    from api.routes import files as files_routes

    return ds_routes._db, ds_routes._require_registry(), files_routes._require_store()


@router.get("/faixas")
async def faixas(
    request: Request,
    categorias: str | None = Query(None, description="lista separada por vírgula"),
    user_id: str | None = Query(None),
    principal: Principal = Depends(require_owner),
) -> dict[str, Any]:
    from core.noticias.cadastros import CATEGORIAS, Cadastros, quando
    from core.noticias.dono import resolver_dono
    from shared.ajustes import ajustes

    pedidas = {c.strip().lower() for c in (categorias or "").split(",") if c.strip()}
    invalidas = sorted(pedidas - set(CATEGORIAS))
    if invalidas:
        raise HTTPException(400, f"categoria desconhecida: {', '.join(invalidas)} "
                                 f"(use {', '.join(CATEGORIAS)})")
    db, registry, store = _deps()
    dono = owner_of(principal, user_id, request=request) or await resolver_dono(db)
    horas = ajustes().noticias.idade_max_horas
    agora = datetime.now(timezone.utc)
    desde = agora - timedelta(hours=horas)
    cad = Cadastros(db=db, registry=registry, user_id=dono)

    if pedidas:
        linhas = [await cad.ultimo_resumo(c, desde=desde) for c in CATEGORIAS if c in pedidas]
    else:
        linhas = [await cad.ultimo_resumo("edicao", desde=desde)]
    linhas = [l for l in linhas if l]
    if not linhas:
        raise HTTPException(404, f"nenhum resumo guardado nas últimas {horas:g} h")

    lista = [x for l in linhas for x in (l.get("faixas") or []) if isinstance(x, dict)]
    if not lista:
        raise HTTPException(404, "o resumo guardado não tem faixas (sem áudio, ou gerado antes delas)")

    saida: list[dict[str, Any]] = []
    expiradas = 0
    for x in lista:
        entry = await store.get(x.get("file_id") or "")
        if entry is None or entry.status != "available":
            expiradas += 1
            continue
        saida.append({
            "ordem": len(saida) + 1,
            "categoria": x.get("categoria") or "",
            "titulo": x.get("titulo") or "",
            "file_id": str(entry.id),
            "segundos": x.get("segundos"),
            "nome": entry.name,
        })
    if not saida:
        raise HTTPException(404, f"as {expiradas} faixas do resumo guardado já expiraram")

    gerados = [quando(l.get("gerado_em")) for l in linhas]
    gerado = min((g for g in gerados if g), default=None)
    return {"gerado_em": gerado.isoformat() if gerado else None, "faixas": saida,
            "expiradas": expiradas}
