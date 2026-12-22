"""Contrato, aquisição, recibo e publicação do fluxo de composição.

Desde a F3 (docs/composicao-como-tool-do-cerebro-plan.md) a versão nasce e é montada
pelas tools composicao_*, ou seja, por ``ToolFlow``. Estes testes cobrem as garantias
que ficaram: transação, recibo, versão substituída, bytes adulterados, portão do blob,
versão travada que não publica e marcadores presos ao recibo.
"""
from __future__ import annotations

import io
import json
from hashlib import sha256
from uuid import uuid4

import httpx
import pytest
from PIL import Image, ImageDraw
from sqlalchemy import DateTime, create_engine, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session
from sqlalchemy.sql.sqltypes import NullType

from core.composition import collect as sources
from core.composition.contract import Contract, Item, Layout, RosterEntry, Source, select_all
from core.composition.pipeline import Output, execute
from core.composition.png import CompositionError, Receipt, decode_asset, encode, validate
from core.composition.reply import outcome_reply
from core.composition.service import CompositionService, ToolFlow, permitted_bytes
from core.files.store import FileStore
from db.models import (
    CompositionVersionMeta, ConversationMessage, ConversationSession, ImageComposition, StoredFile,
)
from shared.ajustes import Composicao
from test_composition_replay import CASE

CFG = Composicao(enabled=True, attempt_seconds=1, collection_seconds=5)


def make_asset(color, *, png_level=6, fmt="PNG"):
    image = Image.new("RGB", (20, 16), "white")
    ImageDraw.Draw(image).rectangle((2, 2, 18, 14), fill=color)
    buffer = io.BytesIO()
    image.save(buffer, format=fmt, compress_level=png_level)
    return buffer.getvalue()


def media(data):
    return decode_asset(data, source="original", url="file:example", max_bytes=1_000_000, max_pixels=10_000)


def example(*, allow_partial=False):
    items = tuple(Item(
        id=entity, name=entity, sources=(
            Source(record_url=f"https://example.org/{entity}"),
            Source(record_url=f"https://example.net/{entity}"),
        ),
    ) for entity in CASE["approved"])
    return Contract(items=items, layout=Layout(width=300, height=100, columns=3), allow_partial=allow_partial)


@pytest.mark.asyncio
@pytest.mark.parametrize("allow_partial", [False, True])
async def test_incident_fallback_only_for_failed_items(allow_partial):
    async def acquire(item, source):
        calls.append((item.id, source.record_url))
        if not CASE["thumbnail_responses"][item.id]["thumbnail"]:
            raise CompositionError("missing_thumbnail")
        return media(make_asset("green"))

    calls = []
    output = await execute(example(allow_partial=allow_partial), CFG, acquire, operation_id="test", version=1)
    assert output.result["state"] == "partial"
    assert output.result["present"] == ["fluminense"]
    assert output.result["missing"] == ["urawa", "sundowns"]
    assert output.result["attempts"] == 5
    assert [item_id for item_id, _ in calls].count("fluminense") == 1
    assert [item_id for item_id, _ in calls].count("urawa") == 2
    assert [item_id for item_id, _ in calls].count("sundowns") == 2
    assert (output.data is not None) == allow_partial
    assert output.result["receipt"]["placements"][0]["item_id"] == "fluminense"
    assert all(codes == ["missing_thumbnail", "missing_thumbnail"] for codes in output.result["failures"].values())


@pytest.mark.asyncio
async def test_fallback_recovers_identity_and_reencoded_duplicate():
    def stale_or_duplicate(item, source):
        if source.record_url.startswith("https://example.org/") and item.id == "urawa":
            raise CompositionError("identity_mismatch")
        if item.id == "sundowns" and source.record_url.startswith("https://example.org/"):
            return media(make_asset("green", png_level=0))
        colors = {"urawa": "red", "fluminense": "green", "sundowns": "blue"}
        return media(make_asset(colors[item.id]))

    async def acquire(item, source):
        return stale_or_duplicate(item, source)

    contract = example()
    output = await execute(contract, CFG, acquire, operation_id="test", version=2)
    assert output.result["state"] == "complete"
    assert output.result["failures"] == {"urawa": ["identity_mismatch"], "sundowns": ["duplicate_image"]}
    receipt = Receipt.model_validate(output.result["receipt"])
    assert receipt.sha256 == sha256(output.data).hexdigest()
    assert [p.item_id for p in receipt.placements] == list(CASE["approved"])
    assets = {
        item.id: stale_or_duplicate(item, item.sources[-1]) for item in contract.items
    }
    clipped = receipt.placements[0].model_copy(update={"box": (-1, 0, 100, 100)})
    forged = receipt.model_copy(update={"placements": (clipped, *receipt.placements[1:])})
    with pytest.raises(CompositionError, match="coverage_mismatch"):
        validate(output.data, forged, contract, assets, operation_id="test", version=2, max_bytes=1_000_000, max_pixels=40_000)


