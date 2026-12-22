"""Persistência, autorização e publicação transacional da composição.

A conversa é do cérebro (docs/composicao-como-tool-do-cerebro-plan.md): as tools
composicao_* entram por ``ToolFlow``. Aqui ficam o banco, a execução presa à versão
vigente e a publicação com recibo. A confirmação por regex saiu na F3.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from hashlib import sha256
from time import perf_counter
from uuid import UUID, uuid4

from sqlalchemy import select

from core.files.store import FileStoreError, safe_name
from db.models import (
    CompositionVersionMeta, ConversationMessage, ConversationSession, ImageComposition, StoredFile,
)

from .collect import PublicSources, load_catalog_asset
from .contract import Contract
from .pipeline import Output, execute
from .png import CompositionError, slots
from .publication import publication_scope, verified_entry


def image_result(row, entry=None):
    return {
        **(row.result or {}),
        "operation_id": str(row.id),
        "version": row.version,
        "reference_id": row.contract.get("reference_id"),
        "versao_de": row.contract.get("reference_id") if row.contract.get("replace_reference") else None,
        "file_id": str(entry.id) if entry else None,
        "name": entry.name if entry else None,
        "size_bytes": entry.size_bytes if entry else None,
    }


class CompositionService:
    def __init__(self, db, store, cfg):
        self.db = db
        self.store = store
        self.cfg = cfg

    async def _lock_session(self, tx, sid, user_id):
        stmt = (
            select(ConversationSession.id)
            .where(ConversationSession.id == sid, ConversationSession.user_id == user_id)
            .with_for_update()
        )
        if (await tx.execute(stmt)).scalar_one_or_none() is None:
            raise CompositionError("session_not_owned")

    async def _latest(self, tx, sid, user_id, *conditions):
        stmt = (
            select(ImageComposition)
            .where(ImageComposition.session_id == sid, ImageComposition.user_id == user_id, *conditions)
            .order_by(ImageComposition.version.desc()).limit(1)
        )
        return (await tx.execute(stmt)).scalar_one_or_none()

    async def _user_message(self, tx, sid, user_id, message_id):
        msg = await tx.get(ConversationMessage, message_id)
        if not msg or (msg.session_id, msg.user_id, msg.role) != (sid, user_id, "user"):
            raise CompositionError("invalid_turn")
        return msg

    async def reference(self, sid, user_id, explicit: UUID | None = None):
        """Lê a linhagem de composições desta conversa sem busca semântica."""
        conditions = (ImageComposition.file_id.is_not(None),)
        if explicit:
            conditions += (ImageComposition.file_id == explicit,)
        async with self.db.get_session() as tx:
            row = await self._latest(tx, sid, user_id, *conditions)
            if row and await self._available_file(tx, row):
                return row
        return None

    async def _available_file(self, tx, row):
        entry = await tx.get(StoredFile, row.file_id) if row.file_id else None
        if verified_entry(row, entry) and await self.store.blob_matches(entry.sha256):
            return entry
        return None

    async def _execute(self, row) -> Output:
        contract = Contract.model_validate(row.contract)
        allowed = {UUID(fid) for fid in row.attachment_ids}
        async with PublicSources(self.cfg) as public:
            async def acquire(item, source):
                if source.file_id:
                    return await load_catalog_asset(
                        self.store, row.user_id, item, source, self.cfg, allowed_files=allowed
                    )
                return await public.asset(item, source)

            output = await execute(contract, self.cfg, acquire, operation_id=row.id, version=row.version)
            return Output({**output.result, "http_requests": public.requests}, output.data)

    async def _publish(self, snapshot, lease, output: Output):
        start = perf_counter()
        async with self.db.get_session() as tx:
            await self._lock_session(tx, snapshot.session_id, snapshot.user_id)
            row = await self._latest(tx, snapshot.session_id, snapshot.user_id)
            if row is None or row.id != snapshot.id or row.lease_id != lease:
                return {"state": "blocked", "reason": "superseded"}
            if row.result is not None:
                entry = await self._available_file(tx, row)
                if row.file_id and not entry:
                    return {"state": "blocked", "reason": "published_file_unavailable"}
                return image_result(row, entry)
            if not row.lease_until or row.lease_until <= datetime.utcnow():
                return {"state": "blocked", "reason": "lease_expired"}
            result = dict(output.result)
            entry = None
            if output.data is not None:
                if not permitted_bytes(row, output):
                    raise CompositionError("publication_mismatch")
                receipt = result["receipt"]
                entry = await self.store.ingest_bytes(
                    output.data, name=row.name, mime="image/png", origin="workbench", retention="perm",
                    user_id=row.user_id, session_id=row.session_id,
                    source={"composition_id": str(row.id), "version": row.version},
                    db_session=tx,
                )
                if entry.sha256 != receipt["sha256"] or not await self.store.blob_matches(entry.sha256):
                    raise CompositionError("publication_mismatch")
                row.file_id = entry.id
            elif result.get("state") == "complete":
                raise CompositionError("publication_mismatch")
            result["publish_ms"] = round((perf_counter() - start) * 1000, 1)
            row.state = result["state"]
            row.result = result
            row.lease_until = None
            await tx.commit()
            return image_result(row, entry)


def retry_contract(contract: Contract, result: dict, *, allow_partial: bool) -> Contract:
    """Nova tentativa de uma versão terminada (fai_20261130_emrm): o item que entrou
    fica preso à fonte que venceu; o que faltou começa na primeira fonte ainda não
    tentada. Esgotada a cadeia, volta ao começo: 429 e prazo passam com o tempo."""
    receipt = result.get("receipt") or {}
    won = {placement["item_id"]: placement.get("url") for placement in receipt.get("placements", [])}
    tried = {key: len(codes) for key, codes in (result.get("failures") or {}).items()}
    items = []
    for item in contract.items:
        sources = list(item.sources)
        if item.id in won:
            pinned = [s for s in sources if s.media and s.media.url == won[item.id]]
            sources = pinned or sources
        else:
            sources = sources[tried.get(item.id, 0):] or sources
        items.append({**item.model_dump(mode="json"), "sources": [s.model_dump(mode="json") for s in sources]})
    return Contract.model_validate({
        **contract.model_dump(mode="json"), "items": items,
        "allow_partial": allow_partial or contract.allow_partial,
    })


class ToolFlow:
    """O lado do banco das tools composicao_* (docs/composicao-como-tool-do-cerebro-plan.md §4).

    O estado vem do banco, nunca da memória do modelo: a versão vigente é a mais
    recente que não foi substituída, e ``montar`` só executa ela.
    """

    def __init__(self, service: CompositionService):
        self.service = service

    @property
    def db(self):
        return self.service.db

    async def current(self, sid, user_id, operation_id: UUID | None = None):
        async with self.db.get_session() as tx:
            row = await tx.get(ImageComposition, operation_id) if operation_id else None
            if row is None or row.session_id != sid or row.user_id != user_id:
                # Id que não existe nesta conversa vale como omitido: o modelo copia o
                # UUID e troca caracteres (session-dda50480, "de6b…" por "6de8…").
                row = await self.service._latest(tx, sid, user_id, ImageComposition.state != "superseded")
            meta = await tx.get(CompositionVersionMeta, row.id) if row else None
            return row, dict(meta.meta) if meta else {}

    async def create_version(
        self, sid, user_id, turn_id, *, contract: Contract, name: str, meta: dict, attachment_ids=(),
    ) -> ImageComposition:
        cfg = self.service.cfg
        if not cfg.accepts_new(user_id):
            raise CompositionError("composition_disabled")
        # Foto que já está no catálogo não custa busca nem download: o teto é outro.
        so_arquivos = all(item.sources and item.sources[0].file_id for item in contract.items)
        if len(contract.items) > (cfg.arquivos_max if so_arquivos else cfg.max_items):
            raise CompositionError("too_many_items")
        slots(contract, max_pixels=cfg.max_pixels)
        if contract.reference_id:
            ref = await self.service.reference(sid, user_id, contract.reference_id)
            if ref is None or ref.result["receipt"]["sha256"] != contract.reference_sha256:
                raise CompositionError("reference_unavailable")
        name = safe_name(name or "composicao.png")
        if not name.lower().endswith(".png"):
            name = name[:251] + ".png"
        async with self.db.get_session() as tx:
            await self.service._lock_session(tx, sid, user_id)
            await self.service._user_message(tx, sid, user_id, turn_id)
            latest = await self.service._latest(tx, sid, user_id)
            if latest and latest.state == "running" and latest.lease_until and latest.lease_until > datetime.utcnow():
                raise CompositionError("running")
            if latest and (latest.state == "pending" or (latest.state == "partial" and not latest.file_id)):
                latest.state = "superseded"
                latest.lease_id = latest.lease_until = None
            row = ImageComposition(
                id=uuid4(), session_id=sid, user_id=user_id, version=latest.version + 1 if latest else 1,
                name=name, contract=contract.model_dump(mode="json"),
                attachment_ids=[str(fid) for fid in attachment_ids],
            )
            tx.add(row)
            await tx.flush()
            tx.add(CompositionVersionMeta(id=row.id, meta={**meta, "turno": str(turn_id)}))
            await tx.commit()
            return row

    async def mount(
        self, sid, user_id, turn_id, operation_id: UUID | None = None, *, allow_partial=False, retry=False,
    ) -> dict:
        """Executa a versão vigente. Recusa em código o que a aprovação proíbe."""
        service = self.service
        async with self.db.get_session() as tx:
            await service._lock_session(tx, sid, user_id)
            msg = await service._user_message(tx, sid, user_id, turn_id)
            row = await service._latest(tx, sid, user_id, ImageComposition.state != "superseded")
            if operation_id and (row is None or row.id != operation_id):
                asked = await tx.get(ImageComposition, operation_id)
                if asked is not None and asked.session_id == sid and asked.user_id == user_id:
                    return {"state": "blocked", "reason": "superseded", "operation_id": str(asked.id),
                            "current": str(row.id) if row else None}
                # Id que não é desta conversa (copiado errado) vale como omitido.
            if row is None:
                return {"state": "blocked", "reason": "operation_not_found"}
            meta_row = await tx.get(CompositionVersionMeta, row.id)
            meta = dict(meta_row.meta) if meta_row else {}
            if meta.get("pendentes"):
                return {"state": "blocked", "reason": "pending_items", "operation_id": str(row.id),
                        "pendentes": meta["pendentes"]}
            if meta.get("aguardar_aprovacao") and meta.get("turno") == str(turn_id):
                return {"state": "blocked", "reason": "awaiting_approval", "operation_id": str(row.id)}
            now = datetime.utcnow()
            if row.lease_until and row.lease_until > now:
                return {"state": "running", "operation_id": str(row.id)}
            if row.result is not None:
                finished = Contract.model_validate(row.contract)
                missing = bool(row.result.get("missing"))
                if not ((retry and missing) or (allow_partial and missing and not row.file_id)):
                    entry = await service._available_file(tx, row)
                    if row.file_id and not entry:
                        return {"state": "blocked", "reason": "published_file_unavailable"}
                    return image_result(row, entry)
                # Versão nova a partir da terminada: preserva os verificados e tenta
                # fontes novas só para os faltantes, com a parcialidade autorizada agora.
                contract = retry_contract(finished, row.result, allow_partial=allow_partial)
                if row.state == "partial" and not row.file_id:
                    row.state = "superseded"
                newest = await service._latest(tx, sid, user_id)
                retry_row = ImageComposition(
                    id=uuid4(), session_id=sid, user_id=user_id, version=newest.version + 1, name=row.name,
                    contract=contract.model_dump(mode="json"), attachment_ids=list(row.attachment_ids),
                )
                tx.add(retry_row)
                await tx.flush()
                tx.add(CompositionVersionMeta(id=retry_row.id, meta={
                    **meta, "turno": str(turn_id), "aguardar_aprovacao": False, "retomada_de": str(row.id),
                }))
                row = retry_row
            row.approved_by = msg.id
            lease = uuid4()
            row.lease_id = lease
            row.lease_until = now + timedelta(seconds=2 * service.cfg.collection_seconds + service.cfg.attempt_seconds)
            row.state = "running"
            await tx.commit()
        try:
            with publication_scope(row.id):
                output = await service._execute(row)
                return await service._publish(row, lease, output)
        except (CompositionError, FileStoreError) as exc:
            return await service._publish(row, lease, Output({"state": "blocked", "reason": exc.code}, None))


def permitted_bytes(row, output: Output) -> bool:
    """Confere a saída do executor de confiança imediatamente antes da ingestão."""
    if output.data is None:
        return False
    result = output.result
    receipt = result.get("receipt") or {}
    if (
        receipt.get("operation_id") != str(row.id) or receipt.get("version") != row.version
        or receipt.get("sha256") != sha256(output.data).hexdigest()
    ):
        return False
    contract = Contract.model_validate(row.contract)
    from .png import Receipt

    parsed = Receipt.model_validate(receipt)
    expected = {item.id for item in contract.items}
    ids = [placement.item_id for placement in parsed.placements]
    if not ids or not set(ids) <= expected or len(set(ids)) != len(ids):
        return False
    if result.get("state") == "complete":
        return set(ids) == expected
    return bool(contract.allow_partial and result.get("state") == "partial" and set(ids) < expected)
