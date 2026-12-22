"""Aceite P3c pelas rotas e pelo Postgres. Só o modelo é substituído."""
import asyncio
import json
import os
from types import SimpleNamespace
from uuid import UUID, uuid4

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI

from api.routes import crew, crew_stage
from core.crew import coordinator_intake, panel, planner
from core.crew.execution import ExecutionStore
from db.async_client import AsyncPostgresClient
from shared.ajustes import Crew


@pytest_asyncio.fixture
async def oficina(monkeypatch):
    dsn = os.environ.get("CREW_STAGE_TEST_DSN")
    if not dsn:
        pytest.skip("Informe o Postgres descartável com a migração st3c4d5e6f7a.")
    db = AsyncPostgresClient(dsn)
    store = ExecutionStore(db, uuid4())
    await store.sync_rooms([{"slug": "etapa", "name": "Etapa", "repos": []}], {"etapa"})
    room = (await store.rooms())[0]["id"]
    members = {bot["provider"]: str(bot["id"]) for bot in await store.agents()}
    coordinator = await store.create_bot("Planejador", "neo", "INSTRUÇÃO DO PERFIL", {})
    coordinator_id = str(coordinator["id"])
    observed = []
    proposals = []
    interpretations = []

    async def model(_, _cfg, schema, system, message):
        data = json.loads(message)
        if schema is coordinator_intake.Mensagem:
            return json.dumps({"fluxo": "consulta", "consultados": [], "executor": None, "revisor": None,
                               "referencia": None, "pedido_ambiguo": False, "trecho_sintese": None, "fase": None,
                               **(interpretations.pop(0) if interpretations else {})})
        observed.append((schema.__name__, data))
        if schema is not planner.Graph:
            assert "INSTRUÇÃO DO PERFIL" not in message + system
            assert "INSTRUÇÃO DA SALA" not in message + system
            assert set(data) == {"mensagem_do_dono", "sala"}
            question = data["mensagem_do_dono"]
            returns = []
            if "Avise" in question:
                returns = [dict(efeito="avisar", momento="depois", condicao="testes_concluidos",
                                alcance="trabalho", trecho="Avise após os testes")]
            if "Pare" in question:
                returns = [dict(efeito="aguardar", momento="antes", condicao="migrar", alcance="trabalho",
                                trecho="Pare antes da migração")]
            return json.dumps({"autorizacoes": [], "saida": "plano", "retornos": returns, "pergunta": "nenhuma"})
        if proposals:
            return json.dumps(proposals.pop(0))
        ids = {bot["provedor"]: bot["id"] for bot in data["executores"]}
        return json.dumps(graph(ids, debate="debate" in data["pedido"]))

    app = FastAPI()
    app.state.crew_llm_router = object()
    app.include_router(crew.router)
    ctx = crew.Context(store, Crew(enabled=True), None, 10, "mac")
    app.dependency_overrides[crew.context] = lambda: ctx
    app.dependency_overrides[crew_stage._context] = lambda: ctx

    async def domains(_):
        return [{"slug": "etapa", "name": "Etapa", "repos": [{"name": "neo", "path": "/tmp/neo"}]}]

    monkeypatch.setattr(crew, "_domain_list", domains)
    monkeypatch.setattr(planner, "complete", model)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://oficina") as http:
        prefix = "/api/v1/crew"
        response = await http.patch(f"{prefix}/rooms/{room}/settings", json={
            "bots": [*members.values(), coordinator_id], "planner_id": coordinator_id,
            "instructions": "INSTRUÇÃO DA SALA",
        })
        assert response.status_code == 200, response.text
        yield SimpleNamespace(http=http, prefix=prefix, room=room, coordinator=coordinator_id, members=members,
                              store=store, observed=observed, proposals=proposals, interpretations=interpretations)
    await db.engine.dispose()


def graph(members, *, debate=False):
    def node(key, provider, deps=(), op="propor"):
        return {"key": key, "executor": members[provider], "operation": op, "inputs": ["pedido"],
                "output": "Parecer", "evidence": "Comparação verificável", "criteria": ["C1"],
                "depends_on": list(deps), "effects": [], "reads_repo": False}

    nodes = [node("a", "claude", op="consolidar")]
    if debate:
        nodes = [node("a", "claude"), node("b", "codex"), node("c", "claude", ("a", "b"), "consolidar"),
                 node("d", "codex", ("c",), "conferir")]
    return {"title": "Plano", "carta": {"objetivo": "Conferir o fluxo", "criterios": [
        {"id": "C1", "texto": "Explicar o fluxo", "verificacao": "Conferir com o estado medido"},
    ]}, "independent_review": debate, "nodes": nodes}


