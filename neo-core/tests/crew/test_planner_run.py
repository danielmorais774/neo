"""Aceite P4 pelas rotas, pelo executor e pelo Postgres. O modelo, o Mac e o Zion são substituídos.

O Mac é simulado na fronteira do Core: a resposta de cada filho chega em `crew_assignment`, como o laço de execução a
grava depois do `crew.panel.start`. Nenhum teste chama um provedor real.
"""
import asyncio
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from sqlalchemy import text

from api.routes import crew, crew_stage
from core.crew import coordinator_intake, execution, planner, planner_build, planner_migration, planner_run
from core.crew.execution import ExecutionStore
from core.crew.stage import StageStore
from db.async_client import AsyncPostgresClient
from shared.ajustes import Crew, CrewMigrationTarget

LONG_TAIL = "OBJEÇÃO FINAL: o recibo local aceita item depois do cancelamento remoto."


@pytest_asyncio.fixture
async def bancada(monkeypatch, tmp_path):
    dsn = os.environ.get("CREW_STAGE_TEST_DSN")
    if not dsn:
        pytest.skip("Informe o Postgres descartável com a migração st4d5e6f7a8b.")
    db = AsyncPostgresClient(dsn)
    store = ExecutionStore(db, uuid4())
    await store.sync_rooms([{"slug": "etapa", "name": "Etapa", "repos": []}], {"etapa"})
    room = (await store.rooms())[0]["id"]
    members = {bot["provider"]: str(bot["id"]) for bot in await store.agents()}
    coordinator = str((await store.create_bot("Planejador", "neo", "INSTRUÇÃO DO PERFIL", {}))["id"])
    intake, graphs, host_calls, zion_records, interpretations = [], [], [], {}, []
    preview = {"base_sha": "a" * 40, "target": "main", "profile": "b" * 64, "reviewer": "c" * 64,
               "external_checks": {"suite_sha": "d" * 64, "count": 1}}

    async def model(_, _cfg, schema, system, message):
        data = json.loads(message)
        if schema is coordinator_intake.Mensagem:
            return json.dumps({"fase": None, **interpretations.pop(0)})
        if schema is not planner.Graph:
            return json.dumps(intake.pop(0) if intake else {
                "autorizacoes": [], "saida": "plano", "retornos": [], "pergunta": "nenhuma"})
        return json.dumps(graphs.pop(0)(data) if graphs else simple(members))

    async def host(device, action, data):
        host_calls.append((device, action, data))
        assert device == "mac"
        if action == "crew.panel.inspect":
            return {"base_sha": "a" * 40 if data["repo"] else None,
                    "profiles": {agent: "b" * 64 for agent in data["agents"]}}
        if action == "crew.inspect":
            assert data["planner"]
            if "correction" in data:
                return {key: value for key, value in preview.items() if key != "reviewer" or data["review"]}
            assert data["review"]
            return preview
        assert action == "crew.plan.record"
        result = {"file": None, "zion": None}
        if data["repo"]:
            target = tmp_path / data["path"]
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(data["content"], encoding="utf-8")
            result["file"] = {"path": data["path"], "sha256": hashlib.sha256(target.read_bytes()).hexdigest()}
        if data["zion"]:
            plan = data["zion"]["plan"] or f"pln_{len(zion_records):08d}_test"
            zion_records[plan] = hashlib.sha256(data["content"].encode()).hexdigest()
            result["zion"] = {"plan": plan, "status": "saved"}
        return result

    class Zion:
        async def chamar(self, tool, args):
            if tool == "memory_search":
                return {"results": [{"id": "tsk_20261220_caso", "title": "CASO-01: Recibo do teste", "domain": "etapa"}]}
            assert tool == "record_get"
            if isinstance(record := zion_records.get(args["id"]), dict):
                return record
            return {"id": args["id"], "kind": "plan", "source_sha256": zion_records.get(args["id"])}

    app = FastAPI()
    app.state.crew_llm_router = object()
    app.include_router(crew.router)
    ctx = crew.Context(store, Crew(enabled=True), Zion(), 10, "mac")
    app.dependency_overrides[crew.context] = lambda: ctx
    app.dependency_overrides[crew_stage._context] = lambda: ctx

    async def domains(_):
        return [{"slug": "etapa", "name": "Etapa", "repos": [{"name": "neo", "path": str(tmp_path / "neo")}]}]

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
                              store=store, db=db, dsn=dsn, intake=intake, graphs=graphs, host_calls=host_calls,
                              zion=Zion(), zion_records=zion_records, interpretations=interpretations,
                              tmp=tmp_path, preview=preview)
    await db.engine.dispose()


CARTA = {"objetivo": "Planejar o cancelamento do navegador remoto", "criterios": [
    {"id": "C1", "texto": "O plano cobre o recibo parcial", "verificacao": "Ler o plano contra o caso tucp"},
]}


def node(members, key, provider, deps=(), op="propor", criteria=("C1",)):
    return {"key": key, "executor": members[provider], "operation": op, "inputs": ["pedido"],
            "output": f"Saída {key}", "evidence": "Comparação verificável", "criteria": list(criteria),
            "depends_on": list(deps), "effects": [], "reads_repo": False}


def simple(members):
    return {"title": "Plano simples", "carta": CARTA, "independent_review": False,
            "nodes": [node(members, "plano", "claude", op="consolidar")]}


def consolidation(plan="Plano: parar o serviço remoto antes do recibo.", answers=()):
    return json.dumps({"plano": plan, "criterios": [
        {"id": "C1", "como_atende": "Trata o recibo parcial", "verificacao": "Ler o plano contra o caso tucp"}],
        "respostas": list(answers), "riscos": [], "duvidas": []})


async def chat(b, text_, *, root=None, revision=None, repo=None, submission=None):
    body = {"request": f"@planejador {text_}", "targets": [b.coordinator], "submission_id": submission or str(uuid4())}
    if root:
        body.update(planner_root=str(root), planner_revision=revision)
    if repo:
        body["repo"] = repo
    return await b.http.post(f"{b.prefix}/rooms/{b.room}/chat", json=body)


async def queued(b, root):
    """Filhos ainda sem resposta, com o pedido que foi ao Mac."""
    async with b.db.get_session() as session:
        rows = await session.execute(text("""
            SELECT t.id, t.title, a.payload FROM crew_task t
            JOIN crew_assignment a ON (a.user_id, a.task_id) = (t.user_id, t.id)
            WHERE t.user_id = :user_id AND t.root_id = :root AND t.recipe = 'panel_answer' AND a.status = 'queued'
            ORDER BY t.title
        """), {**b.store.user, "root": root})
        return [dict(row) for row in rows.mappings()]


async def deliver(b, child, answer, status="delivered"):
    async with b.db.get_session() as session:
        await session.execute(text("""
            UPDATE crew_assignment SET status = :status, result = CAST(:result AS jsonb), started_at = now()
            WHERE user_id = :user_id AND task_id = :child
        """), {**b.store.user, "child": child, "status": status, "result": json.dumps({"answer": answer})})
        await session.commit()


async def work(b, root):
    response = await b.http.get(f"{b.prefix}/tasks/{root}/execution")
    assert response.status_code == 200, response.text
    return response.json()


async def messages(b, root):
    async with b.db.get_session() as session:
        rows = await session.execute(text("""
            SELECT text FROM crew_message WHERE user_id = :user_id AND task_id = :root ORDER BY at
        """), {**b.store.user, "root": root})
        return list(rows.scalars())


