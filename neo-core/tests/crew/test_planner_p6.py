"""Aceite P6: autorização derivada, pendências da raiz, conta pelo Cofre, revogação, prazo e cancelamento.

O Cofre (Fernet) e o gateway de serviços são os reais, sobre o Postgres descartável. A conta é uma conexão do gateway
apontando para um serviço HTTP local que só aceita a credencial sintética certa. O modelo e o Mac são substituídos na
fronteira do Core, como na P4: a resposta de cada filho chega em `crew_assignment`.
"""
import asyncio
import hashlib
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from uuid import UUID, uuid4

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from sqlalchemy import text

from api.routes import crew, crew_stage
from core.credentials.store import CredentialStore, generate_key
from core.crew import execution, planner, planner_guard, planner_run
from core.crew.execution import ExecutionStore
from core.gateway import build_gateway_service
from db.async_client import AsyncPostgresClient
from shared.ajustes import Crew
from test_planner_run import CARTA, consolidation, deliver, messages, node, queued, work


def parecer(text_="Leitura feita."):
    return json.dumps({"conclusao": text_, "evidencias": [], "duvidas": [],
                       "criterios": [{"id": "C1", "como": "Mostra o contrato."}]})


class Service:
    """Serviço de teste: 200 só com a credencial certa, 403 com qualquer outra."""

    def __init__(self, good: str):
        self.good, self.hits = good, []
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                owner.hits.append(self.headers.get("Authorization"))
                status = 200 if self.headers.get("Authorization") == f"Bearer {owner.good}" else 403
                body = b'{"ok": true}' if status == 200 else b'{"erro": "sem acesso"}'
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"


@pytest_asyncio.fixture
async def p6(monkeypatch, tmp_path):
    dsn = os.environ.get("CREW_STAGE_TEST_DSN")
    if not dsn:
        pytest.skip("Informe o Postgres descartável com a migração st5e6f7a8b9c.")
    db = AsyncPostgresClient(dsn)
    async with db.get_session() as session:
        tables = set((await session.execute(text(
            "SELECT tablename FROM pg_tables WHERE tablename IN ('credential', 'service_connection', "
            "'service_request_log')"))).scalars())
    if len(tables) != 3:
        await db.engine.dispose()
        pytest.skip("Aplique as tabelas do Cofre e do gateway: scripts/cofre_tabelas_descartavel.py <dsn>.")
    store = ExecutionStore(db, uuid4())
    await store.sync_rooms([{"slug": "etapa", "name": "Etapa", "repos": []}], {"etapa"})
    room = (await store.rooms())[0]["id"]
    members = {bot["provider"]: str(bot["id"]) for bot in await store.agents()}
    coordinator = str((await store.create_bot("Planejador", "neo", "PERFIL", {}))["id"])
    secret = f"SEGREDO-SINTETICO-{uuid4().hex}-fim"
    service = Service(secret)
    cofre = CredentialStore(db=db, key=generate_key())
    gateway = build_gateway_service(db=db, settings=None, fernet_store=cofre)
    slug = f"teste-{uuid4().hex[:8]}"
    await gateway.registry.upsert({"id": slug, "name": "Conta de testes", "base_url": service.url,
                                   "allow_http": True, "auth_type": "bearer", "retry_max": 0})
    planner_guard.set_probe(planner_guard.GatewayAccess(gateway, cofre))
    intake, graphs, host_calls = [], [], []

    async def model(_, _cfg, schema, system, message):
        data = json.loads(message)
        if schema is not planner.Graph:
            assert slug in data["sala"]["contas"]
            return json.dumps(intake.pop(0))
        return json.dumps(graphs.pop(0)(data) if graphs else three(members, slug))

    async def host(device, action, data):
        host_calls.append((device, action, data))
        if action == "crew.panel.inspect":
            return {"base_sha": "a" * 40 if data["repo"] else None,
                    "profiles": {agent: "b" * 64 for agent in data["agents"]}}
        assert action == "crew.plan.record"
        grant = data["grant"]
        assert grant["action"] == "gravar_plano" and grant["sha256"] == data["sha256"]
        result = {"file": None, "zion": None}
        if data["repo"]:
            target = tmp_path / data["path"]
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(data["content"], encoding="utf-8")
            result["file"] = {"path": data["path"], "sha256": hashlib.sha256(target.read_bytes()).hexdigest()}
        return result

    class Zion:
        async def chamar(self, tool, args):
            return {}

    app = FastAPI()
    app.state.crew_llm_router = object()
    app.include_router(crew.router)
    ctx = crew.Context(store, Crew(enabled=True), Zion(), 10, "mac")
    app.dependency_overrides[crew.context] = lambda: ctx
    app.dependency_overrides[crew_stage._context] = lambda: ctx

    async def domains(_):
        return [{"slug": "etapa", "name": "Etapa", "repos": [{"name": "neo", "path": "/tmp/neo"}]}]

    monkeypatch.setattr(crew, "_domain_list", domains)
    monkeypatch.setattr(planner, "complete", model)
    monkeypatch.setattr(planner_run, "host_request", host)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://oficina") as http:
        prefix = "/api/v1/crew"
        response = await http.patch(f"{prefix}/rooms/{room}/settings", json={
            "bots": [*members.values(), coordinator], "planner_id": coordinator, "default_repo": "neo",
        })
        assert response.status_code == 200, response.text
        yield SimpleNamespace(http=http, prefix=prefix, room=room, coordinator=coordinator, members=members,
                              store=store, db=db, intake=intake, graphs=graphs, host_calls=host_calls,
                              zion=Zion(), secret=secret, service=service, cofre=cofre, gateway=gateway, slug=slug,
                              tmp=tmp_path)
    planner_guard.set_probe(None)
    service.server.shutdown()
    await db.engine.dispose()