async def chat(b, text, submission=None, **options):
    return await b.http.post(f"{b.prefix}/rooms/{b.room}/chat", json={
        "request": f"@planejador {text}", "targets": [b.coordinator], "submission_id": submission or str(uuid4()),
        **options,
    })


@pytest.mark.asyncio
async def test_reenvio_concorrente_e_grafos_distintos(oficina):
    b = oficina
    submission = str(uuid4())
    one, two = await asyncio.gather(chat(b, "Monte um plano simples.", submission),
                                    chat(b, "Monte um plano simples.", submission))
    assert sorted([one.status_code, two.status_code]) == [200, 201], (one.text, two.text)
    assert one.json() == two.json()
    simple = one.json()
    assert simple["owner_agent_id"] == b.coordinator
    assert len(simple["graph"]["nodes"]) == 1

    debate = await chat(b, "Monte um plano com debate e revisão independente.")
    assert debate.status_code == 201, debate.text
    assert len(debate.json()["graph"]["nodes"]) == 4
    assert all(node["executor"] != b.coordinator for node in debate.json()["graph"]["nodes"])

    stage = await b.http.get(f"{b.prefix}/stages/{simple['stage_id']}")
    assert stage.json()["root_id"] == simple["id"]
    execution = await b.http.get(f"{b.prefix}/tasks/{simple['id']}/execution")
    assert execution.json()["planner"] == simple
    assert execution.json()["assignment"] is None

    preview = await b.http.post(f"{b.prefix}/tasks/{simple['id']}/preview", json={"revision": 1, "repo": "neo"})
    assert preview.status_code == 409, preview.text
    changed = await chat(b, "Outro plano.", submission)
    assert changed.status_code == 409


@pytest.mark.asyncio
@pytest.mark.parametrize(("defect", "reason"), [
    ("cycle", "circular"), ("coordinator", "habilitado"), ("effect", "efeitos protegidos"),
    # P6 (E2E nativo): o modelo punha gravar_plano no consolidar quando o pedido mandava gravar. A recusa
    # diz o nó e o efeito a tirar, e que a gravação é do Core, para a nova tentativa acertar.
    ("record", "tire gravar_plano de effects no nó a. Gravar o plano e as outras autorizações do acordo são "
               "feitas pelo Core"),
])
async def test_grafo_recusado_volta_ao_planejador(oficina, defect, reason):
    b = oficina
    proposal = graph(b.members)
    node = proposal["nodes"][0]
    if defect == "cycle":
        node["depends_on"] = ["a"]
    elif defect == "coordinator":
        node["executor"] = b.coordinator
    elif defect == "record":
        node["effects"] = ["gravar_plano"]
    else:
        node["effects"] = ["deploy"]
    b.proposals.append(proposal)
    response = await chat(b, "Monte um plano.")
    assert response.status_code == 201, response.text
    assert reason in b.observed[-1][1]["recusa_anterior"]
    assert response.json()["graph"]["nodes"][0]["effects"] == []


@pytest.mark.asyncio
async def test_aviso_e_pausa_sao_condicoes_distintas(oficina):
    b = oficina
    notice = await chat(b, "Faz o plano. Avise após os testes.")
    pause = await chat(b, "Faz o plano. Pare antes da migração.")
    assert notice.status_code == pause.status_code == 201, (notice.text, pause.text)
    notice_point, = notice.json()["next_return"]["pendentes"]
    pause_point, = pause.json()["next_return"]["pendentes"]
    assert notice_point["trigger"] == {"kind": "marco", "id": "tests.finished"}
    assert notice_point["momento"] == "depois"
    assert not notice_point["aguarda_decisao"]
    assert pause_point["trigger"] == {"kind": "efeito", "id": "db.migration.apply"}
    assert pause_point["momento"] == "antes"
    assert pause_point["aguarda_decisao"]