@pytest.mark.asyncio
async def test_pedido_de_plano_chega_a_entrega_sem_cliques_e_sem_memoria(bancada):
    b = bancada
    created = await chat(b, "Monte um plano para o cancelamento do navegador remoto.")
    assert created.status_code == 201, created.text
    root = UUID(created.json()["id"])
    await planner_run.advance(b.store)
    child, = await queued(b, root)
    payload = child["payload"]
    assert payload["step"]["zion_read"] is False
    assert "Planejar o cancelamento do navegador remoto" in payload["request"]
    assert "INSTRUÇÃO DO PERFIL" not in payload["request"]
    assert (await work(b, root))["planner"]["status"] == "running"

    await deliver(b, child["id"], consolidation())
    await planner_run.advance(b.store)
    final = await work(b, root)
    assert final["planner"]["status"] == "delivered"
    run = final["planner_run"]
    assert run["plan"]["ready"] and not run["plan"]["aprovado"]
    assert "parar o serviço remoto" in run["plan"]["proposta"]
    assert run["nodes"] == [{"key": "plano", "status": "gravado", "attempts": 1, "volta": 0, "motivo": None}]
    assert [event["kind"] for event in run["events"]] == ["marco", "entrega"]
    assert not run["escrita_liberada"]
    assert run["records"] == []
    assert [call[1] for call in b.host_calls] == ["crew.panel.inspect"]
    stage = (await b.http.get(f"{b.prefix}/stages/{final['planner']['stage_id']}")).json()
    assert stage["status"] == "aguardando_aprovacao" and stage["revision"] == 2
    texts = await messages(b, root)
    assert len(texts) == 1 and texts[0].startswith("Plano pronto.")
    await planner_run.advance(b.store)
    assert len(await messages(b, root)) == 1


@pytest.mark.asyncio
async def test_objecao_longa_continua_aberta_apos_reinicio_e_chega_inteira(bancada):
    b = bancada
    b.graphs.append(lambda data: {"title": "Plano com conferência", "carta": CARTA, "independent_review": False,
                                  "nodes": [{**node(b.members, "proposta", "claude"), "reads_repo": True},
                                            node(b.members, "auditoria", "codex", ("proposta",), "conferir"),
                                            node(b.members, "plano", "claude", ("proposta", "auditoria"),
                                                 "consolidar")]})
    root = UUID((await chat(b, "Monte o plano do cancelamento com auditoria.", repo="neo")).json()["id"])
    await planner_run.advance(b.store)
    child, = await queued(b, root)
    assert child["payload"]["repo"]["name"] == "neo"
    assert "parte dos dados é aceita e outra parte é recusada" in child["payload"]["request"]
    await deliver(b, child["id"], json.dumps({
        "desenho": "Parar o serviço remoto e conferir o recibo.", "janela_de_corrida": "Entre cancelar e entregar.",
        "custo": "Baixo.", "modo_de_falha": "Recibo parcial aceito.", "reversao": "Desligar a flag.",
        "criterios_atendidos": [{"id": "C1", "atende": True, "como": "Confere o recibo parcial."}]}))
    await planner_run.advance(b.store)
    child, = await queued(b, root)
    assert "Parar o serviço remoto e conferir o recibo." in child["payload"]["request"]
    evidence = ("Leitura do fluxo de cancelamento. " * 40)[:1500] + LONG_TAIL
    assert len(evidence) > 1200 and evidence.index(LONG_TAIL) > 1200
    await deliver(b, child["id"], json.dumps({"escopo": "Cancelamento e recibo.", "achados": [{
        "padrao": "recibo parcial", "alvo": "runner_browser.py: cancelar", "gravidade": "alta",
        "evidencia": evidence, "criterio": "C1"}]}))
    await planner_run.advance(b.store)

    # Reinício do Core: outra conexão, outro executor, nada em memória.
    await b.db.engine.dispose()
    restarted = ExecutionStore(AsyncPostgresClient(b.dsn), b.store.user["user_id"])
    b.store.db = restarted.db
    b.db = restarted.db
    stage_id = (await work(b, root))["planner"]["stage_id"]
    achado = next(item for item in (await StageStore(restarted.db, restarted.user["user_id"]).get(UUID(stage_id)))
                  ["items"] if item["kind"] == "achado")
    assert achado["status"] == "aberto" and achado["evidencia"].endswith(LONG_TAIL)
    await planner_run.advance(restarted)
    child, = await queued(b, root)
    assert LONG_TAIL in child["payload"]["request"]
    assert "completude e a contagem de itens concluídos" in child["payload"]["request"]

    # Sem responder ao achado, a consolidação é recusada e volta ao bot com o motivo.
    await deliver(b, child["id"], consolidation())
    await planner_run.advance(restarted)
    child, = await queued(b, root)
    assert "faltam runner_browser.py: cancelar" in child["payload"]["request"]
    plan = "Plano: parar o serviço remoto e recusar item depois do cancelamento."
    await deliver(b, child["id"], consolidation(plan, [{
        "achado": str(achado["id"]), "decisao": "incorporado", "trecho": "recusar item depois do cancelamento",
        "justificativa": "O plano trata o recibo parcial."}]))
    await planner_run.advance(restarted)
    final = await work(b, root)
    assert final["planner"]["status"] == "delivered"
    stage = (await b.http.get(f"{b.prefix}/stages/{stage_id}")).json()
    closed = next(item for item in stage["items"] if item["id"] == str(achado["id"]))
    assert closed["status"] == "aceito"
    assert any(item["kind"] == "resposta" and item["responde_a"] == str(achado["id"]) for item in stage["items"])
    nodes = {item["key"]: item for item in final["planner_run"]["nodes"]}
    assert nodes["plano"]["attempts"] == 2


@pytest.mark.asyncio
async def test_bloqueante_nao_sai_por_bot_reabre_a_consolidacao_e_pede_decisao(bancada):
    b = bancada
    b.graphs.append(lambda data: {"title": "Plano revisado", "carta": CARTA, "independent_review": True,
                                  "nodes": [node(b.members, "plano", "claude", op="consolidar"),
                                            node(b.members, "revisao", "codex", ("plano",), "conferir")]})
    root = UUID((await chat(b, "Monte o plano com revisão independente.")).json()["id"])
    await planner_run.advance(b.store)
    child, = await queued(b, root)
    await deliver(b, child["id"], consolidation())
    await planner_run.advance(b.store)
    child, = await queued(b, root)
    assert "Plano consolidado (revisão 2)" in child["payload"]["request"]
    await deliver(b, child["id"], json.dumps({"escopo": "Plano consolidado.", "achados": [{
        "padrao": "efeito remoto", "alvo": "plano: cancelamento", "gravidade": "bloqueante",
        "evidencia": "O plano não confere se o serviço remoto parou.", "criterio": "C1"}]}))
    await planner_run.advance(b.store)
    run = (await work(b, root))["planner_run"]
    assert {item["key"]: item["volta"] for item in run["nodes"]} == {"plano": 1, "revisao": 1}
    child, = await queued(b, root)
    stage_id = (await work(b, root))["planner"]["stage_id"]
    achado = next(item for item in (await b.http.get(f"{b.prefix}/stages/{stage_id}")).json()["items"]
                  if item["kind"] == "achado")
    dismiss = {"achado": achado["id"], "decisao": "falso_positivo", "trecho": "", "justificativa": "Não vale."}
    await deliver(b, child["id"], consolidation(answers=[dismiss]))
    await planner_run.advance(b.store)
    child, = await queued(b, root)
    assert "um achado bloqueante só sai incorporado ou com precisa_decisao" in child["payload"]["request"]
    await deliver(b, child["id"], consolidation(answers=[{**dismiss, "decisao": "precisa_decisao",
                                                          "justificativa": "Depende de produto."}]))
    await planner_run.advance(b.store)
    child, = await queued(b, root)
    await deliver(b, child["id"], json.dumps({"escopo": "Plano consolidado.", "achados": []}))
    await planner_run.advance(b.store)
    pending = await work(b, root)
    assert pending["planner"]["status"] == "awaiting"
    assert pending["planner"]["next_return"]["estado"] == "pendencia"
    assert pending["planner"]["next_return"]["causa"] == "achados"
    assert not pending["planner_run"]["plan"]["ready"]

    # O dono decide o risco em Etapas; o Core segue sozinho até a entrega.
    item = next(item for item in (await b.http.get(f"{b.prefix}/stages/{stage_id}")).json()["items"]
                if item["id"] == achado["id"])
    decided = await b.http.patch(f"{b.prefix}/stages/{stage_id}/items/{achado['id']}", json={
        "version": item["version"], "status": "recusado", "motivo_recusa": "risco_aceito"})
    assert decided.status_code == 200, decided.text
    await planner_run.advance(b.store)
    assert (await work(b, root))["planner"]["status"] == "delivered"