def three(members, slug):
    """Dois ramos que dependem da conta e um independente, consolidados num plano."""
    def account(key, provider):
        return {**node(members, key, provider, op="ler"), "effects": ["usar_conta"], "contas": [slug]}

    return {"title": "Integração com a conta de testes", "carta": CARTA, "independent_review": False, "nodes": [
        node(members, "contrato", "claude", op="ler"), account("integra_a", "codex"), account("integra_b", "claude"),
        node(members, "plano", "codex", ("contrato", "integra_a", "integra_b"), "consolidar"),
    ]}


def pedido(slug, *, retornos=(), extra=()):
    return {"saida": "plano", "pergunta": "nenhuma", "retornos": list(retornos), "autorizacoes": [
        {"acao": "usar_conta", "alvo": slug, "trecho": f"use a conta {slug}"}, *extra]}


async def start(b, text_=None, **kwargs):
    b.intake.append(pedido(b.slug, **kwargs))
    body = {"request": f"@planejador {text_ or f'Monte um plano para a integração e use a conta {b.slug}.'}",
            "targets": [b.coordinator], "submission_id": str(uuid4())}
    created = await b.http.post(f"{b.prefix}/rooms/{b.room}/chat", json=body)
    assert created.status_code == 201, created.text
    agreement = created.json()["agreement"]
    assert ["usar_conta", b.slug, "pedido"] in agreement["autorizacoes"]
    return UUID(created.json()["id"])


async def say(b, text_, submission=None):
    body = {"request": f"@planejador {text_}", "targets": [b.coordinator], "submission_id": str(submission or uuid4())}
    return await b.http.post(f"{b.prefix}/rooms/{b.room}/chat", json=body)


async def connect(b, secret):
    info = await b.cofre.create(label=f"conta {uuid4().hex[:6]}", secret=secret, kind="token")
    await b.gateway.registry.upsert({"id": b.slug, "name": "Conta de testes", "base_url": b.service.url,
                                     "allow_http": True, "auth_type": "bearer", "retry_max": 0,
                                     "credential_ref": f"fernet://{info.id}"})


async def by_title(b, root):
    return {row["title"].rsplit(" · ", 1)[1]: row for row in await queued(b, root)}


async def pendings(b, root):
    return (await work(b, root))["planner_run"]["pendencias"]