def test_decode_and_record_identity():
    assert media(make_asset("navy", fmt="JPEG")).mime == "image/jpeg"
    assert media(make_asset("navy", fmt="WEBP")).mime == "image/webp"
    blank = encode(Image.new("RGBA", (30, 30)))
    with pytest.raises(CompositionError, match="empty_image"):
        media(blank)
    with pytest.raises(CompositionError, match="invalid_image"):
        media(b"<html><title>403</title></html>")
    inline = {"sku": "small-blue", "image": "/variant-small.webp"}
    record = sources.Download(json.dumps({"@graph": [inline]}).encode(), "https://example.org/product")
    assert sources.associated_image(record, "small-blue") == "https://example.org/variant-small.webp"
    with pytest.raises(CompositionError, match="identity_mismatch"):
        sources.associated_image(record, "large-blue")
    with pytest.raises(CompositionError, match="missing_thumbnail"):
        sources.associated_image(record, "small-blue", "logo")


@pytest.mark.asyncio
async def test_public_fetch_pins_dns_follows_redirect_and_keeps_rate_limited_host(monkeypatch):
    async def resolve(host):
        return ("127.0.0.1",) if host == "local.example" else ("8.8.8.8",)

    monkeypatch.setattr(sources, "_host_addresses", resolve)

    def send(request):
        visits.append((request.url.host, request.headers["host"], request.extensions["sni_hostname"]))
        if request.url.path == "/first":
            return httpx.Response(302, headers={"location": "https://local.example/hidden"})
        return httpx.Response(429, headers={"retry-after": "5"})

    visits = []
    client = httpx.AsyncClient(transport=httpx.MockTransport(send))
    monkeypatch.setattr(sources.httpx, "AsyncClient", lambda **kw: client)
    async with sources.PublicSources(CFG) as public:
        with pytest.raises(CompositionError, match="invalid_source_url"):
            await public.get("https://primary.example/first")
        with pytest.raises(CompositionError, match="rate_limited"):
            await public.get("https://primary.example/second")
        with pytest.raises(CompositionError, match="rate_limited"):
            await public.get("https://primary.example/other")
    assert visits == [("8.8.8.8", "primary.example", "primary.example")] * 2


def test_selection_verified_separately():
    entries = [{
        "item": {"id": entity, "name": entity, "media": "logo"}, "group": group,
    } for entity, group in CASE["edition_entries"]]
    assert [item.id for item in select_all(
        tuple(RosterEntry.model_validate(entry) for entry in entries), tuple(CASE["countries"]),
    )[0]] == CASE["expected_selection"]


@compiles(JSONB, "sqlite")
def _sqlite_json(element, compiler, **kwargs):
    return "JSON"


class TestDB:
    __test__ = False

    class Transaction:
        def __init__(self, engine):
            self.session = Session(engine, expire_on_commit=False)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            self.session.close()

        async def execute(self, statement):
            return self.session.execute(statement)

        async def get(self, model, primary_key):
            return self.session.get(model, primary_key)

        def add(self, row):
            self.session.add(row)

        async def flush(self):
            self.session.flush()

        async def commit(self):
            self.session.commit()

        async def refresh(self, row):
            self.session.refresh(row)

    def __init__(self, path, monkeypatch):
        self.engine = create_engine(f"sqlite:///{path}")
        for model in (ConversationSession, ConversationMessage, StoredFile, ImageComposition, CompositionVersionMeta):
            for column in model.__table__.columns:
                if isinstance(column.type, NullType):
                    monkeypatch.setattr(column, "type", DateTime())
            model.__table__.create(self.engine)

    def get_session(self):
        return self.Transaction(self.engine)


@pytest.fixture
def integrated(tmp_path, monkeypatch):
    db = TestDB(tmp_path / "composition.db", monkeypatch)
    store = FileStore(db=db, root=str(tmp_path / "blobs"))

    async def no_quota():
        pass

    monkeypatch.setattr(store, "_assert_quota", no_quota)
    return db, store, ToolFlow(CompositionService(db, store, CFG))