@pytest.mark.asyncio
async def test_aprovacao_por_hash_e_revisao_antiga_nao_libera_escrita(bancada):
    b = bancada
    question = "Planeje e implemente no repositório da sala, pare para eu aprovar o plano."
    b.intake.append({"saida": "implementacao", "pergunta": "nenhuma", "autorizacoes": [
        {"acao": "escrever", "alvo": "neo", "trecho": "implemente no repositório da sala"}],
        "retornos": [{"efeito": "aguardar", "momento": "depois", "condicao": "plano_pronto", "alcance": "trabalho",
                      "trecho": "pare para eu aprovar o plano"}]})
    root = UUID((await chat(b, question)).json()["id"])
    await planner_run.advance(b.store)
    child, = await queued(b, root)
    await deliver(b, child["id"], consolidation())
    await planner_run.advance(b.store)
    waiting = await work(b, root)
    assert waiting["planner"]["status"] == "awaiting"
    assert waiting["planner"]["next_return"]["estado"] == "aguardando_aprovacao"
    assert not waiting["planner_run"]["escrita_liberada"]
    assert (await chat(b, "continue", root=root, revision=waiting["planner"]["revision"])).status_code == 409

    stale = await chat(b, "aprove o plano", root=root, revision=waiting["planner"]["revision"] - 1)
    assert stale.status_code == 409, stale.text
    submission = str(uuid4())
    approved = await chat(b, "aprove o plano", root=root, revision=waiting["planner"]["revision"], submission=submission)
    assert approved.status_code == 200, approved.text
    notices = approved.json()["command_notices"]
    assert [(item["from_owner"], item["body"]) for item in notices] == [
        (True, "@planejador aprove o plano"), (False, "Plano aprovado."),
    ]
    resent = await chat(b, "aprove o plano", root=root, revision=waiting["planner"]["revision"], submission=submission)
    assert resent.status_code == 200
    assert resent.json()["command_notices"] == notices
    await planner_run.advance(b.store)
    after = await work(b, root)
    assert after["planner_run"]["plan"]["aprovado"] and after["planner_run"]["escrita_liberada"]
    assert after["planner"]["next_return"]["estado"] == "implementacao_pendente"
    assert after["planner"]["status"] == "running"

    # Um ajuste muda o plano: a aprovação anterior vale só para o hash antigo.
    stage_id = UUID(after["planner"]["stage_id"])
    stages = StageStore(b.db, b.store.user["user_id"])
    current = await stages.get(stage_id)
    await stages.revise(stage_id, base_revision=current["revision"], created_by="bot:teste",
                        proposta=current["current"]["proposta"] + "\n\nAjuste técnico.", root_id=root)
    changed = (await work(b, root))["planner_run"]
    assert not changed["escrita_liberada"]


@pytest.mark.asyncio
async def test_gravacao_so_depois_da_acao_do_dono_com_hashes_conferidos(bancada, monkeypatch):
    b = bancada
    root = UUID((await chat(b, "Monte um plano para o cancelamento.", repo="neo")).json()["id"])
    await planner_run.advance(b.store)
    child, = await queued(b, root)
    await deliver(b, child["id"], consolidation())
    await planner_run.advance(b.store)
    await planner_run.process_records(b.store, b.zion)
    assert (await work(b, root))["planner_run"]["records"] == []
    assert "crew.plan.record" not in [call[1] for call in b.host_calls]

    room = f"{b.prefix}/rooms/{b.room}"
    thread, = (await b.http.get(f"{room}/threads")).json()["threads"]
    res = await b.http.patch(f"{room}/settings", json={"coordinator_routing": True})
    assert res.status_code == 200, res.text
    message = {"request": "grave o plano", "thread_id": thread["id"], "planner_root": str(root),
               "submission_id": str(uuid4())}
    recorded = await b.http.post(f"{room}/chat", json=message)
    assert recorded.status_code == 200, recorded.text
    notices = recorded.json()["command_notices"]
    assert [item["body"] for item in notices] == ["grave o plano", "A gravação do plano está na fila."]
    rows = (await work(b, root))["planner_run"]["records"]
    assert len(rows) == 1 and rows[0]["status"] == "pendente"

    async def failing_host(*_args):
        raise RuntimeError("Destino de teste indisponível.")

    with monkeypatch.context() as patch:
        patch.setattr(planner_run, "host_request", failing_host)
        for _ in range(planner_run.ajustes().crew_stage.planner_record_attempts):
            await planner_run.process_records(b.store, b.zion)
    failed, = (await work(b, root))["planner_run"]["records"]
    assert failed["status"] == "falhou"
    resent = await b.http.post(f"{room}/chat", json=message)
    assert resent.status_code == 200 and resent.json()["command_notices"] == notices
    assert (await work(b, root))["planner_run"]["records"][0]["status"] == "falhou"
    retry = await b.http.post(f"{room}/chat", json={**message, "submission_id": str(uuid4())})
    assert retry.status_code == 200, retry.text
    queued_record, = (await work(b, root))["planner_run"]["records"]
    assert queued_record["status"] == "pendente" and queued_record["id"] == failed["id"]
    await planner_run.process_records(b.store, b.zion)
    row, = (await work(b, root))["planner_run"]["records"]
    assert row["status"] == "gravado", row
    path = row["destinos"]["path"]
    assert path.startswith("docs/oficina-planos/") and path.endswith(f"-{str(root)[:8]}.md")
    written = (b.tmp / path).read_bytes()
    assert hashlib.sha256(written).hexdigest() == row["content_hash"] == row["result"]["zion_sha256"]
    assert b"parar o servi" in written
    call = next(call for call in b.host_calls if call[1] == "crew.plan.record")
    assert call[2]["repo"]["name"] == "neo" and call[2]["zion"]["title"]
    timeline = (await b.http.get(f"{room}/threads/{thread['id']}/notices")).json()["notices"]
    bodies = [item["body"] for item in timeline if item["standalone"]]
    assert bodies.count("grave o plano") == 2
    assert any("Destino de teste indisponível." in body for body in bodies)
    assert "Plano gravado e conferido no destino pedido." in bodies


@pytest.mark.asyncio
async def test_prova_reprocessada_gera_um_unico_evento(bancada):
    b = bancada
    b.graphs.append(lambda data: {"title": "Plano com conferência", "carta": CARTA, "independent_review": False,
                                  "nodes": [node(b.members, "auditoria", "codex", op="conferir"),
                                            node(b.members, "plano", "claude", ("auditoria",), "consolidar")]})
    root = UUID((await chat(b, "Monte o plano com auditoria.")).json()["id"])
    await planner_run.advance(b.store)
    child, = await queued(b, root)
    await deliver(b, child["id"], json.dumps({"escopo": "Fluxo.", "achados": [
        {"padrao": "recibo parcial", "alvo": "a.py", "gravidade": "alta", "evidencia": "linha 1", "criterio": "C1"},
        {"padrao": "log", "alvo": "b.py", "gravidade": "baixa", "evidencia": "linha 2", "criterio": None}]}))
    await planner_run.advance(b.store)
    child, = await queued(b, root)
    stage_id = (await work(b, root))["planner"]["stage_id"]
    items = {item["alvo"]: item for item in (await b.http.get(f"{b.prefix}/stages/{stage_id}")).json()["items"]
             if item["kind"] == "achado"}
    await deliver(b, child["id"], consolidation("Plano: tratar o recibo parcial.", [
        {"achado": items["a.py"]["id"], "decisao": "incorporado", "trecho": "tratar o recibo parcial",
         "justificativa": "Entra no plano."},
        {"achado": items["b.py"]["id"], "decisao": "fora_do_escopo", "trecho": "", "justificativa": "Log."}]))
    await planner_run.advance(b.store)

    async def item(alvo):
        stage = (await b.http.get(f"{b.prefix}/stages/{stage_id}")).json()
        return next(entry for entry in stage["items"] if entry["alvo"] == alvo)

    prova = {"tipo": "teste", "teste": "tests/test_cancel.py::test_recibo", "commit": "abc1234",
             "antes": "falha", "depois": "passa"}
    for _ in range(2):
        current = await item("a.py")
        response = await b.http.patch(f"{b.prefix}/stages/{stage_id}/items/{current['id']}",
                                      json={"version": current["version"], "prova": prova})
        assert response.status_code == 200, response.text
    events = (await b.http.get(f"{b.prefix}/stages/proof-events")).json()["events"]
    assert len(events) == 1
    assert events[0]["payload"]["kind"] == "achado_comprovado"
    assert events[0]["payload"]["autor_bot_id"] == b.members["codex"]

    refused = await item("b.py")
    assert refused["status"] == "recusado"
    response = await b.http.patch(f"{b.prefix}/stages/{stage_id}/items/{refused['id']}",
                                  json={"version": refused["version"], "prova": prova})
    assert response.status_code == 409
    current = await item("a.py")
    weak = await b.http.patch(f"{b.prefix}/stages/{stage_id}/items/{current['id']}",
                              json={"version": current["version"], "prova": {**prova, "antes": "passa"}})
    assert weak.status_code == 422
    unverified = await b.http.patch(f"{b.prefix}/stages/{stage_id}/items/{current['id']}", json={
        "version": current["version"], "prova": {"tipo": "falha", "referencia": "fai_20261211_tucp"}})
    assert unverified.status_code == 422
    measured = await b.http.patch(f"{b.prefix}/stages/{stage_id}/items/{current['id']}", json={
        "version": current["version"], "prova": {"tipo": "medicao", "referencia": "diário P5", "metodo": "régua",
                                                 "antes": "3 aceites", "depois": "0 aceites"}})
    assert measured.status_code == 200, measured.text
    assert len((await b.http.get(f"{b.prefix}/stages/proof-events")).json()["events"]) == 2


