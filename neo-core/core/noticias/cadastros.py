"""Acesso aos dois cadastros das notícias (`fontes_noticias`, `resumos_noticias`).

docs/noticias-plan.md §9.2. Tudo passa pelo `DatasetService` — o mesmo caminho do
painel e das tools `data_*` —, então toda escrita volta CONFERIDA do banco.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from core.datasets.service import DatasetService

logger = logging.getLogger(__name__)

FONTES = "fontes_noticias"
RESUMOS = "resumos_noticias"
CATEGORIAS = ("tecnologia", "ia", "politica")
_ACTOR = "noticias"


def quando(valor: Any) -> datetime | None:
    """`data_hora` serializada (ISO) → datetime aware em UTC."""
    if not valor:
        return None
    if isinstance(valor, datetime):
        d = valor
    else:
        try:
            d = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
        except ValueError:
            return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


class Cadastros:
    def __init__(self, *, db: Any, registry: Any, user_id: uuid.UUID) -> None:
        self._registry = registry
        self._service = DatasetService(db=db, registry=registry)
        self._uid = user_id

    async def _ds(self, slug: str) -> Any:
        ds = await self._registry.get(slug, user_id=self._uid)
        if ds is None:
            raise RuntimeError(f"cadastro {slug} não existe — instale a skill noticias")
        return ds

    async def fontes_devidas(
        self, categorias: list[str], *, forcar: bool, agora: datetime
    ) -> list[dict]:
        ds = await self._ds(FONTES)
        r = await self._service.list_rows(
            ds, user_id=self._uid,
            filtro={"ativa": True, "categoria": {"op": "em", "valor": list(categorias)}},
            limite=200,
        )
        devidas = []
        for f in r["linhas"]:
            ultima = quando(f.get("ultima_analise"))
            intervalo = timedelta(hours=int(f.get("intervalo_horas") or 20))
            if forcar or ultima is None or agora - ultima >= intervalo:
                devidas.append(f)
        return devidas

    async def marcar_fonte(self, fonte_id: str, campos: dict) -> None:
        ds = await self._ds(FONTES)
        r = await self._service.update_row(
            ds, user_id=self._uid, row_id=uuid.UUID(str(fonte_id)), campos=campos, actor=_ACTOR,
        )
        if not r.get("ok"):
            raise RuntimeError(f"fonte {fonte_id} não foi atualizada")

    async def gravar_resumo(self, campos: dict) -> str:
        ds = await self._ds(RESUMOS)
        r = await self._service.create_row(ds, user_id=self._uid, campos=campos, actor=_ACTOR)
        if not r.get("ok"):
            raise RuntimeError("o resumo não foi gravado (sem conferido)")
        return str(r["id"])

    async def ultimo_resumo(self, categoria: str, *, desde: datetime) -> dict | None:
        ds = await self._ds(RESUMOS)
        r = await self._service.list_rows(
            ds, user_id=self._uid,
            filtro={"categoria": categoria, "gerado_em": {"op": "gte", "valor": desde.isoformat()}},
            ordem="gerado_em desc", limite=1,
        )
        return r["linhas"][0] if r["linhas"] else None

    async def resumos_da_execucao(self, execucao: str) -> list[dict]:
        ds = await self._ds(RESUMOS)
        r = await self._service.list_rows(
            ds, user_id=self._uid, filtro={"execucao": execucao}, limite=10,
        )
        return r["linhas"]