async def save(db, row):
    async with db.get_session() as tx:
        tx.add(row)
        await tx.commit()
    return row


async def user_turn(db, session, content):
    return await save(db, ConversationMessage(
        session_id=session.id, user_id=session.user_id, role="user", content=content,
    ))


async def start(db, store, flow, *, partial=False, missing=()):
    """Uma versão de três fotos anexadas, criada como a composicao_propor cria."""
    owner = uuid4()
    session = await save(db, ConversationSession(user_id=owner))
    items = []
    for index, color in enumerate(("green", "blue", "yellow")):
        key = str(index)
        attached = await store.ingest_bytes(
            make_asset(color), name=f"photo{index}.png", mime="image/png",
            user_id=owner, session_id=session.id, origin="upload-desktop",
        )
        items.append(Item(
            id=key, name=f"Foto {index}",
            sources=(Source(file_id=attached.id),) if index not in missing else (),
        ))
    contract = Contract(
        items=tuple(items), layout=Layout(width=270, height=100, columns=3),
        allow_partial=partial,
    )
    turn = await user_turn(db, session, "Faça a grade.")
    row = await flow.create_version(
        session.id, owner, turn.id, contract=contract, name="grade.png", meta={},
        attachment_ids={source.file_id for item in items for source in item.sources},
    )
    return session, row


@pytest.mark.asyncio
@pytest.mark.parametrize("partial, missing, expected", [
    (False, (), "complete"),
    (False, (1, 2), "partial"),
    (True, (1, 2), "partial"),
    (True, (0, 1, 2), "blocked"),
])
async def test_transaction_and_chat_from_same_result(integrated, partial, missing, expected):
    db, store, flow = integrated
    session, row = await start(db, store, flow, partial=partial, missing=missing)
    # Instância zerada simula recarga do core: o estado vem só do banco.
    restarted = ToolFlow(CompositionService(db, store, CFG))
    turn = await user_turn(db, session, "pode")
    result = await restarted.mount(session.id, session.user_id, turn.id)
    assert result["state"] == expected
    text, meta = outcome_reply(result)
    published = not missing or (partial and expected == "partial")
    assert bool(meta.get("files")) == published
    assert ("[[IMAGE:file:" in text) == published
    if published:
        file = await store.get(result["file_id"])
        assert sha256(store.blob_path(file.sha256).read_bytes()).hexdigest() == file.sha256
        assert result["receipt"]["sha256"] == file.sha256
        service = restarted.service
        assert (await service.reference(session.id, session.user_id, file.id)).id == row.id
        assert await service.reference(session.id, uuid4(), file.id) is None
        assert await service.reference(uuid4(), session.user_id, file.id) is None
        repeat = await restarted.mount(session.id, session.user_id, turn.id)
        assert repeat["file_id"] == result["file_id"]
    async with db.get_session() as tx:
        rows = (await tx.execute(select(StoredFile).where(StoredFile.origin == "workbench"))).scalars().all()
    assert len(rows) == int(published)


@pytest.mark.asyncio
async def test_superseded_version_and_tampered_bytes_are_ineligible(integrated):
    db, store, flow = integrated
    session, first = await start(db, store, flow)
    changed = await user_turn(db, session, "Agora tire o título.")
    second = await flow.create_version(
        session.id, session.user_id, changed.id, contract=Contract.model_validate(first.contract),
        name=first.name, meta={}, attachment_ids=first.attachment_ids,
    )
    assert second.version == first.version + 1
    approval = await user_turn(db, session, "pode")
    refused = await flow.mount(session.id, session.user_id, approval.id, first.id)
    assert refused == {"state": "blocked", "reason": "superseded", "operation_id": str(first.id),
                       "current": str(second.id)}
    output = await flow.service._execute(first)
    assert output.data and permitted_bytes(first, output)
    assert not permitted_bytes(second, output)
    assert not permitted_bytes(first, Output(output.result, output.data + b"tamper"))


def test_interceptor_is_gone():
    """F3: nenhum turno passa por um caminho de composição antes do cérebro."""
    import importlib.util

    import modules.desktop.ai_service as desktop
    from shared.types import RoutingDecision

    assert "image_composition" not in RoutingDecision.model_fields
    for name in ("_composition_service", "_composition_router_context", "_composition_message", "_composition_outcome"):
        assert not hasattr(desktop.AIService, name)
    for module in ("core.composition.chat", "core.composition.proposal"):
        assert importlib.util.find_spec(module) is None