@pytest.mark.asyncio
async def test_pausa_pelo_chat_impede_novo_despacho(bancada):
    b = bancada
    root = UUID((await chat(b, "Monte um plano.")).json()["id"])
    assert (await chat(b, "pause")).json()["status"] == "paused"
    await planner_run.advance(b.store)
    assert await queued(b, root) == []
    assert (await chat(b, "retome")).json()["status"] == "proposed"
    await planner_run.advance(b.store)
    assert len(await queued(b, root)) == 1
    started = datetime.now(timezone.utc)
    assert started


async def build_rows(b, root):
    return await b.store._list("""
        SELECT a.*, t.room_id, t.recipe, t.approval, t.trust, t.origin, t.owner_agent_id,
               'etapa' AS zion_domain
        FROM crew_assignment a JOIN crew_task t ON (t.user_id, t.id) = (a.user_id, a.task_id)
        WHERE t.root_id = :root AND a.user_id = :user_id AND t.recipe = 'planner_build'
        ORDER BY t.created_at, a.attempt
    """, root=root)


async def start_build(b, *, pause_migration=False):
    question = "Planeje e implemente no repositório da sala."
    points = []
    if pause_migration:
        question += " Pare antes de aplicar a migração."
        points.append({"efeito": "aguardar", "momento": "antes", "condicao": "migrar", "alcance": "trabalho",
                       "trecho": "Pare antes de aplicar a migração"})
    b.intake.append({"saida": "implementacao", "pergunta": "nenhuma", "autorizacoes": [
        {"acao": "escrever", "alvo": "neo", "trecho": "implemente no repositório da sala"}], "retornos": points})
    created = await chat(b, question)
    assert created.status_code == 201, created.text
    root = UUID(created.json()["id"])
    await planner_run.advance_root(b.store, root)
    child, = await queued(b, root)
    await deliver(b, child["id"], consolidation())
    await planner_run.advance_root(b.store, root)
    await planner_run.advance_root(b.store, root)
    return root


def candidate(row, head):
    return {"worktree": f"/tmp/isolado/{row['task_id']}", "base_sha": row["base_sha"], "head_sha": head,
            "branch": f"crew/{row['task_id']}", "provider_session_id": "writer", "zion_session_id": None,
            "checkpoint_at": None, "tree_stopped": True, "git_diff_check": True}


async def receive(b, root, monkeypatch, status, result, *, reconnect=False):
    row = (await build_rows(b, root))[-1]
    if row["status"] == "queued":
        assert await b.store.claim(row, Crew(enabled=True))
        row = (await build_rows(b, root))[-1]

    async def journal(_, action, cursor):
        assert action in ("crew.status", "crew.stop") and cursor["assignment_id"] == str(row["id"])
        return {"status": status, "events": [{"kind": status, "seq": row["last_seq"] + 1}],
                "last_seq": row["last_seq"] + 1, "result": result}

    if reconnect:
        async def lost(*_):
            raise execution.DeviceTimeout
        monkeypatch.setattr(execution, "host_request", lost)
        await execution.reconcile(b.store, row, b.zion, Crew(enabled=True))
        row = (await build_rows(b, root))[-1]
        assert row["status"] == "unknown"
        await planner_run.advance_root(b.store, root)
        assert (await build_rows(b, root))[-1]["id"] == row["id"]
    monkeypatch.setattr(execution, "host_request", journal)
    await execution.reconcile(b.store, row, b.zion, Crew(enabled=True))
    await planner_run.advance_root(b.store, root)


def suite_receipt(row, *, passed):
    step = row["payload"]["step"]
    return {
        "tree_stopped": True, "head_sha": step["candidate"]["head_sha"], "source": step["source"],
        "suite_sha": row["payload"]["approval"]["external_checks"]["suite_sha"],
        **({"passed": 1, "commands": ["exit 0: ./test.sh"]} if passed
           else {"failed_command": 1, "exit_code": 1, "command": "./test.sh"}),
    }


def reviewed(head, evidence):
    return {"tree_stopped": True, "provider_session_id": "reviewer", "zion_session_id": None, "verdict_json":
            json.dumps({"verdict": "approve", "head_sha": head, "changes": [], "criteria": evidence})}


async def pilot_correction(b, *, review=False, writer="claude", reviewer="claude", criteria=True, auth=True,
                           optional=False, submission=None):
    path = f"{b.prefix}/rooms/{b.room}"
    settings = await b.http.patch(f"{path}/settings", json={"coordinator_routing": True,
                                                          "coordinator_tests_optional": optional})
    assert settings.status_code == 200
    b.zion_records["tsk_20261220_caso"] = {
        "id": "tsk_20261220_caso", "kind": "task", "domain": "etapa", "title": "CASO-01: Recibo do teste",
        "body": "## Critérios de aceite\n- O recibo inclui o SHA testado." if criteria else "A definir.",
    }
    b.interpretations.append({"fluxo": "corrigir_e_revisar" if review else "corrigir", "consultados": [],
                              "executor": writer if review else None, "revisor": reviewer if review else None,
                              "referencia": "CASO-01", "pedido_ambiguo": False, "trecho_sintese": None})
    scope = " no repositório da sala" if auth else ""
    action = f"corrigir o CASO-01{scope}" if review else f"corrija o CASO-01{scope}"
    b.intake.append({"saida": "implementacao", "pergunta": "nenhuma", "retornos": [], "autorizacoes": [
        {"acao": "escrever", "alvo": "neo", "trecho": action},
    ] if auth else []})
    message = (f"Peça ao @{writer} para {action} e ao @{reviewer} para revisar." if review
               else f"@{writer}, {action}.")
    return await b.http.post(f"{path}/chat", json={
        "request": message, "submission_id": submission or str(uuid4()),
    })


@pytest.mark.asyncio
@pytest.mark.parametrize("optional", [False, True])
async def test_caso_01_entrega_correcao_simples(bancada, monkeypatch, optional):
    b = bancada
    if optional:
        b.preview.pop("external_checks")
    key = str(uuid4())
    created = await pilot_correction(b, optional=optional, submission=key)
    assert created.status_code == 201, created.text
    root = UUID(created.json()["id"])
    repeat = await pilot_correction(b, optional=optional, submission=key)
    assert repeat.status_code == 200 and repeat.json()["id"] == str(root)
    await asyncio.gather(planner_run.advance_root(b.store, root), planner_run.advance_root(b.store, root))
    first, = await build_rows(b, root)
    await receive(b, root, monkeypatch, "candidate", candidate(first, "e" * 40), reconnect=True)
    if not optional:
        test = (await build_rows(b, root))[-1]
        assert test["payload"]["step"]["kind"] == "verify"
        await receive(b, root, monkeypatch, "tested", suite_receipt(test, passed=True))
    out = await work(b, root)
    assert out["planner"]["status"] == "delivered" and out["planner_run"]["implementacao"]["review"] is None
    assert len(await build_rows(b, root)) == (1 if optional else 2)
    final, = [event for event in out["planner_run"]["events"] if event["kind"] == "entrega"]
    assert final["payload"]["head_sha"] == "e" * 40
    assert final["payload"]["zion"] == {"ticket": "tsk_20261220_caso", "implementacao": None, "checkpoint": None}
    assert final["payload"]["tests"].get("estado" if optional else "passed") == ("sem_suite" if optional else 1)