@pytest.mark.asyncio
async def test_controle_no_chat_persiste_na_raiz_e_em_etapas(oficina):
    b = oficina
    initial = await chat(b, "Monte um plano. Pare antes da migração.")
    assert initial.status_code == 201, initial.text
    work = initial.json()

    async def control(text, *, expected=None, submission=None):
        return await b.http.post(f"{b.prefix}/rooms/{b.room}/chat", json={
            "request": f"@planejador {text}", "targets": [b.coordinator],
            "submission_id": submission or str(uuid4()), "planner_root": work["id"],
            "planner_revision": expected,
        })

    paused = await control("pause", expected=1)
    assert paused.status_code == 200, paused.text
    assert paused.json()["status"] == "paused"
    assert paused.json()["next_return"] == work["next_return"]
    manual = await b.http.post(f"{b.prefix}/stages/{work['stage_id']}/cancel", json={"version": 1})
    assert manual.status_code == 409

    stale = await control("retome", expected=1)
    assert stale.status_code == 409, stale.text
    correction = graph(b.members)
    correction["carta"]["objetivo"] = "Medir o custo da tela de Etapas"
    b.proposals.append(correction)
    submission = str(uuid4())
    command = "corrija o objetivo para medir o custo da tela de Etapas"
    corrected = await control(command, expected=2, submission=submission)
    assert corrected.status_code == 200, corrected.text
    assert corrected.json()["status"] == "paused"
    assert corrected.json()["agreement_version"] == 2
    assert corrected.json()["agreement"]["autorizacoes"] == work["agreement"]["autorizacoes"]
    retried = await control(command, expected=2, submission=submission)
    assert retried.json() == corrected.json()
    refreshed = await b.http.get(f"{b.prefix}/tasks/{work['id']}/execution")
    snapshot = corrected.json()
    notices = snapshot.pop("command_notices")
    assert [item["body"] for item in notices] == [f"@planejador {command}", "Objetivo revisado."]
    assert refreshed.json()["planner"] == snapshot
    assert refreshed.json()["assignment"] is None
    stage = await b.http.get(f"{b.prefix}/stages/{work['stage_id']}")
    assert stage.json()["current"]["carta"]["objetivo"] == correction["carta"]["objetivo"]
    assert stage.json()["revision"] == 2
    resumed = await control("retome", expected=3)
    assert resumed.json()["status"] == "proposed"
    cancelled = await control("cancele", expected=4)
    assert cancelled.json()["status"] == "cancelled"
    consulted = await control("status")
    consulted_snapshot = consulted.json()
    consult_notices = consulted_snapshot.pop("command_notices")
    assert [item["body"] for item in consult_notices] == ["@planejador status", "Andamento atualizado."]
    assert consulted_snapshot == {key: value for key, value in cancelled.json().items() if key != "command_notices"}
    stored_stage = await b.http.get(f"{b.prefix}/stages/{work['stage_id']}")
    assert stored_stage.json()["status"] == "cancelada"


@pytest.mark.asyncio
async def test_pausa_bloqueia_reserva_de_leitura_e_cancelar_para_fila(oficina):
    from datetime import datetime, timedelta, timezone
    from uuid import UUID
    from sqlalchemy import text

    b = oficina
    result = await chat(b, "Monte um plano.")
    root = UUID(result.json()["id"])
    member = UUID(b.members["claude"])
    task = uuid4()
    async with b.store.db.get_session() as session:
        await session.execute(text("""
            INSERT INTO crew_task (id, user_id, room_id, root_id, recipe, owner_agent_id, title,
                                   request, origin, trust, status)
            VALUES (:task, :user_id, :room, :root, 'panel_answer', :member, 'Leitura',
                    'Conferir evidências', 'crew', 'owner', 'queued')
        """), {**b.store.user, "task": task, "room": b.room, "root": root, "member": member})
        await b.store.queue(session, SimpleNamespace(id=member, provider="claude"), 1, {
            "task_id": str(task), "revision": 1, "repo": None, "step": {"kind": "panel_answer"},
            "approval": {"base_sha": None},
        }, "mac", datetime.now(timezone.utc) + timedelta(minutes=5))
        await session.commit()

    paused = await chat(b, "pause")
    assert paused.status_code == 200, paused.text
    row, = await b.store.active()
    assert not await b.store.claim(row, Crew(enabled=True))
    resumed = await chat(b, "retome")
    assert resumed.status_code == 200, resumed.text
    assert await b.store.claim(row, Crew(enabled=True))
    cancelled = await chat(b, "cancele")
    assert cancelled.status_code == 200, cancelled.text
    row, = await b.store.active()
    assert row["stop_requested"]