@pytest.mark.asyncio
async def test_file_offer_and_blob_gate(integrated):
    from core.files.executor import FilesExecutor

    db, store, flow = integrated
    session, row = await start(db, store, flow)
    turn = await user_turn(db, session, "pode")
    result = await flow.mount(session.id, session.user_id, turn.id)
    fid = result["file_id"]
    executor = FilesExecutor(store)
    executor.set_context(user_id=uuid4(), session_id=session.id)
    assert (await executor.execute("file_offer", {"file_id": fid}))["error"] == "not_found"
    executor.set_context(user_id=session.user_id, session_id=session.id)
    assert (await executor.execute("file_offer", {"file_id": fid}))["file_id"] == fid
    entry = await store.get(fid)
    store.blob_path(entry.sha256).write_bytes(b"arquivo substituido")
    assert await store.get(fid) is None
    assert (await executor.execute("file_offer", {"file_id": fid}))["error"] == "not_found"
    assert await flow.mount(session.id, session.user_id, turn.id) == {
        "state": "blocked", "reason": "published_file_unavailable",
    }


@pytest.mark.asyncio
async def test_running_version_blocks_changes_and_expired_lease_cannot_publish(integrated, monkeypatch):
    import asyncio
    from datetime import datetime, timedelta

    db, store, flow = integrated
    session, row = await start(db, store, flow)
    turn = await user_turn(db, session, "pode")
    asset_ready = asyncio.Event()
    resume = asyncio.Event()
    original = flow.service._execute

    async def pause(operation):
        output = await original(operation)
        asset_ready.set()
        await resume.wait()
        return output

    monkeypatch.setattr(flow.service, "_execute", pause)
    task = asyncio.create_task(flow.mount(session.id, session.user_id, turn.id))
    try:
        await asyncio.wait_for(asset_ready.wait(), 2)
        change = await user_turn(db, session, "Tire o título.")
        contract = Contract.model_validate(row.contract)
        # Com a montagem em curso, nenhuma versão nova nasce por cima dela.
        with pytest.raises(CompositionError, match="running"):
            await flow.create_version(session.id, session.user_id, change.id, contract=contract,
                                      name=row.name, meta={}, attachment_ids=row.attachment_ids)
        # Prazo vencido (execução travada): a conversa segue, e a versão velha não publica.
        async with db.get_session() as tx:
            stuck = await tx.get(ImageComposition, row.id)
            stuck.lease_until = datetime.utcnow() - timedelta(seconds=1)
            await tx.commit()
        await flow.create_version(session.id, session.user_id, change.id, contract=contract,
                                  name=row.name, meta={}, attachment_ids=row.attachment_ids)
    finally:
        resume.set()
    result = await task
    assert result == {"state": "blocked", "reason": "superseded"}
    async with db.get_session() as tx:
        assert (await tx.get(ImageComposition, row.id)).file_id is None
        assert not (await tx.execute(select(StoredFile).where(StoredFile.origin == "workbench"))).scalars().all()


@pytest.mark.asyncio
@pytest.mark.parametrize("with_failures", [False, True], ids=["normal", "missing"])
async def test_paired_offline_replay(with_failures, capsys):
    import asyncio
    import statistics
    from time import perf_counter
    from types import SimpleNamespace

    from core.files.executor import FilesExecutor

    colors = dict(zip(CASE["approved"], ("red", "green", "blue")))
    media_bytes = {item: make_asset(color) for item, color in colors.items()}
    contract = example()
    downloads = 0

    async def fixture_download(item_id):
        nonlocal downloads
        downloads += 1
        await asyncio.sleep(0.01)
        if with_failures and not CASE["thumbnail_responses"][item_id]["thumbnail"]:
            return None
        return media_bytes[item_id]

    async def legacy():
        canvas = Image.new("RGB", (contract.layout.width, contract.layout.height), "white")
        for i, item in enumerate(contract.items):
            if data := await fixture_download(item.id):
                with Image.open(io.BytesIO(data)) as src:
                    canvas.paste(src.resize((80, 64)), (i * 100 + 10, 18))
        png = encode(canvas)

        class Catalog:
            async def harvest(self, path, **kwargs):
                return SimpleNamespace(id=uuid4(), name="escudos.png", size_bytes=len(png), retention="perm")

        return await FilesExecutor(Catalog()).execute("file_save", {"path": "/workspace/escudos.png"})

    async def checked():
        async def acquire(item, source):
            data = await fixture_download(item.id)
            if data is None:
                raise CompositionError("missing_thumbnail")
            return media(data)

        return await execute(contract, CFG, acquire, operation_id="paired-replay", version=1)

    timings = {"legacy": [], "checked": []}
    calls = {}
    for index in range(12):
        sequence = (("legacy", legacy), ("checked", checked))
        for name, handle in sequence if index % 2 == 0 else reversed(sequence):
            downloads = 0
            start = perf_counter()
            outcome = await handle()
            timings[name].append((perf_counter() - start) * 1000)
            calls.setdefault(name, downloads)
            assert calls[name] == downloads
            if name == "legacy":
                assert outcome["file_id"]
            else:
                assert outcome.result["state"] == ("partial" if with_failures else "complete")
                assert (outcome.data is not None) != with_failures

    with capsys.disabled():
        comparison = {
            mode: {
                "p50_ms": round(statistics.median(values), 1),
                "p95_ms": round(statistics.quantiles(values, n=20, method="inclusive")[18], 1),
                "attempts": calls[mode],
            }
            for mode, values in timings.items()
        }
        print(f"Replay pareado n=12, falhas={with_failures}, atraso=10 ms por tentativa: {comparison}")