@pytest.mark.asyncio
async def test_caso_01_inverte_papeis_passa_referencias_e_retesta_ajuste(bancada, monkeypatch):
    b = bancada
    await b.store.set_permission_profile(UUID(b.members["codex"]), 0, "writer", "codex")
    created = await pilot_correction(b, writer="codex", review=True)
    assert created.status_code == 201, created.text
    root = UUID(created.json()["id"])
    head, revised = "e" * 40, "f" * 40
    await planner_run.advance_root(b.store, root)
    first, = await build_rows(b, root)
    assert str(first["agent_id"]) == b.members["codex"]
    assert first["payload"]["planner"]["correction"]["roles"]["writer"]["provider"] == "codex"
    ts = "2026-12-20T01:02:03+00:00"
    await receive(b, root, monkeypatch, "candidate", {
        **candidate(first, head), "zion_session_id": "ses_20261220_impl", "checkpoint_at": ts,
    })
    test = (await build_rows(b, root))[-1]
    assert test["payload"]["step"]["kind"] == "verify"

    # Reabrir o agendador a partir do banco entre implementação e revisão.
    b.store = ExecutionStore(b.db, b.store.user["user_id"])
    await receive(b, root, monkeypatch, "tested", suite_receipt(test, passed=True))
    review = (await build_rows(b, root))[-1]
    assert str(review["agent_id"]) == b.members["claude"]
    assert review["payload"]["planner"]["test_source"] == str(test["id"])
    assert "ses_20261220_impl" in review["payload"]["request"] and ts in review["payload"]["request"]
    await receive(b, root, monkeypatch, "reviewed", {
        **reviewed(head, {}), "zion_session_id": "ses_20261220_revi", "checkpoint_at": ts,
        "verdict_json": json.dumps({"verdict": "changes_requested", "head_sha": head,
                                    "changes": ["Inclua o SHA no recibo."], "criteria": {}}),
    })
    fix = (await build_rows(b, root))[-1]
    assert str(fix["agent_id"]) == b.members["codex"]
    assert "ses_20261220_revi" in fix["payload"]["request"]
    await receive(b, root, monkeypatch, "candidate", candidate(fix, revised))
    second_test = (await build_rows(b, root))[-1]
    await receive(b, root, monkeypatch, "tested", suite_receipt(second_test, passed=True))
    second_review = (await build_rows(b, root))[-1]
    assert second_review["payload"]["planner"]["test_source"] == str(second_test["id"])
    await receive(b, root, monkeypatch, "reviewed", reviewed(revised, {"C1": "Recibo testado."}))
    out = await work(b, root)
    assert out["planner"]["status"] == "delivered"
    assert out["planner_run"]["implementacao"]["head_sha"] == revised
    attempts = await build_rows(b, root)
    assert [row["payload"].get("step", {}).get("kind", "build") for row in attempts] == [
        "build", "verify", "review", "correct", "verify", "review",
    ]
    threads = (await b.http.get(f"{b.prefix}/rooms/{b.room}/threads")).json()["threads"]
    thread, = [item["id"] for item in threads if item["is_default"]]
    details = (await b.http.get(f"{b.prefix}/tasks/{root}/details", params={"thread_id": thread})).json()
    verified = [step for step in details["steps"] if step["title"] == "Verificação"]
    assert [step["repeated"] for step in verified] == [False, True]
    assert verified[-1]["evidence"]["head"] == revised


@pytest.mark.asyncio
@pytest.mark.parametrize(("options", "reason"), [
    ({"criteria": False}, "criterios"),
    ({"auth": False}, "alvo"),
    ({"writer": "codex"}, "executor"),
    ({"review": True}, "autorrevisao"),
])
async def test_caso_01_esclarece_antes_de_despachar(bancada, options, reason):
    b = bancada
    created = await pilot_correction(b, **options)
    assert created.status_code == 201, created.text
    data = created.json()
    assert data["agreement"]["pergunta"] == reason and not data["agreement"]["autorizacoes"]
    root = UUID(data["id"])
    await planner_run.advance_root(b.store, root)
    assert await build_rows(b, root) == []


@pytest.mark.asyncio
async def test_caso_01_aguarda_cota_sem_duplicar_tentativa(bancada, monkeypatch):
    from datetime import timedelta

    b = bancada
    created = await pilot_correction(b)
    assert created.status_code == 201, created.text
    root = UUID(created.json()["id"])
    await planner_run.advance_root(b.store, root)
    first, = await build_rows(b, root)

    async def quota(level):
        until = datetime.now(timezone.utc) + timedelta(minutes=5)
        async with b.store.db.get_session() as session:
            await session.execute(text("""
                UPDATE crew_account SET quota = CAST(:quota AS jsonb), checked_at = now()
                WHERE user_id = :user_id AND id = :account
            """), {**b.store.user, "account": first["account_id"],
                   "quota": json.dumps([{"used_pct": level, "resets_at": until.isoformat()}])})
            await session.commit()

    await quota(99)
    assert await b.store.claim(first, Crew(enabled=True)) is None
    await planner_run.advance_root(b.store, root)
    rows = await build_rows(b, root)
    assert len(rows) == 1 and rows[0]["id"] == first["id"] and rows[0]["status"] == "queued"
    assert (await work(b, root))["planner_run"]["implementacao"]["quota"]["provider"] == "claude"
    await quota(0)
    assert await b.store.claim(first, Crew(enabled=True))
    await receive(b, root, monkeypatch, "candidate", candidate(first, "e" * 40))


@pytest.mark.asyncio
async def test_caso_01_mostra_acordo_para_confirmar_workspace(bancada, monkeypatch):
    b = bancada

    async def links(*_args, **_kwargs):
        return [{"kind": "git_repo", "name": "neo"}]

    monkeypatch.setattr(planner_build.workspace, "room_links", links)
    created = await pilot_correction(b)
    assert created.status_code == 201, created.text
    root = UUID(created.json()["id"])
    await planner_run.advance_root(b.store, root)
    result = await work(b, root)
    assert result["planner_run"]["plan"]["ready"]
    assert result["planner"]["next_return"]["causa"] == "workspace"
    assert await build_rows(b, root) == []