@pytest.mark.asyncio
async def test_sala_so_troca_de_fluxo_com_trabalho_suspenso(oficina):
    b = oficina
    work = (await chat(b, "Monte um plano para a sala.")).json()
    settings = f"{b.prefix}/rooms/{b.room}/settings"
    blocked = await b.http.patch(settings, json={"planner_id": None})
    assert blocked.status_code == 409, blocked.text

    paused = await b.http.post(f"{b.prefix}/rooms/{b.room}/chat", json={
        "request": "@planejador pause", "targets": [b.coordinator], "submission_id": str(uuid4()),
        "planner_root": work["id"], "planner_revision": work["revision"],
    })
    assert paused.json()["status"] == "paused"
    reverted = await b.http.patch(settings, json={"planner_id": None})
    assert reverted.status_code == 200, reverted.text
    assert reverted.json()["settings"]["planner_id"] is None


@pytest.mark.asyncio
async def test_piloto_roteia_mensagem_e_mencao_na_conversa(oficina, monkeypatch):
    from sqlalchemy import text

    b = oficina
    path = f"{b.prefix}/rooms/{b.room}"

    async def send(message, submission=None, **scope):
        return await b.http.post(f"{path}/chat", json={
            "request": message, "submission_id": submission or str(uuid4()), **scope,
        })

    before = await send("Qual é o estado do CASO-01?")
    assert before.status_code == 201, before.text
    assert before.json()["owner_agent_id"] == b.members["neo"]
    assert not b.observed

    enabled = await b.http.patch(f"{path}/settings", json={"coordinator_routing": True})
    assert enabled.status_code == 200, enabled.text
    assert enabled.json()["settings"]["planner_id"] == b.coordinator
    assert enabled.json()["settings"]["coordinator_routing"]

    convo = await b.http.post(f"{path}/threads", json={"title": "Verificação do piloto"})
    thread = convo.json()["id"]
    key = str(uuid4())
    question = "Qual é o estado do CASO-01? A resposta anterior foi do @claude."
    default = await send(question, key, thread_id=thread)
    assert default.status_code == 201, default.text
    assert default.json()["owner_agent_id"] == b.coordinator
    assert default.json()["recipe"] == "panel"
    duplicate = await send(question, key, thread_id=thread)
    assert duplicate.status_code == 200 and duplicate.json()["id"] == default.json()["id"]

    async def inspect(device, action, args):
        assert (device, action, args["agents"]) == ("mac", "crew.panel.inspect", ["codex"])
        return {"base_sha": None, "profiles": {"codex": "f" * 64}}

    monkeypatch.setattr(panel, "host_request", inspect)
    directed = await send("@CoDEx, explique o CASO-01.", thread_id=thread)
    assert directed.status_code == 201, directed.text
    quoted = await send("> @codex, explique o CASO-01.\n\nComente a pergunta.", thread_id=thread)
    assert quoted.status_code == 201 and quoted.json()["owner_agent_id"] == b.coordinator
    unknown = await send("@externo, explique o CASO-01.", thread_id=thread)
    assert unknown.status_code == 422 and "@externo" in unknown.text

    async with b.store.db.get_session() as session:
        rows = (await session.execute(text("""
            SELECT owner_agent_id, recipe, approval, thread_id FROM crew_task
            WHERE user_id = :user_id AND root_id = CAST(:id AS uuid)
        """), {**b.store.user, "id": directed.json()["id"]})).mappings().all()
    reply, = [row for row in rows if row["recipe"] == "panel_answer"]
    root, = [row for row in rows if row["recipe"] == "panel"]
    assert str(reply["owner_agent_id"]) == b.members["codex"]
    assert str(root["thread_id"]) == thread
    assert not b.observed

    async def answer(prompt, opinions, **_):
        assert not opinions
        return "Resposta de teste do Coordenador" if b.coordinator in prompt else "Resposta de teste do Neo"

    await panel.advance(b.store, answer)
    result = await panel.status(b.store, UUID(default.json()["id"]))
    assert result["status"] == "delivered"
    assert result["summary"] == "Resposta de teste do Coordenador"