async def dump_without_secret(b):
    """Todas as linhas de todas as tabelas, como texto. O segredo só pode existir cifrado no Cofre."""
    async with b.db.get_session() as session:
        tables = (await session.execute(text(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY 1"))).scalars().all()
        chunks = []
        for table in tables:
            rows = await session.execute(text(f'SELECT row_to_json(t)::text FROM "{table}" t'))
            chunks.extend(rows.scalars().all())
    return "\n".join(chunks)


@pytest.mark.asyncio
async def test_login_ausente_um_aviso_ramo_livre_e_retomada_automatica(p6):
    b = p6
    root = await start(b)
    await planner_run.advance(b.store)
    assert list(await by_title(b, root)) == ["contrato"]
    texts = await messages(b, root)
    assert len(texts) == 1 and "Conecte no Cofre" in texts[0] and b.slug in texts[0]
    assert "contrato segue em andamento" in texts[0]
    pending, = await pendings(b, root)
    assert pending["causa"] == "credencial" and pending["alvo"] == b.slug
    assert pending["nos"] == ["integra_a", "integra_b"] and pending["status"] == "aberta"
    assert pending["acao"] == {"tipo": "cofre", "conexao": b.slug}
    # Nova volta sem mudança no Cofre: nenhum aviso novo, nenhum despacho indevido, nenhuma chamada de rede.
    await planner_run.advance(b.store)
    assert list(await by_title(b, root)) == ["contrato"] and len(await messages(b, root)) == 1
    assert b.service.hits == []

    await deliver(b, (await by_title(b, root))["contrato"]["id"], parecer())
    await planner_run.advance(b.store)
    state = (await work(b, root))
    assert state["planner"]["status"] == "awaiting"
    assert state["planner"]["next_return"]["estado"] == "pendencia"
    assert await queued(b, root) == []

    # O dono conecta a conta no Cofre: a mudança é detectada, o acesso conferido e os ramos voltam sozinhos.
    await connect(b, b.secret)
    await planner_run.advance(b.store)
    dispatched = await by_title(b, root)
    assert sorted(dispatched) == ["integra_a", "integra_b"]
    assert b.service.hits == [f"Bearer {b.secret}"]
    state = await work(b, root)
    assert state["planner"]["status"] == "running"
    assert [item["status"] for item in state["planner_run"]["pendencias"]] == ["resolvida"]
    grants = state["planner_run"]["autorizacoes"]
    assert sorted((g["acao"], g["alvo"], g["origem"], g["status"]) for g in grants) == [
        ("usar_conta", b.slug, "pedido", "ativa")] * 2
    for row in dispatched.values():
        contas = row["payload"]["step"]["contas"]
        assert [item["conexao"] for item in contas] == [b.slug]
        assert b.secret not in json.dumps(row["payload"])

    # A reserva confere a autorização de novo: válida reserva; vencida não.
    active = {str(row["task_id"]): row for row in await b.store.active()}
    assert await b.store.claim(active[str(dispatched["integra_a"]["id"])], Crew(enabled=True))
    async with b.db.get_session() as session:
        await session.execute(text("""
            UPDATE crew_planner_grant SET expires_at = now() - interval '1 minute'
            WHERE user_id = :user_id AND scope->>'child_id' = :child
        """), {**b.store.user, "child": str(dispatched["integra_b"]["id"])})
        await session.commit()
    assert not await b.store.claim(active[str(dispatched["integra_b"]["id"])], Crew(enabled=True))

    for key in ("integra_a", "integra_b"):
        await deliver(b, dispatched[key]["id"], parecer(f"{key} lido."))
    await planner_run.advance(b.store)
    # E2E nativo (16/12): a autorização do despacho ficava ativa depois da entrega. Ela não sobrevive à tentativa.
    async with b.db.get_session() as session:
        closed = dict((await session.execute(text("""
            SELECT scope->>'child_id', status FROM crew_planner_grant WHERE user_id = :user_id AND root_id = :root
        """), {**b.store.user, "root": root})).all())
    assert closed == {str(dispatched["integra_a"]["id"]): "usada", str(dispatched["integra_b"]["id"]): "expirada"}
    final, = (await by_title(b, root)).values()
    await deliver(b, final["id"], consolidation())
    await planner_run.advance(b.store)
    assert (await work(b, root))["planner"]["status"] == "delivered"
    texts = await messages(b, root)
    assert len(texts) == 2 and texts[1].startswith("Plano pronto")
    dump = await dump_without_secret(b)
    assert b.secret not in dump and b.secret[18:50] not in dump


@pytest.mark.asyncio
async def test_conta_errada_pronto_duplicado_e_recusa(p6):
    b = p6
    await connect(b, "credencial-de-outra-conta")
    root = await start(b)
    await planner_run.advance(b.store)
    pending, = await pendings(b, root)
    assert pending["verificacao"]["estado"] == "pendente" and "403" in pending["verificacao"]["detalhe"]
    assert len(b.service.hits) == 1
    await planner_run.advance(b.store)
    assert len(b.service.hits) == 1, "sem mudança e dentro do recuo, a conta não é consultada de novo"

    submission = uuid4()
    for _ in range(2):  # a mesma mensagem duas vezes conta uma vez
        response = await say(b, "pronto", submission)
        assert response.status_code == 200, response.text
    await planner_run.advance(b.store)
    again, = await pendings(b, root)
    assert again["id"] == pending["id"] and again["status"] == "aberta"
    assert len(b.service.hits) == 2 and len(await messages(b, root)) == 1
    assert sorted(await by_title(b, root)) == ["contrato"]

    answer = {"decision": "recusar", "pending_id": again["id"], "version": again["version"],
              "submission_id": str(uuid4())}
    url = f"{b.prefix}/tasks/{root}/planner/pending"
    first = await b.http.post(url, json=answer)
    assert first.status_code == 200, first.text
    assert (await b.http.post(url, json=answer)).status_code == 200  # reenvio da mesma resposta
    stale = await b.http.post(url, json={**answer, "submission_id": str(uuid4())})
    assert stale.status_code == 409
    late = await say(b, "pronto")
    assert late.status_code == 409

    await deliver(b, (await by_title(b, root))["contrato"]["id"], parecer())
    await planner_run.advance(b.store)
    final = (await by_title(b, root))["plano"]
    assert "integra_a (ler, incompleto)" in final["payload"]["request"]
    assert "O dono recusou a pendência" in final["payload"]["request"]
    await deliver(b, final["id"], consolidation())
    await planner_run.advance(b.store)
    state = await work(b, root)
    assert state["planner"]["status"] == "delivered"
    assert {n["key"]: n["status"] for n in state["planner_run"]["nodes"]} == {
        "contrato": "gravado", "integra_a": "incompleto", "integra_b": "incompleto", "plano": "gravado"}
    assert "Entrega parcial" in (await messages(b, root))[-1]
    assert state["planner_run"]["autorizacoes"] == []


@pytest.mark.asyncio
async def test_prazo_vencido_fecha_o_ramo_sem_conceder_nada(p6):
    b = p6
    root = await start(b)
    await planner_run.advance(b.store)
    pending, = await pendings(b, root)
    async with b.db.get_session() as session:
        await session.execute(text("""
            UPDATE crew_planner_pending SET deadline = now() - interval '1 second' WHERE id = :id
        """), {"id": pending["id"]})
        await session.commit()
    late = await b.http.post(f"{b.prefix}/tasks/{root}/planner/pending", json={
        "decision": "verificar", "pending_id": pending["id"], "version": pending["version"],
        "submission_id": str(uuid4())})
    assert late.status_code == 409 and "venceu" in late.json()["detail"]
    await connect(b, b.secret)  # conectar depois do prazo não reabre o ramo vencido
    await planner_run.advance(b.store)
    expired, = await pendings(b, root)
    assert expired["status"] == "expirada"
    nodes = {n["key"]: n["status"] for n in (await work(b, root))["planner_run"]["nodes"]}
    assert nodes["integra_a"] == nodes["integra_b"] == "incompleto"
    assert sorted(await by_title(b, root)) == ["contrato"]
    texts = await messages(b, root)
    assert len(texts) == 2 and texts[1].startswith("Venceu o prazo")
    assert (await work(b, root))["planner_run"]["autorizacoes"] == []


@pytest.mark.asyncio
async def test_permissao_revogada_para_tentativas_e_invalida_autorizacoes(p6):
    b = p6
    await connect(b, b.secret)
    root = await start(b)
    await planner_run.advance(b.store)
    dispatched = await by_title(b, root)
    assert sorted(dispatched) == ["contrato", "integra_a", "integra_b"]
    assert len(await messages(b, root)) == 0

    response = await say(b, f"revogue a conta {b.slug}")
    assert response.status_code == 200, response.text
    agreement = response.json()["agreement"]
    assert ["usar_conta", b.slug, "pedido"] not in agreement["autorizacoes"]
    assert agreement["revogacoes"][0]["itens"] == [["usar_conta", b.slug, "pedido"]]
    state = await work(b, root)
    assert {g["status"] for g in state["planner_run"]["autorizacoes"]} == {"revogada"}
    async with b.db.get_session() as session:
        stops = dict((await session.execute(text("""
            SELECT t.title, a.stop_requested FROM crew_assignment a JOIN crew_task t ON t.id = a.task_id
            WHERE a.user_id = :user_id AND t.root_id = :root
        """), {**b.store.user, "root": root})).all())
    assert {title.rsplit(" · ", 1)[1]: stop for title, stop in stops.items()} == {
        "contrato": False, "integra_a": True, "integra_b": True}
    active = {str(row["task_id"]): row for row in await b.store.active()}
    assert not await b.store.claim(active[str(dispatched["integra_a"]["id"])], Crew(enabled=True))

    # A resposta atrasada de um ramo revogado é descartada; o plano segue com a lacuna.
    await deliver(b, dispatched["integra_a"]["id"], parecer("chegou depois da revogação"))
    await deliver(b, dispatched["contrato"]["id"], parecer())
    await planner_run.advance(b.store)
    final = (await by_title(b, root))["plano"]
    assert "chegou depois da revogação" not in final["payload"]["request"]
    assert "foi revogada pelo dono" in final["payload"]["request"]


@pytest.mark.asyncio
async def test_dois_executores_concorrentes_nao_duplicam_nada(p6):
    b = p6
    root = await start(b)
    other = ExecutionStore(b.db, b.store.user["user_id"])
    await asyncio.gather(planner_run.advance_root(b.store, root), planner_run.advance_root(other, root))
    await planner_run.advance_root(b.store, root)
    assert sorted(await by_title(b, root)) == ["contrato"]
    assert len(await pendings(b, root)) == 1 and len(await messages(b, root)) == 1

    await connect(b, b.secret)
    await asyncio.gather(*(planner_run.advance_root(store, root) for store in (b.store, other, b.store)))
    await planner_run.advance_root(b.store, root)
    assert sorted(await by_title(b, root)) == ["contrato", "integra_a", "integra_b"]
    async with b.db.get_session() as session:
        counts = (await session.execute(text("""
            SELECT (SELECT count(*) FROM crew_planner_grant WHERE user_id = :user_id AND root_id = :root),
                   (SELECT count(*) FROM crew_task WHERE user_id = :user_id AND root_id = :root AND id <> :root)
        """), {**b.store.user, "root": root})).one()
    assert tuple(counts) == (2, 3)

    # Duas respostas concorrentes à mesma pendência: uma vale, a outra é recusada.
    b.graphs.append(lambda data: three(b.members, b.slug))
    await connect(b, "credencial-de-outra-conta")
    second = await start(b, f"Monte outro plano e use a conta {b.slug}.")
    await planner_run.advance_root(b.store, second)
    pending, = await pendings(b, second)
    url = f"{b.prefix}/tasks/{second}/planner/pending"
    answers = await asyncio.gather(*(b.http.post(url, json={
        "decision": "recusar", "pending_id": pending["id"], "version": pending["version"],
        "submission_id": str(uuid4())}) for _ in range(2)))
    assert sorted(response.status_code for response in answers) == [200, 409]


@pytest.mark.asyncio
async def test_pausa_antes_de_usar_a_conta_nao_consulta_ate_liberar(p6):
    b = p6
    await connect(b, b.secret)
    message = f"Monte um plano para a integração e use a conta {b.slug}. Pare antes de usar a conta."
    root = await start(b, message, retornos=[{
        "efeito": "aguardar", "momento": "antes", "condicao": "usar_conta", "alcance": "trabalho",
        "trecho": "Pare antes de usar a conta"}])
    await planner_run.advance(b.store)
    assert sorted(await by_title(b, root)) == ["contrato"]
    assert b.service.hits == [], "a verificação usa a credencial: espera a liberação"
    pending, = await pendings(b, root)
    assert pending["causa"] == "pausa" and pending["alvo"] == "credential.use"
    texts = await messages(b, root)
    assert len(texts) == 1 and "paro antes de usar" in texts[0]
    response = await say(b, "pode seguir")
    assert response.status_code == 200, response.text
    await planner_run.advance(b.store)
    assert sorted(await by_title(b, root)) == ["contrato", "integra_a", "integra_b"]
    assert len(b.service.hits) == 1 and len(await messages(b, root)) == 1


@pytest.mark.asyncio
async def test_acordo_vencido_nao_despacha_e_renova_pelo_dono(p6):
    b = p6
    await connect(b, b.secret)
    root = await start(b)
    async with b.db.get_session() as session:
        await session.execute(text("""
            UPDATE crew_planner_agreement SET agreement = jsonb_set(agreement, '{valido_ate}',
                to_jsonb((now() - interval '1 minute')::text))
            WHERE user_id = :user_id AND root_id = :root
        """), {**b.store.user, "root": root})
        await session.commit()
    await planner_run.advance(b.store)
    assert await queued(b, root) == [] and b.service.hits == []
    pending, = await pendings(b, root)
    assert pending["causa"] == "acordo_expirado"
    assert (await work(b, root))["planner"]["status"] == "awaiting"
    response = await say(b, "retome")
    assert response.status_code == 200, response.text
    assert response.json()["agreement"]["renovacoes"]
    await planner_run.advance(b.store)
    assert sorted(await by_title(b, root)) == ["contrato", "integra_a", "integra_b"]


@pytest.mark.asyncio
async def test_gravacao_pela_autorizacao_do_pedido_e_revogacao_antes_do_efeito(p6):
    b = p6
    b.graphs.append(lambda data: {"title": "Plano simples", "carta": CARTA, "independent_review": False,
                                  "nodes": [node(b.members, "plano", "claude", op="consolidar")]})
    b.intake.append({"saida": "plano", "pergunta": "nenhuma", "retornos": [], "autorizacoes": [
        {"acao": "gravar_plano", "alvo": "neo", "trecho": "grave o plano no neo"}]})
    body = {"request": "@planejador Monte o plano do cancelamento e grave o plano no neo.",
            "targets": [b.coordinator], "submission_id": str(uuid4()), "repo": "neo"}
    root = UUID((await b.http.post(f"{b.prefix}/rooms/{b.room}/chat", json=body)).json()["id"])
    await planner_run.advance(b.store)
    child, = await queued(b, root)
    await deliver(b, child["id"], consolidation())
    await planner_run.advance(b.store)
    run = (await work(b, root))["planner_run"]
    record, = run["records"]
    assert record["status"] == "pendente" and record["requested_by"] == "pedido"
    grant, = run["autorizacoes"]
    assert (grant["acao"], grant["alvo"], grant["origem"], grant["status"]) == ("gravar_plano", "neo", "pedido",
                                                                                "ativa")
    await planner_run.process_records(b.store, b.zion)
    run = (await work(b, root))["planner_run"]
    assert run["records"][0]["status"] == "gravado"
    assert run["autorizacoes"][0]["status"] == "usada"
    call = next(call for call in b.host_calls if call[1] == "crew.plan.record")
    assert call[2]["grant"]["id"] == grant["id"] and call[2]["grant"]["targets"] == ["neo"]

    # Segundo trabalho: a revogação chega antes da gravação; o efeito não sai.
    b.graphs.append(lambda data: {"title": "Plano dois", "carta": CARTA, "independent_review": False,
                                  "nodes": [node(b.members, "plano", "claude", op="consolidar")]})
    b.intake.append({"saida": "plano", "pergunta": "nenhuma", "retornos": [], "autorizacoes": [
        {"acao": "gravar_plano", "alvo": "neo", "trecho": "grave o plano no neo"}]})
    body = {**body, "request": "@planejador Monte outro plano e grave o plano no neo.", "submission_id": str(uuid4())}
    second = UUID((await b.http.post(f"{b.prefix}/rooms/{b.room}/chat", json=body)).json()["id"])
    await planner_run.advance(b.store)
    child, = await queued(b, second)
    await deliver(b, child["id"], consolidation("Plano: outro desenho."))
    await planner_run.advance(b.store)
    before = len([call for call in b.host_calls if call[1] == "crew.plan.record"])
    async with b.db.get_session() as session:
        snap = await planner.get(b.store, second)
    await planner_run.revoke(b.store, snap, "a gravação do plano", submission=uuid4(), question="revogue a gravação")
    await planner_run.process_records(b.store, b.zion)
    run = (await work(b, second))["planner_run"]
    assert run["records"][0]["status"] == "cancelado"
    assert run["autorizacoes"][0]["status"] == "revogada"
    assert len([call for call in b.host_calls if call[1] == "crew.plan.record"]) == before


@pytest.mark.asyncio
async def test_cancelar_confirma_tentativas_antes_de_declarar_completo(p6):
    b = p6
    await connect(b, b.secret)
    root = await start(b)
    await planner_run.advance(b.store)
    dispatched = await by_title(b, root)
    # E2E nativo (16/12): o relato dizia "Nenhum efeito" depois de leituras com a conta. Só integra_a começou.
    async with b.db.get_session() as session:
        await session.execute(text("""
            UPDATE crew_assignment SET status = 'running', started_at = now()
            WHERE user_id = :user_id AND task_id = :child
        """), {**b.store.user, "child": dispatched["integra_a"]["id"]})
        await session.commit()
    response = await say(b, "cancele")
    assert response.status_code == 200, response.text
    state = await work(b, root)
    assert state["planner"]["status"] == "cancelled"
    assert state["planner"]["next_return"]["estado"] == "cancelando"
    assert {g["status"] for g in state["planner_run"]["autorizacoes"]} == {"revogada"}
    await planner_run.advance(b.store)
    assert len(await messages(b, root)) == 0, "com tentativa em curso, o cancelamento ainda não terminou"
    for key, row in dispatched.items():
        if key == "integra_a":
            await deliver(b, row["id"], "", status="cancelled")
            continue
        async with b.db.get_session() as session:  # cancelada na fila, como o executor faz: nunca começou
            await session.execute(text("""
                UPDATE crew_assignment SET status = 'cancelled' WHERE user_id = :user_id AND task_id = :child
            """), {**b.store.user, "child": row["id"]})
            await session.commit()
    await planner_run.advance(b.store)
    state = await work(b, root)
    assert state["planner"]["next_return"]["estado"] == "cancelado"
    texts = await messages(b, root)
    assert len(texts) == 1 and texts[0].startswith("Cancelamento concluído")
    assert f"Efeitos que já tinham ocorrido: acesso à conta {b.slug} por integra_a." in texts[0]
    assert state["planner"]["next_return"]["efeitos"] == [f"acesso à conta {b.slug} por integra_a"]


@pytest.mark.asyncio
async def test_cancelar_com_tentativa_que_o_mac_nao_recebeu(p6, monkeypatch):
    """E2E nativo da P6 (16/12): o Mac recusou o início e a tentativa ficou unknown. Com a parada pedida,
    "missing" confirma que nada roda nela, e o cancelamento termina em vez de esperar para sempre."""
    b = p6
    await connect(b, b.secret)
    root = await start(b)
    await planner_run.advance(b.store)
    children = {str(row["id"]) for row in (await by_title(b, root)).values()}
    async with b.db.get_session() as session:
        await session.execute(text("""
            UPDATE crew_assignment SET status = 'unknown'
            WHERE user_id = :user_id AND CAST(task_id AS text) = ANY(CAST(:ids AS text[]))
        """), {**b.store.user, "ids": sorted(children)})
        await session.commit()
    assert (await say(b, "cancele")).status_code == 200
    calls = []

    async def mac(device, action, data):
        calls.append(action)
        return {"status": "missing", "last_seq": 0, "events": [], "result": None}

    monkeypatch.setattr(execution, "host_request", mac)
    for row in await b.store.active():
        if str(row["task_id"]) in children:
            await execution.reconcile(b.store, row, b.zion, Crew(enabled=True))
    assert calls and set(calls) == {"crew.stop"}
    await planner_run.advance(b.store)
    state = await work(b, root)
    assert state["planner"]["next_return"]["estado"] == "cancelado"
    texts = await messages(b, root)
    assert texts and texts[-1].startswith("Cancelamento concluído")


@pytest.mark.asyncio
async def test_gravacao_aguarda_o_recibo_do_mac_pelo_prazo_configurado(monkeypatch):
    requests = []

    async def request(device, action, payload, **kwargs):
        requests.append((device, action, payload, kwargs))
        return {"ok": True, "result": {}}

    monkeypatch.setattr(execution, "get_device_control_broadcaster", lambda: SimpleNamespace(request=request))
    monkeypatch.setattr(execution, "ajustes", lambda: SimpleNamespace(
        crew_stage=SimpleNamespace(planner_record_timeout_s=47),
    ))
    await execution.host_request("mac", "crew.plan.record", {})
    await execution.host_request("mac", "crew.status", {})
    assert requests == [("mac", "crew.plan.record", {}, {"timeout": 47}), ("mac", "crew.status", {}, {})]


@pytest.mark.asyncio
async def test_inicio_recusado_pelo_mac_vira_falha_e_o_no_volta(p6, monkeypatch):
    """E2E nativo da P6 (16/12): o Mac recusou o início (contrato novo) e a tentativa ficava unknown para
    sempre, prendendo o nó. Recusa explícita + diário ausente agora é falha com o motivo do Mac."""
    b = p6

    class Broadcaster:
        async def request(self, device, action, data):
            return {"ok": False, "error": "Despacho da consulta inválido"}

    monkeypatch.setattr(execution, "get_device_control_broadcaster", lambda: Broadcaster())
    with pytest.raises(execution.HostRefused, match="O Mac recusou o início: Despacho da consulta inválido"):
        await execution.host_request("mac", "crew.panel.start", {})

    await connect(b, b.secret)
    root = await start(b)
    await planner_run.advance(b.store)
    dispatched = await by_title(b, root)
    child = str(dispatched["integra_a"]["id"])
    async with b.db.get_session() as session:
        await session.execute(text("""
            UPDATE crew_assignment SET status = 'unknown',
                result = '{"reason": "O Mac recusou o início: Despacho da consulta inválido", "inicio_recusado": true}'
            WHERE user_id = :user_id AND CAST(task_id AS text) = :child
        """), {**b.store.user, "child": child})
        await session.commit()

    async def mac(device, action, data):
        assert action == "crew.status"
        return {"status": "missing", "last_seq": 0, "events": [], "result": None}

    monkeypatch.setattr(execution, "host_request", mac)
    row = next(row for row in await b.store.active() if str(row["task_id"]) == child)
    await execution.reconcile(b.store, row, b.zion, Crew(enabled=True))
    async with b.db.get_session() as session:
        status, reason = (await session.execute(text("""
            SELECT status, result->>'reason' FROM crew_assignment WHERE user_id = :user_id AND CAST(task_id AS text) = :child
        """), {**b.store.user, "child": child})).one()
    assert status == "failed" and "Despacho da consulta inválido" in reason
    await planner_run.advance(b.store)
    again = await by_title(b, root)
    assert str(again["integra_a"]["id"]) != child, "o nó volta com um despacho novo, sem ficar preso"
    assert again["integra_a"]["payload"]["step"]["contas"][0]["conexao"] == b.slug
    async with b.db.get_session() as session:
        grants = dict((await session.execute(text("""
            SELECT scope->>'child_id', status FROM crew_planner_grant
            WHERE user_id = :user_id AND root_id = :root AND binding LIKE '%:integra_a:%'
        """), {**b.store.user, "root": root})).all())
    assert grants == {child: "revogada", str(again["integra_a"]["id"]): "ativa"}


@pytest.mark.asyncio
async def test_parada_por_prazo_fecha_a_autorizacao_da_tentativa(p6):
    """Uma tentativa parada pelo Planejador (prazo do passo) não deixa a autorização da conta valendo."""
    b = p6
    await connect(b, b.secret)
    root = await start(b)
    await planner_run.advance(b.store)
    dispatched = await by_title(b, root)
    child = str(dispatched["integra_a"]["id"])
    async with b.db.get_session() as session:
        await session.execute(text("""
            UPDATE crew_assignment SET status = 'running', started_at = now() - interval '2 days'
            WHERE user_id = :user_id AND CAST(task_id AS text) = :child
        """), {**b.store.user, "child": child})
        await session.commit()
    await planner_run.advance(b.store)
    async with b.db.get_session() as session:
        stop = (await session.execute(text("""
            SELECT stop_requested FROM crew_assignment WHERE user_id = :user_id AND CAST(task_id AS text) = :child
        """), {**b.store.user, "child": child})).scalar_one()
        grant = (await session.execute(text("""
            SELECT status, reason FROM crew_planner_grant
            WHERE user_id = :user_id AND root_id = :root AND scope->>'child_id' = :child
        """), {**b.store.user, "root": root, "child": child})).one()
    assert stop and grant.status == "revogada" and "não respondeu" in grant.reason