@pytest.mark.asyncio
async def test_detalhes_reabrem_pedido_antigo_no_mesmo_fio(bancada, monkeypatch):
    b = bancada
    first = await pilot_correction(b)
    second = await pilot_correction(b, criteria=False)
    assert first.status_code == second.status_code == 201
    older, newer = (UUID(response.json()["id"]) for response in (first, second))
    room = f"{b.prefix}/rooms/{b.room}"
    threads = (await b.http.get(f"{room}/threads")).json()["threads"]
    thread, = [t["id"] for t in threads if t["is_default"]]
    other = (await b.http.post(f"{room}/threads", json={"title": "Outro fio"})).json()["id"]

    async def details(root, scope=thread):
        return await b.http.get(f"{b.prefix}/tasks/{root}/details", params={"thread_id": scope})

    await planner_run.advance_root(b.store, older)
    live = (await details(older)).json()
    assert live["status"] == "running" and live["id"] == str(older)
    assert [step["id"] for step in live["steps"] if step["status"] == "queued"]
    blocked = (await details(newer)).json()
    assert blocked["id"] == str(newer) and blocked["references"][0]["required"]
    assert "critérios" in blocked["block"]
    assert (await details(older, other)).status_code == 404

    # O executor avança sem o painel e a seleção antiga volta com o estado persistido.
    writer, = await build_rows(b, older)
    await receive(b, older, monkeypatch, "candidate", {
        **candidate(writer, "e" * 40), "zion_session_id": "ses_20261220_impl",
        "checkpoint_at": "2026-12-20T01:02:03+00:00",
    })
    test = (await build_rows(b, older))[-1]
    await receive(b, older, monkeypatch, "tested", suite_receipt(test, passed=True))
    previous = (await details(older)).json()
    assert previous["status"] == "delivered"
    assert [step["title"] for step in previous["steps"]] == ["Acordo do pedido", "Implementação", "Verificação", "Entrega"]
    assert previous["steps"][1]["prompt"]["version"] == "oficina.build.1"
    assert previous["steps"][2]["evidence"]["tests_passed"] == 1
    assert previous["references"][-1]["id"] == "ses_20261220_impl"
    assert previous["references"][-1]["checkpoint"]
    assert await build_rows(b, newer) == []

    endpoint = f"{b.prefix}/tasks/{older}/details/zion"
    record = "tsk_20261220_caso"
    b.zion_records[record]["body"] += "\napi_key=synthetic-secret-tag"
    resolved = await b.http.post(endpoint, json={"thread_id": thread, "record": record})
    assert resolved.status_code == 200 and "synthetic-secret-tag" not in resolved.text
    session = previous["references"][-1]["id"]
    b.zion_records[session] = {"id": session, "domain": "etapa", "status": "done", "checkpoints": [
        {"at": previous["references"][-1]["checkpoint"], "done": ["Marcado no recibo."], "verify": []},
    ]}
    session_details = await b.http.post(endpoint, json={"thread_id": thread, "record": session})
    assert session_details.json()["checkpoint"]["done"] == ["Marcado no recibo."]
    assert (await b.http.post(endpoint, json={"thread_id": thread, "record": "fai_20261220_fake"})).status_code == 404
    b.zion_records[record]["domain"] = "outra"
    assert (await b.http.post(endpoint, json={"thread_id": thread, "record": record})).status_code == 404
    notices = (await b.http.get(f"{room}/threads/{thread}/notices")).json()["notices"]
    bodies = [notice["body"] for notice in notices if notice["root_id"] == str(older)]
    assert any("Pedido registrado" in body for body in bodies)
    assert any("Testes aprovados" in body for body in bodies)
    assert any("Implementação testada" in body for body in bodies)


@pytest.mark.asyncio
@pytest.mark.parametrize("pause_migration", [False, True])
async def test_implementacao_corrige_teste_e_so_entrega_sha_revisado(bancada, monkeypatch, pause_migration):
    b = bancada
    root = await start_build(b, pause_migration=pause_migration)
    first, = await build_rows(b, root)
    assert first["payload"]["planner"]["criteria"] == ["C1"]
    await receive(b, root, monkeypatch, "candidate", candidate(first, "e" * 40), reconnect=True)
    test = (await build_rows(b, root))[-1]
    assert test["payload"]["step"]["kind"] == "verify"
    await receive(b, root, monkeypatch, "tested", suite_receipt(test, passed=False))
    correct = (await build_rows(b, root))[-1]
    assert correct["payload"]["step"]["kind"] == "correct" and correct["task_id"] == first["task_id"]
    assert "saída 1" in correct["payload"]["step"]["changes"][0]
    await receive(b, root, monkeypatch, "candidate", candidate(correct, "f" * 40))
    test = (await build_rows(b, root))[-1]
    await receive(b, root, monkeypatch, "tested", suite_receipt(test, passed=True))
    review = (await build_rows(b, root))[-1]
    assert review["agent_id"] != first["agent_id"] and review["payload"]["planner"]["test_source"] == str(test["id"])
    assert f"commit {'f' * 40}" in review["payload"]["request"]
    if pause_migration:
        assert "parar antes de aplicar a migração" in review["payload"]["request"]
    assert (await work(b, root))["planner"]["status"] == "running"
    await receive(b, root, monkeypatch, "reviewed", reviewed("f" * 40, {"C1": "test.sh verifica o recibo parcial"}))
    out = await work(b, root)
    assert out["planner_run"]["implementacao"]["head_sha"] == "f" * 40
    assert out["planner_run"]["implementacao"]["tests"]["passed"] == 1
    assert out["planner_run"]["implementacao"]["review"]["criteria"]["C1"]
    if pause_migration:
        assert out["planner"]["status"] == "awaiting"
        assert "antes de aplicar a migração" in out["planner"]["next_return"]["mensagem"]
    else:
        assert out["planner"]["status"] == "delivered"
        assert len([event for event in out["planner_run"]["events"] if event["kind"] == "entrega"]) == 1
    assert len(await build_rows(b, root)) == 5
    grants = out["planner_run"]["autorizacoes"]
    assert len(grants) == 5 and all(grant["status"] == "usada" for grant in grants)
    assert all(grant["acao"] == "escrever" and grant["origem"] == "pedido" for grant in grants)
    room = f"{b.prefix}/rooms/{b.room}"
    thread, = [item for item in (await b.http.get(f"{room}/threads")).json()["threads"] if item["is_default"]]
    details = (await b.http.get(f"{b.prefix}/tasks/{root}/details", params={"thread_id": thread["id"]})).json()
    last_review = [step for step in details["steps"] if step["title"] == "Revisão independente"][-1]
    assert last_review["prompt"]["inputs"]["Comandos de teste com saída 0"] == "1"
    url = f"{room}/threads/{thread['id']}/notices"
    notices = (await b.http.get(url)).json()["notices"]
    spoken = [notice for notice in reversed(notices) if notice["bot_message"]]
    assert spoken[0]["author_id"] == b.coordinator
    assert next(notice for notice in spoken if "Terminei a implementação" in notice["body"])["author_id"] == b.members["claude"]
    tested = next(notice for notice in spoken if notice["body"].startswith("Testes aprovados"))
    verdict = next(notice for notice in spoken if notice["body"].startswith("Revisei o commit"))
    assert tested["seq"] < verdict["seq"] and verdict["author_id"] == b.members["codex"]
    assert "`ffffffffffff`" in tested["body"] and "`ffffffffffff`" in verdict["body"]
    await planner_run.advance_root(b.store, root)
    assert (await b.http.get(url)).json()["notices"] == notices


@pytest.mark.asyncio
async def test_repo_nomeado_e_revisao_de_codigo_no_pedido_de_plano(bancada, monkeypatch):
    b = bancada
    repos = [{"name": name, "path": str(b.tmp / name)} for name in ("neo", "conta-itens")]

    async def domains(_):
        return [{"slug": "etapa", "name": "Etapa", "repos": repos}]

    monkeypatch.setattr(crew, "_domain_list", domains)
    with_review = {**simple(b.members), "independent_review": True, "nodes": [
        node(b.members, "plano", "claude", op="consolidar"),
        node(b.members, "revisao", "codex", ("plano",), "conferir"),
    ]}

    def retry(data):
        assert "Retire os nós conferir do plano" in data["recusa_anterior"]
        return simple(b.members)

    b.graphs.extend([lambda _: with_review, retry])
    created = await chat(b, "Planeje a CLI no repositório conta-itens. Depois haverá revisão independente do código.")
    assert created.status_code == 201, created.text
    assert created.json()["requested_repo"] == "conta-itens"
    assert created.json()["agreement"]["revisao_independente"] is False
    assert [item["operation"] for item in created.json()["graph"]["nodes"]] == ["consolidar"]

    b.graphs.append(lambda _: with_review)
    revised = await chat(b, "corrija o objetivo: prepare uma revisão independente do plano e depois revise o commit.",
                         root=UUID(created.json()["id"]))
    assert revised.status_code == 200, revised.text
    assert revised.json()["agreement"]["revisao_independente"] is True
    assert [item["operation"] for item in revised.json()["graph"]["nodes"]] == ["consolidar", "conferir"]


@pytest.mark.asyncio
async def test_login_pendente_retomavel_preserva_commit_e_prova(bancada, monkeypatch):
    b = bancada
    root = await start_build(b)
    writer, = await build_rows(b, root)
    head = "e" * 40
    await receive(b, root, monkeypatch, "candidate", candidate(writer, head))
    test = (await build_rows(b, root))[-1]
    await receive(b, root, monkeypatch, "tested", suite_receipt(test, passed=True))
    await receive(b, root, monkeypatch, "partial", {
        "reason": "Reconecte o Codex no perfil da Oficina neste Mac.",
        "failure_kind": "authentication_required",
    })
    assert (await work(b, root))["planner"]["next_return"]["causa"] == "autenticacao_bot"
    await planner_run.advance_root(b.store, root)
    assert len(await build_rows(b, root)) == 3

    resumed = await chat(b, "retome", root=root)
    assert resumed.status_code == 200, resumed.text
    await planner_run.advance_root(b.store, root)
    review = (await build_rows(b, root))[-1]
    assert review["attempt"] == 4 and review["payload"]["step"]["candidate"]["head_sha"] == head
    assert review["payload"]["planner"]["test_source"] == str(test["id"])
    await receive(b, root, monkeypatch, "reviewed", reviewed(head, {"C1": "O recibo foi testado."}))
    assert (await work(b, root))["planner"]["status"] == "delivered"