@pytest.mark.asyncio
async def test_configuracao_concorrente_exige_cargo_e_revisao_atual(oficina):
    b = oficina
    path = f"{b.prefix}/rooms/{b.room}"
    options = f"{path}/settings"
    old = (await b.http.get(f"{b.prefix}/rooms")).json()["rooms"][0]["settings"]
    missing = await b.http.patch(options, json={"planner_id": None, "coordinator_routing": True})
    assert missing.status_code == 422 and "Coordenador" in missing.text
    ineligible = await b.http.patch(options, json={"planner_id": b.members["claude"], "coordinator_routing": True})
    assert ineligible.status_code == 422

    candidates = [await b.store.create_bot(name, "neo", "", {}) for name in ("Piloto A", "Piloto B")]
    ids = [str(bot["id"]) for bot in candidates]

    async def change(coordinator_id, enabled):
        return await b.http.patch(options, json={
            "bots": [*b.members.values(), *ids], "planner_id": coordinator_id,
            "coordinator_routing": enabled, "routing_revision": old["routing_revision"],
        })

    saved = await asyncio.gather(change(ids[0], True), change(ids[1], False))
    assert sorted(result.status_code for result in saved) == [200, 409]
    winner = next(result.json()["settings"] for result in saved if result.status_code == 200)
    assert winner["routing_revision"] == old["routing_revision"] + 1
    removed = await b.http.patch(f"{path}/bots", json={"bots": list(b.members.values())})
    assert removed.status_code == 422
    actual = (await b.http.get(f"{b.prefix}/rooms")).json()["rooms"][0]["settings"]
    assert actual["planner_id"] == winner["planner_id"]
    assert actual["coordinator_routing"] == winner["coordinator_routing"]


@pytest.mark.asyncio
async def test_troca_no_piloto_preserva_trabalho_ativo(oficina):
    b = oficina
    path = f"{b.prefix}/rooms/{b.room}"
    updated = await b.http.patch(f"{path}/settings", json={"coordinator_routing": True})
    assert updated.status_code == 200
    work = await chat(b, "Monte um plano para a sala.")
    assert work.status_code == 201, work.text
    work = work.json()
    replacement = await b.store.create_bot("Próximo Coordenador", "neo", "", {})
    replacement_id = str(replacement["id"])
    patch = {"bots": [*b.members.values(), b.coordinator, replacement_id], "planner_id": replacement_id}
    denied = await b.http.patch(f"{path}/settings", json=patch)
    assert denied.status_code == 409 and "Pause ou encerre" in denied.text
    paused = await chat(b, "pause", planner_root=work["id"], planner_revision=work["revision"])
    assert paused.json()["status"] == "paused"
    changed = await b.http.patch(f"{path}/settings", json=patch)
    assert changed.status_code == 200
    assert changed.json()["settings"]["coordinator_routing"] is True
    new = await b.http.post(f"{path}/chat", json={"request": "Qual é a pauta?", "submission_id": str(uuid4())})
    assert new.status_code == 201 and new.json()["owner_agent_id"] == replacement_id
    existing = await planner.get(b.store, work["id"])
    assert str(existing["owner_agent_id"]) == b.coordinator and existing["status"] == "paused"


@pytest.mark.asyncio
async def test_mensagem_nao_despacha_se_o_roteamento_muda_durante_a_preparacao(oficina, monkeypatch):
    b = oficina
    path = f"{b.prefix}/rooms/{b.room}"
    enabled = await b.http.patch(f"{path}/settings", json={"coordinator_routing": True})
    assert enabled.status_code == 200
    ready = asyncio.Event()
    proceed = asyncio.Event()

    async def inspect(*_):
        ready.set()
        await proceed.wait()
        return {"base_sha": None, "profiles": {"codex": "f" * 64}}

    monkeypatch.setattr(panel, "host_request", inspect)
    send = asyncio.create_task(b.http.post(f"{path}/chat", json={
        "request": "@codex, explique o CASO-01.", "submission_id": str(uuid4()),
    }))
    try:
        await asyncio.wait_for(ready.wait(), timeout=5)
        disabled = await b.http.patch(f"{path}/settings", json={"coordinator_routing": False})
        assert disabled.status_code == 200, disabled.text
    finally:
        proceed.set()
        response = await send
    assert response.status_code == 409 and "roteamento da sala mudou" in response.text
    assert (await b.http.get(f"{path}/tasks")).json()["tasks"] == []