@pytest.mark.asyncio
async def test_explicit_partial_permission_creates_new_approved_version(integrated):
    db, store, flow = integrated
    session, row = await start(db, store, flow, missing=(1, 2))
    first = await user_turn(db, session, "pode")
    strict = await flow.mount(session.id, session.user_id, first.id)
    assert strict["state"] == "partial" and strict["file_id"] is None
    approved = await user_turn(db, session, "pode entregar parcial")
    result = await flow.mount(session.id, session.user_id, approved.id, allow_partial=True)
    assert result["state"] == "partial" and result["file_id"]
    assert result["operation_id"] != str(row.id) and result["version"] == row.version + 1
    assert result["missing"] == strict["missing"]
    assert await store.get(result["file_id"])
    async with db.get_session() as tx:
        assert (await tx.get(ImageComposition, row.id)).state == "superseded"


@pytest.mark.asyncio
async def test_sandbox_harvest_path_and_other_file_offer_cannot_replace_the_result(integrated):
    from core.composition.publication import publication_scope
    from core.files.executor import FilesExecutor

    db, store, flow = integrated
    session, row = await start(db, store, flow)
    file_id = row.attachment_ids[0]
    executor = FilesExecutor(store)
    executor.set_context(user_id=session.user_id, session_id=session.id)
    with publication_scope(row.id):
        assert (await executor.execute("file_save", {"path": "/workspace/renamed.png"}))["error"] == "composition_requires_receipt"
        assert (await executor.execute("file_offer", {"file_id": file_id}))["error"] == "not_found"
    assert (await executor.execute("file_offer", {"file_id": file_id}))["file_id"] == file_id


@pytest.mark.asyncio
async def test_relay_and_markers_follow_catalog_receipt(integrated):
    from core.composition.publication import MARCADOR_RETIRADO, screen_catalog_delivery

    db, store, flow = integrated
    session, row = await start(db, store, flow, partial=True, missing=(2,))
    turn = await user_turn(db, session, "pode")
    result = await flow.mount(session.id, session.user_id, turn.id)
    published = result["file_id"]
    draft = str(uuid4())
    text = f"[[IMAGE:file:{published}]]\n[[IMAGE:file:{draft}|Não publicar]]"
    files = [{"file_id": published}, {"file_id": draft}]
    display, attachments, images = await screen_catalog_delivery(store, session.user_id, text, files, files)
    assert published in display and draft not in display
    assert attachments == images == [{"file_id": published}]
    # Marcador que sai é dito: "pronta:" sozinho seria alegação falsa.
    assert display.endswith(MARCADOR_RETIRADO)
    display, attachments, images = await screen_catalog_delivery(store, uuid4(), text, files, files)
    assert display.strip() == MARCADOR_RETIRADO and attachments == images == []
    # session-983aa6ba: id que nem tem forma de id também sai (antes passava direto).
    display, _, _ = await screen_catalog_delivery(store, session.user_id, "A grade está pronta: [[IMAGE:file:NA]]")
    assert display == f"A grade está pronta:\n\n{MARCADOR_RETIRADO}"
    untouched, _, _ = await screen_catalog_delivery(store, session.user_id, f"Aqui: [[IMAGE:file:{published}]]")
    assert untouched == f"Aqui: [[IMAGE:file:{published}]]"