@pytest.mark.asyncio
async def test_planejamento_aguarda_reconexao_sem_gastar_novas_tentativas(bancada):
    b = bancada
    b.graphs.append(lambda _: {"title": "Plano simples", "carta": CARTA, "independent_review": False,
                               "nodes": [node(b.members, "plano", "codex", op="consolidar")]})
    root = UUID((await chat(b, "Monte o plano de correção.")).json()["id"])
    await planner_run.advance_root(b.store, root)
    child, = await queued(b, root)
    async with b.db.get_session() as session:
        await session.execute(text("""
            UPDATE crew_assignment SET status = 'partial', result = CAST(:result AS jsonb)
            WHERE user_id = :user_id AND task_id = :child
        """), {**b.store.user, "child": child["id"], "result": json.dumps({
            "reason": "Reconecte o Codex no perfil da Oficina neste Mac.",
            "failure_kind": "authentication_required",
        })})
        await session.commit()
    await planner_run.advance_root(b.store, root)
    out = await work(b, root)
    assert out["planner"]["status"] == "awaiting"
    assert out["planner_run"]["nodes"][0]["attempts"] == 1
    assert out["planner"]["next_return"]["mensagem"].startswith("Reconecte o Codex")
    assert (await chat(b, "retome", root=root)).status_code == 200
    await planner_run.advance_root(b.store, root)
    retried, = await queued(b, root)
    assert retried["id"] != child["id"]


@pytest.mark.asyncio
async def test_falha_do_toolchain_na_verificacao_nao_pede_alteracao_no_codigo(bancada, monkeypatch):
    b = bancada
    root = await start_build(b)
    writer, = await build_rows(b, root)
    await receive(b, root, monkeypatch, "candidate", candidate(writer, "e" * 40))
    test = (await build_rows(b, root))[-1]
    await receive(b, root, monkeypatch, "tested", {
        **suite_receipt(test, passed=False), "failure_kind": "toolchain_unavailable",
        "stderr": "xcode-select: error: sem ferramentas. api_key=segredo-de-teste",
    })
    out = await work(b, root)
    assert out["planner"]["next_return"]["causa"] == "ambiente_testes"
    assert "Command Line Tools" in out["planner_run"]["implementacao"]["tests"]["diagnostic"]
    assert "segredo-de-teste" not in json.dumps(out)
    assert len(await build_rows(b, root)) == 2


@pytest.mark.asyncio
async def test_leitura_do_acordo_apos_trava_enxerga_revisao_nova(bancada):
    b = bancada
    root = await start_build(b)
    reader_pid = asyncio.get_running_loop().create_future()
    params = {**b.store.user, "root": root}

    async def advance_after_lock():
        async with b.db.get_session() as session:
            reader_pid.set_result((await session.execute(text("SELECT pg_backend_pid()"))).scalar_one())
            return await planner_run._work(session, params, lock=True)

    async with b.db.get_session() as session:
        previous = await planner_run._work(session, params, lock=True)
        reader = asyncio.create_task(advance_after_lock())
        try:
            pid = await reader_pid
            async with asyncio.timeout(5):
                while not (await session.execute(text("SELECT cardinality(pg_blocking_pids(:pid)) > 0"),
                                                 {"pid": pid})).scalar_one():
                    await asyncio.sleep(0.01)
            await planner_run._new_agreement(session, params, previous, previous["agreement"])
            await session.commit()
            assert (await reader)["agreement_version"] == previous["agreement_version"]
        finally:
            if not reader.done():
                reader.cancel()


@pytest.mark.asyncio
@pytest.mark.parametrize("decision", ["liberar", "recusar", "revogar", "corrigir", "sql_divergente", "outro_dominio"])
async def test_retomada_da_migracao_vinculada_ao_sql_revisado(bancada, monkeypatch, decision):
    b = bancada
    target = CrewMigrationTarget(name="banco-descartavel", path="migrations/001_eventos.sql",
                                 dsn_env="CREW_MIGRATION_TEST_TARGET")
    key = "outro/neo" if decision == "outro_dominio" else "etapa/neo"
    cfg = planner_build.ajustes()
    monkeypatch.setattr(planner_build, "ajustes", lambda: cfg.model_copy(update={
        "crew_stage": cfg.crew_stage.model_copy(update={"migration_targets": {key: target}}),
    }))
    dsn = "postgresql://executor@127.0.0.1:55436/banco_descartavel"
    monkeypatch.setenv(target.dsn_env, dsn)
    original_host = planner_run.host_request
    sql = "CREATE TABLE eventos (id INTEGER PRIMARY KEY);\n"
    received = []
    applied = []

    async def host(device, action, data):
        if action != "crew.migration.source":
            return await original_host(device, action, data)
        received.append(data)
        return {"sql": sql, "path": target.path, "head_sha": data["head_sha"]}

    async def apply(destination, scope, source):
        assert destination == dsn and source == sql
        assert scope["sql_sha"] == hashlib.sha256(sql.encode()).hexdigest()
        applied.append(scope)
        return {"id": "receipt", "applied_head": scope["head_sha"], "applied_at": "2026-12-17T00:00:00Z"}

    monkeypatch.setattr(planner_run, "host_request", host)
    monkeypatch.setattr(planner_migration, "apply", apply)
    root = await start_build(b, pause_migration=True)
    head = "e" * 40
    first, = await build_rows(b, root)
    await receive(b, root, monkeypatch, "candidate", candidate(first, head))
    test = (await build_rows(b, root))[-1]
    await receive(b, root, monkeypatch, "tested", suite_receipt(test, passed=True))
    review = (await build_rows(b, root))[-1]
    await receive(b, root, monkeypatch, "reviewed", reviewed(head, {"C1": "A suíte confirmou o arquivo."}))
    before = await work(b, root)
    if decision == "outro_dominio":
        assert before["planner"]["status"] == "awaiting" and not before["planner_run"]["pendencias"]
        assert not received and not applied
        return
    pending, = before["planner_run"]["pendencias"]
    assert before["planner"]["status"] == "awaiting" and pending["status"] == "aberta"
    assert target.name in pending["mensagem"] and target.path in pending["mensagem"]
    assert len(received) == 1 and received[0]["assignment_id"] == str(review["id"])
    assert not applied
    submission = str(uuid4())
    pending_url = f"{b.prefix}/tasks/{root}/planner/pending"
    stale = {"decision": "liberar", "pending_id": pending["id"], "version": pending["version"] + 1,
             "submission_id": submission}
    assert (await b.http.post(pending_url, json=stale)).status_code == 409
    assert (await chat(b, "retome", root=root)).status_code == 409
    assert (await chat(b, "pode seguir", root=root, revision=before["planner"]["revision"] - 1)).status_code == 409

    if decision == "corrigir":
        assert (await chat(b, "corrija o objetivo para outra tabela", root=root)).is_success
        stale["version"] = pending["version"]
        assert (await b.http.post(pending_url, json=stale)).status_code == 409
    elif decision == "recusar":
        assert (await chat(b, "recuso", root=root)).is_success
    else:
        for _ in range(2):
            answer = await chat(b, "pode seguir", root=root, submission=submission)
            assert answer.is_success, answer.text
        if decision == "revogar":
            assert (await chat(b, "revogue a migração", root=root)).is_success
        if decision == "sql_divergente":
            sql = "CREATE TABLE divergente (id INTEGER PRIMARY KEY);\n"

    await asyncio.gather(*(planner_run.advance_root(b.store, root) for _ in range(2)))
    after = await work(b, root)
    deliveries = [event for event in after["planner_run"]["events"] if event["kind"] == "entrega"]
    if decision == "liberar":
        scope, = applied
        event, = deliveries
        assert scope["head_sha"] == head and event["payload"]["migration"]["id"] == "receipt"
        assert after["planner"]["status"] == "delivered"
        assert [grant["status"] for grant in after["planner_run"]["autorizacoes"] if grant["acao"] == "migrar"] == ["usada"]
    else:
        assert not applied and not deliveries