@pytest.mark.asyncio
async def test_planner_controls_keep_active_and_delivered_work_in_the_origin_conversation(oficina):
    from sqlalchemy import text

    b = oficina
    room = f"{b.prefix}/rooms/{b.room}"
    thread_b = (await b.http.post(f"{room}/threads", json={"title": "Outro trabalho"})).json()["id"]
    planned_a = (await chat(b, "Monte o plano A.")).json()
    planned_b = (await chat(b, "Monte o plano B.", thread_id=thread_b)).json()
    invalid = await chat(b, "status", thread_id=thread_b, planner_root=planned_a["id"])
    assert invalid.status_code == 404, invalid.text
    paused = await chat(b, "pause", thread_id=thread_b)
    assert paused.status_code == 200 and paused.json()["id"] == planned_b["id"]
    assert (await chat(b, "status")).json()["status"] == "proposed"

    async with b.store.db.get_session() as session:
        await session.execute(text("""
            UPDATE crew_task SET status = 'delivered', finished_at = clock_timestamp()
            WHERE user_id = :user_id AND recipe = 'planejador' AND id = root_id
        """), b.store.user)
        await session.commit()
    assert (await chat(b, "status", thread_id=thread_b)).json()["id"] == planned_b["id"]
    assert (await chat(b, "status")).json()["id"] == planned_a["id"]


@pytest.mark.asyncio
@pytest.mark.parametrize("synthesis", [False, True])
async def test_piloto_pareceres_independentes_na_conversa(oficina, monkeypatch, synthesis):
    from sqlalchemy import text

    from core.crew import chat_refs

    b = oficina
    room = f"{b.prefix}/rooms/{b.room}"
    assert (await b.http.patch(f"{room}/settings", json={"coordinator_routing": True})).status_code == 200
    thread = (await b.http.post(f"{room}/threads", json={"title": "Pareceres"})).json()["id"]

    async def inspect(device, action, args):
        assert (device, action, args["agents"]) == ("mac", "crew.panel.inspect", ["claude", "codex"])
        return {"base_sha": None, "profiles": {agent: "f" * 64 for agent in args["agents"]}}

    monkeypatch.setattr(panel, "host_request", inspect)
    excerpt = "Reúna os pareceres em uma síntese."
    b.interpretations.append({"trecho_sintese": excerpt})
    request = {"request": "@neo, @claude e @codex, o que acham do CASO-01?\n" + (excerpt if synthesis else f"> {excerpt}"),
               "thread_id": thread, "submission_id": str(uuid4())}
    sent = await b.http.post(f"{room}/chat", json=request)
    assert sent.status_code == 201, sent.text
    root = UUID(sent.json()["id"])

    calls = []

    async def join(prompt, opinions, **options):
        calls.append((prompt, opinions, options.get("identity")))
        return "Síntese do Coordenador." if opinions else "Parecer independente do Neo."

    await panel.advance(b.store, join)
    in_progress = await panel.status(b.store, root)
    assert in_progress["summary"] is None
    assert [row["answer"] for row in in_progress["answers"] if row["answer"]] == ["Parecer independente do Neo."]
    assert len(calls) == 1 and calls[0][1] is None
    async with b.store.db.get_session() as session:
        # Simula respostas antigas sem evento no diário do fio.
        for provider in ("codex", "claude"):
            params = {**b.store.user, "root": root, "agent": UUID(b.members[provider]), "answer": f"Parecer {provider}."}
            child = (await session.execute(text("""
                UPDATE crew_task SET status = 'delivered', finished_at = clock_timestamp()
                WHERE user_id = :user_id AND root_id = :root
                    AND owner_agent_id = :agent AND recipe = 'panel_answer' RETURNING id
            """), params)).scalar_one()
            await session.execute(text("""
                UPDATE crew_assignment SET status = 'delivered', result = jsonb_build_object('answer', CAST(:answer AS text))
                WHERE user_id = :user_id AND task_id = :child
            """), {**params, "child": child})
        await session.commit()
    await panel.advance(b.store, join)
    result = (await b.http.get(f"{b.prefix}/tasks/{root}/execution")).json()["panel"]
    assert result["status"] == "delivered"
    assert {row["agent_id"] for row in result["answers"]} == set(b.members.values())
    assert [row["answer"] for row in result["answers"]] == [
        "Parecer independente do Neo.", "Parecer codex.", "Parecer claude.",
    ]
    assert result["summary"] == ("Síntese do Coordenador." if synthesis else None)
    assert len(calls) == 1 + synthesis
    if synthesis:
        assert len(calls[1][1]) == 3
        assert (await b.store.task(root))["owner_agent_id"] == UUID(b.coordinator)
    neo = next(row for row in result["answers"] if row["provider"] == "neo")
    assert await chat_refs.target(b.store, b.room, UUID(thread), UUID(neo["child_id"])) == UUID(b.members["neo"])
    async with b.store.db.get_session() as session:
        turn, = await panel.chat_history(b.store, session, b.room, None, thread_id=UUID(thread))
        assert [row.get("síntese", False) for row in turn["respostas"]].count(True) == int(synthesis)
        assert sum(row["texto"] == neo["answer"] for row in turn["respostas"]) == 1
    duplicate = await b.http.post(f"{room}/chat", json=request)
    assert duplicate.status_code == 200 and duplicate.json()["id"] == str(root)