@pytest.mark.asyncio
async def test_prova_antiga_nao_libera_e_cancelamento_vence_corrida(bancada, monkeypatch):
    b = bancada
    root = await start_build(b, pause_migration=True)
    first, = await build_rows(b, root)
    assert await b.store.claim(first, Crew(enabled=True))
    changed = await chat(b, "corrija o objetivo para uma migração com outro nome", root=root)
    assert changed.status_code == 200, changed.text
    assert (await build_rows(b, root))[-1]["stop_requested"]
    assert not (await work(b, root))["planner_run"]["implementacao"]
    await receive(b, root, monkeypatch, "candidate", candidate(first, "e" * 40))
    current = (await work(b, root))["planner"]
    assert any(point["trigger"]["id"] == "db.migration.apply" for point in current["agreement"]["retornos"])
    assert (await build_rows(b, root))[-1]["status"] == "partial"

    children = await queued(b, root)
    for child in children:
        await deliver(b, child["id"], consolidation())
    await planner_run.advance_root(b.store, root)
    await asyncio.gather(planner_run.advance_root(b.store, root), planner_run.advance_root(b.store, root))
    latest = (await build_rows(b, root))[-1]
    assert latest["task_id"] != first["task_id"] and latest["attempt"] == 1
    assert await b.store.claim(latest, Crew(enabled=True))
    cancelled = await chat(b, "cancele", root=root)
    assert cancelled.status_code == 200, cancelled.text
    assert (await work(b, root))["planner"]["next_return"]["estado"] == "cancelando"
    await receive(b, root, monkeypatch, "candidate", candidate(latest, "f" * 40))
    out = await work(b, root)
    assert out["planner"]["next_return"]["estado"] == "cancelado"
    assert any("ffffffffffff" in effect for effect in out["planner"]["next_return"]["efeitos"])
    assert len(await build_rows(b, root)) == 2
    assert not any(event["kind"] == "entrega" for event in out["planner_run"]["events"])


@pytest.mark.asyncio
async def test_limite_de_correcao_e_revisao_sem_prova(bancada, monkeypatch):
    b = bancada
    root = await start_build(b)
    settings = planner_build.ajustes()
    limited = settings.model_copy(update={"crew": settings.crew.model_copy(update={"review_max_loops": 0})})
    monkeypatch.setattr(planner_build, "ajustes", lambda: limited)
    first, = await build_rows(b, root)
    await receive(b, root, monkeypatch, "candidate", candidate(first, "e" * 40))
    test = (await build_rows(b, root))[-1]
    await receive(b, root, monkeypatch, "tested", suite_receipt(test, passed=False))
    assert len(await build_rows(b, root)) == 2
    assert (await work(b, root))["planner"]["next_return"]["causa"] == "limite_implementacao"

    root = await start_build(b)
    first, = await build_rows(b, root)
    await receive(b, root, monkeypatch, "candidate", candidate(first, "e" * 40))
    test = (await build_rows(b, root))[-1]
    await receive(b, root, monkeypatch, "tested", suite_receipt(test, passed=True))
    await receive(b, root, monkeypatch, "reviewed", reviewed("e" * 40, {}))
    assert (await work(b, root))["planner"]["next_return"]["causa"] == "implementacao_incompleta"


@pytest.mark.asyncio
async def test_cartao_mostra_cota_do_executor_enquanto_esta_na_fila(bancada):
    from datetime import datetime, timedelta, timezone

    b = bancada
    root = UUID((await chat(b, "Monte um plano para o cancelamento do navegador remoto.")).json()["id"])
    await planner_run.advance_root(b.store, root)
    until = datetime.now(timezone.utc) + timedelta(hours=1)
    async with b.db.get_session() as session:
        await session.execute(text("""
            UPDATE crew_account SET quota = CAST(:quota AS jsonb), checked_at = now()
            WHERE user_id = :user_id AND provider = 'claude'
        """), {**b.store.user, "quota": json.dumps([{"used_pct": 87, "resets_at": until.isoformat()}])})
        await session.commit()
    node_, = (await work(b, root))["planner_run"]["nodes"]
    assert node_["cota"]["provider"] == "claude"
    assert datetime.fromisoformat(node_["cota"]["ate"]) == until


@pytest.mark.asyncio
@pytest.mark.parametrize("recipe", ["plan_phase", "resume"])
async def test_piloto_confirma_receita_zion_solicitada_por_mensagem(bancada, monkeypatch, recipe):
    b = bancada
    room = f"{b.prefix}/rooms/{b.room}"
    assert (await b.http.patch(f"{room}/settings", json={"coordinator_routing": True})).status_code == 200
    thread = (await b.http.post(f"{room}/threads", json={"title": "Trabalho do Zion"})).json()["id"]
    other = (await b.http.post(f"{room}/threads", json={"title": "Outro fio"})).json()["id"]
    if recipe == "plan_phase":
        ref = "pln_20261220_piloto"
        b.zion_records[ref] = {"kind": "plan", "domain": "etapa", "phases": [
            {"key": "F4", "title": "Entregar fase", "status": "pending"},
        ]}
        interpretation = {"fluxo": "executar_fase", "referencia": ref, "fase": "F4"}
        question = f"Execute a fase F4 do plano {ref}."
        expected_target = {"phase_target": {"plan": ref, "phase": "F4", "task": None}}
        owner = b.members["claude"]
    else:
        ref = "ses_20261220_piloto"
        b.zion_records[ref] = {"kind": "session", "domain": "etapa", "origin": "crew:local",
                               "status": "paused", "agent": "codex", "agent_session_id": "session-local"}
        interpretation = {"fluxo": "retomar_sessao", "referencia": ref}
        question = f"Retome a sessão {ref}."
        expected_target = {"resume": {"session": ref, "provider": "codex"}}
        owner = b.members["codex"]
    b.interpretations.extend([{
        "consultados": [], "executor": None, "revisor": None, "pedido_ambiguo": False, "trecho_sintese": None,
        **interpretation,
    }] * 2)
    request = {"request": question, "submission_id": str(uuid4()), "thread_id": thread}
    # Uma referência extraída exclusivamente de uma citação não propõe trabalho.
    quoted = await b.http.post(f"{room}/chat", json={**request, "request": f"> {question}\n\nPode explicar?"})
    assert quoted.status_code == 422, quoted.text
    requested = await b.http.post(f"{room}/chat", json=request)
    assert requested.status_code == 201, requested.text
    task = requested.json()
    assert (task["recipe"], task["status"], task["owner_agent_id"]) == (recipe, "proposed", owner)
    assert await b.store.assignment(UUID(task["id"])) is None
    path = f"{b.prefix}/tasks/{task['id']}"
    approval = {"repo": "neo", "revision": task["revision"], "thread_id": thread}

    async def inspect(device, action, args):
        assert (device, action) == ("mac", "crew.inspect")
        assert {key: args[key] for key in expected_target} == expected_target
        return b.preview

    monkeypatch.setattr(crew, "host_request", inspect)
    wrong_thread = await b.http.post(f"{path}/preview", json={**approval, "thread_id": other})
    assert wrong_thread.status_code == 404, wrong_thread.text
    preview = await b.http.post(f"{path}/preview", json=approval)
    assert preview.status_code == 200, preview.text
    approved = await b.http.post(f"{path}/approve", json={**approval, "fingerprint": preview.json()["fingerprint"]})
    assert approved.status_code == 202, approved.text
    assignment, = await b.store._list("""
        SELECT payload FROM crew_assignment WHERE user_id = :user_id AND task_id = :task
    """, task=UUID(task["id"]))
    assert {key: assignment["payload"][key] for key in expected_target} == expected_target
    replay = await b.http.post(f"{room}/chat", json=request)
    assert replay.status_code == 200 and replay.json()["id"] == task["id"]
    other_thread = await b.http.post(f"{room}/chat", json={**request, "thread_id": other})
    assert other_thread.status_code == 409, other_thread.text