@pytest.mark.asyncio
async def test_piloto_planeja_sem_mencao_e_preserva_consulta_ao_coordenador(oficina):
    b = oficina
    path = f"{b.prefix}/rooms/{b.room}"
    b.interpretations.append({"fluxo": "planejar"})
    assert (await b.http.patch(f"{path}/settings", json={"coordinator_routing": True})).status_code == 200
    request = {"request": "Monte um plano em etapas e me chame quando estiver pronto.", "submission_id": str(uuid4())}
    plan = await b.http.post(f"{path}/chat", json=request)
    assert plan.status_code == 201 and plan.json()["recipe"] == planner.RECIPE
    assert plan.json()["owner_agent_id"] == b.coordinator
    assert plan.json()["agreement"]["operacoes_liberadas"] == ["leitura"]
    replay = await b.http.post(f"{path}/chat", json=request)
    assert replay.status_code == 200 and replay.json()["id"] == plan.json()["id"]
    consult = await b.http.post(f"{path}/chat", json={
        "request": "@planejador, explique o que é um worktree.", "submission_id": str(uuid4()),
    })
    assert consult.status_code == 201 and consult.json()["recipe"] == "panel"


@pytest.mark.asyncio
async def test_piloto_todos_exibe_pareceres_paralelos_na_ordem_de_entrega(oficina, monkeypatch):
    b = oficina
    room = f"{b.prefix}/rooms/{b.room}"
    assert (await b.http.patch(f"{room}/settings", json={"coordinator_routing": True})).status_code == 200

    async def inspect(device, action, args):
        assert (device, action, args["agents"]) == ("mac", "crew.panel.inspect", ["claude", "codex"])
        return {"base_sha": None, "profiles": {agent: "f" * 64 for agent in args["agents"]},
                "conversation_sessions": True}

    monkeypatch.setattr(panel, "host_request", inspect)
    sent = await b.http.post(f"{room}/chat", json={
        "request": "@todos, oi!", "submission_id": str(uuid4()),
    })
    assert sent.status_code == 201, sent.text
    root = UUID(sent.json()["id"])
    cfg = Crew(enabled=True)
    for row in await b.store.active():
        assert await b.store.claim(row, cfg)
    native = {row["payload"]["step"]["provider"]: row for row in await b.store.active()}
    assert {provider: row["status"] for provider, row in native.items()} == {"claude": "starting", "codex": "starting"}
    assert await b.store.update(native["codex"], "delivered", result={"answer": "Parecer de Codex."})

    both_started = asyncio.Event()
    started = set()

    async def join(prompt, opinions, *, identity):
        assert opinions is None
        started.add(identity["name"])
        if len(started) == 2:
            both_started.set()
        await asyncio.wait_for(both_started.wait(), timeout=5)
        return f"Parecer de {identity['name']}."

    await panel.advance(b.store, join)
    path = f"{b.prefix}/tasks/{root}/execution"
    progress = (await b.http.get(path)).json()["panel"]
    first_replies = [row["answer"] for row in progress["answers"] if row["answer"]]
    assert first_replies[0] == "Parecer de Codex."
    assert set(first_replies[1:]) == {"Parecer de Neo.", "Parecer de Planejador."}
    assert progress["summary"] is None

    assert await b.store.update(native["claude"], "delivered", result={"answer": "Parecer de Claude."})
    await panel.advance(b.store, join)
    status = (await b.http.get(path)).json()["panel"]
    assert status["status"] == "delivered"
    assert status["summary"] is None
    assert [row["answer"] for row in status["answers"]] == [*first_replies, "Parecer de Claude."]
    stamps = [row["answered_at"] for row in status["answers"]]
    assert stamps == sorted(set(stamps))
