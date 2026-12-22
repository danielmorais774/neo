"""P1 da etapa de planejamento: estado, transições, idempotência e aprovação por hash, sem bots."""
import asyncio
import os
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI

from api.routes import crew, crew_stage
from core.crew.execution import ExecutionStore
from core.crew.stage import StageStore
from db.async_client import AsyncPostgresClient
from shared.ajustes import Crew

CARTA = {
    "objetivo": "Cancelar a tarefa no navegador do servidor para de verdade.",
    "conceitos": [{"termo": "entregue", "definicao": "item completo, aceito e persistido antes do cancelamento"}],
    "regras": ["Um item conta uma vez só."],
    "criterios": [{"id": "C1", "texto": "Nenhum item entra depois do cancelamento.",
                   "verificacao": "teste que grava depois do cancelamento e falha"}],
}
ACHADO = {"kind": "achado", "padrao": "corrida", "alvo": "record_delivery_item × cancel_job",
          "gravidade": "bloqueante", "evidencia": "o livro aceita item depois do cancel (régua P0, cenário 5)",
          "criterio": "C1"}


@pytest_asyncio.fixture
async def bancada():
    dsn = os.environ.get("CREW_STAGE_TEST_DSN")
    if not dsn:
        pytest.skip("Informe CREW_STAGE_TEST_DSN com as migrations da Oficina (até st1a2b3c4d5e) num Postgres descartável.")
    db = AsyncPostgresClient(dsn)
    owner = uuid4()
    store = ExecutionStore(db, owner)
    await store.sync_rooms([{"slug": "etapa", "name": "Etapa", "repos": []}], set())
    room = (await store.rooms())[0]
    guardiao = await store.create_bot("Guardião", "claude", "", {})
    app = FastAPI()
    app.include_router(crew_stage.router, prefix="/api/v1/crew")
    ctx = crew.Context(store, Crew(enabled=True), None, 10, "mac")
    app.dependency_overrides[crew_stage._context] = lambda: ctx
    await store.set_room_agents(room["id"], [guardiao["id"]], 8)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://bancada") as http:
        yield {"http": http, "room": room, "store": store, "db": db, "owner": owner, "guardiao": guardiao}
    await db.engine.dispose()


async def _stage(b, **extra):
    response = await b["http"].post(f"/api/v1/crew/rooms/{b['room']['id']}/stages",
                                    json={"title": "Cancelamento do navegador", "carta": CARTA, **extra})
    assert response.status_code == 201, response.text
    return response.json()


async def _carta_aprovada(b, **extra):
    stage = await _stage(b, **extra)
    response = await b["http"].post(f"/api/v1/crew/stages/{stage['id']}/carta/approve",
                                    json={"revision_hash": stage["revision_hash"]})
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "em_curso"
    return response.json()


async def _write(b, stage_id, key, items, step="E3", author=None):
    return await b["http"].post(f"/api/v1/crew/stages/{stage_id}/items", json={
        "write_key": key, "step": step, "author_bot_id": author, "items": items})


@pytest.mark.asyncio
async def test_aprovacao_atrasada_falha_e_bloqueante_impede(bancada):
    b = bancada
    stage = await _carta_aprovada(b)
    sid = stage["id"]
    achado = (await _write(b, sid, "r1:E3:auditor", [ACHADO])).json()["items"][0]

    blocked = await b["http"].post(f"/api/v1/crew/stages/{sid}/approve", json={"revision_hash": stage["revision_hash"]})
    assert blocked.status_code == 409
    assert [item["code"] for item in blocked.json()["blockers"]] == ["achado_bloqueante_aberto"]

    sem_motivo = await b["http"].patch(f"/api/v1/crew/stages/{sid}/items/{achado['id']}",
                                       json={"version": achado["version"], "status": "recusado"})
    assert sem_motivo.status_code == 422
    errada = await b["http"].patch(f"/api/v1/crew/stages/{sid}/items/{achado['id']}",
                                   json={"version": achado["version"] + 1, "status": "recusado",
                                         "motivo_recusa": "risco_aceito"})
    assert errada.status_code == 409
    certa = await b["http"].patch(f"/api/v1/crew/stages/{sid}/items/{achado['id']}",
                                  json={"version": achado["version"], "status": "recusado",
                                        "motivo_recusa": "risco_aceito"})
    assert certa.status_code == 200, certa.text

    revisada = (await b["http"].post(f"/api/v1/crew/stages/{sid}/revisions", json={
        "base_revision": 1, "proposta": "Bloquear a gravação tardia na autoridade comum."})).json()
    assert revisada["revision"] == 2 and revisada["status"] == "em_curso"
    atrasada = await b["http"].post(f"/api/v1/crew/stages/{sid}/approve", json={"revision_hash": stage["revision_hash"]})
    assert atrasada.status_code == 409 and "revisão mudou" in atrasada.json()["detail"]

    aprovada = await b["http"].post(f"/api/v1/crew/stages/{sid}/approve", json={"revision_hash": revisada["revision_hash"]})
    assert aprovada.status_code == 200, aprovada.text
    final = aprovada.json()
    assert final["status"] == "aprovada"
    assert final["approvals"][-1]["decisoes"]["riscos_aceitos"] == [achado["id"]]
    again = await b["http"].post(f"/api/v1/crew/stages/{sid}/approve", json={"revision_hash": revisada["revision_hash"]})
    assert again.status_code == 200 and len(again.json()["approvals"]) == len(final["approvals"])
    depois = await b["http"].post(f"/api/v1/crew/stages/{sid}/revisions", json={"base_revision": 2, "proposta": "outra"})
    assert depois.status_code == 409


@pytest.mark.asyncio
async def test_escrita_idempotente_concorrente_e_conflito(bancada):
    b = bancada
    sid = (await _carta_aprovada(b))["id"]
    first, second = await asyncio.gather(_write(b, sid, "r1:E1:a", [{"kind": "proposta", "body": "Desenho A"}], "E1"),
                                         _write(b, sid, "r1:E1:a", [{"kind": "proposta", "body": "Desenho A"}], "E1"))
    assert sorted((first.status_code, second.status_code)) == [200, 201]
    assert first.json()["items"][0]["id"] == second.json()["items"][0]["id"]
    other = await _write(b, sid, "r1:E1:a", [{"kind": "proposta", "body": "Desenho diferente"}], "E1")
    assert other.status_code == 409
    details = (await b["http"].get(f"/api/v1/crew/stages/{sid}")).json()
    assert len(details["items"]) == 1
    sem_alvo = await _write(b, sid, "r1:E3:x", [{**ACHADO, "alvo": None}])
    assert sem_alvo.status_code == 422


@pytest.mark.asyncio
async def test_reinicio_no_meio_da_transicao_nao_perde_nem_duplica(bancada, monkeypatch):
    b = bancada
    stage = await _carta_aprovada(b)
    sid = stage["id"]
    quedas = {"write": 1, "approve": 1}
    original = StageStore._before_commit

    async def cair(self, session, operation):
        if quedas.get(operation):
            quedas[operation] -= 1
            raise asyncio.CancelledError(f"reinício durante {operation}")
        await original(self, session, operation)
    monkeypatch.setattr(StageStore, "_before_commit", cair)

    with pytest.raises(asyncio.CancelledError):
        await _write(b, sid, "r1:E3:a", [{**ACHADO, "gravidade": "media"}, {**ACHADO, "gravidade": "baixa"}])
    assert (await b["http"].get(f"/api/v1/crew/stages/{sid}")).json()["items"] == []
    retry = await _write(b, sid, "r1:E3:a", [{**ACHADO, "gravidade": "media"}, {**ACHADO, "gravidade": "baixa"}])
    assert retry.status_code == 201 and len(retry.json()["items"]) == 2
    replay = await _write(b, sid, "r1:E3:a", [{**ACHADO, "gravidade": "media"}, {**ACHADO, "gravidade": "baixa"}])
    assert replay.status_code == 200
    assert len((await b["http"].get(f"/api/v1/crew/stages/{sid}")).json()["items"]) == 2

    with pytest.raises(asyncio.CancelledError):
        await b["http"].post(f"/api/v1/crew/stages/{sid}/approve", json={"revision_hash": stage["revision_hash"]})
    meio = (await b["http"].get(f"/api/v1/crew/stages/{sid}")).json()
    assert meio["status"] == "em_curso" and [a["kind"] for a in meio["approvals"]] == ["carta"]
    ok = await b["http"].post(f"/api/v1/crew/stages/{sid}/approve", json={"revision_hash": stage["revision_hash"]})
    assert ok.status_code == 200 and [a["kind"] for a in ok.json()["approvals"]] == ["carta", "final"]


@pytest.mark.asyncio
async def test_carta_parecer_obrigatorio_e_diferenca(bancada):
    b = bancada
    carta = {**CARTA, "criterios": [{"id": "C1", "texto": "Parar de verdade."}]}
    response = await b["http"].post(f"/api/v1/crew/rooms/{b['room']['id']}/stages", json={"title": "x", "carta": carta})
    stage = response.json()
    antes = await _write(b, stage["id"], "r1:E1:a", [{"kind": "proposta", "body": "cedo"}], "E1")
    assert antes.status_code == 409
    recusada = await b["http"].post(f"/api/v1/crew/stages/{stage['id']}/carta/approve",
                                    json={"revision_hash": stage["revision_hash"]})
    assert recusada.status_code == 409
    assert [item["code"] for item in recusada.json()["blockers"]] == ["criterio_sem_verificacao"]

    guardiao = str(b["guardiao"]["id"])
    stage = await _carta_aprovada(b, required_steps=[{"step": "E5", "author_bot_id": guardiao, "label": "Guardião"}])
    sid = stage["id"]
    falta = await b["http"].post(f"/api/v1/crew/stages/{sid}/approve", json={"revision_hash": stage["revision_hash"]})
    assert [item["code"] for item in falta.json()["blockers"]] == ["parecer_ausente"]
    await _write(b, sid, "r1:E5:guardiao", [{"kind": "conferencia", "body": "C1 atende."}], "E5", guardiao)

    nova = {**CARTA, "regras": [*CARTA["regras"], "Recibo parcial não conta como entregue."]}
    revisada = (await b["http"].post(f"/api/v1/crew/stages/{sid}/revisions", json={"base_revision": 1, "carta": nova})).json()
    assert revisada["status"] == "carta"
    assert "carta_nao_aprovada" in [item["code"] for item in revisada["blockers"]]
    diff = (await b["http"].get(f"/api/v1/crew/stages/{sid}/diff", params={"from": 1, "to": 2})).json()
    assert "+- Recibo parcial não conta como entregue." in diff["carta"]
    reaprovada = await b["http"].post(f"/api/v1/crew/stages/{sid}/carta/approve",
                                      json={"revision_hash": revisada["revision_hash"]})
    # A conferência da r1 foi dada sobre a carta anterior: não conta para a carta nova (P2).
    assert [item["code"] for item in reaprovada.json()["blockers"]] == ["parecer_ausente"]
    await _write(b, sid, "r2:E5:guardiao", [{"kind": "conferencia", "body": "C1 atende na carta nova."}], "E5", guardiao)
    final = await b["http"].post(f"/api/v1/crew/stages/{sid}/approve", json={"revision_hash": revisada["revision_hash"]})
    assert final.status_code == 200 and final.json()["status"] == "aprovada"


@pytest.mark.asyncio
async def test_prova_so_para_achado_aceito_e_depois_da_aprovacao(bancada):
    b = bancada
    stage = await _carta_aprovada(b)
    sid = stage["id"]
    achado, outro = (await _write(b, sid, "r1:E3:a", [ACHADO, {**ACHADO, "gravidade": "baixa"}])).json()["items"]
    aceito = (await b["http"].patch(f"/api/v1/crew/stages/{sid}/items/{achado['id']}",
                                    json={"version": achado["version"], "status": "aceito"})).json()
    recusado = await b["http"].patch(f"/api/v1/crew/stages/{sid}/items/{outro['id']}",
                                     json={"version": outro["version"], "status": "recusado", "motivo_recusa": "duplicata"})
    assert recusado.status_code == 200
    aprovada = await b["http"].post(f"/api/v1/crew/stages/{sid}/approve", json={"revision_hash": stage["revision_hash"]})
    assert aprovada.json()["approvals"][-1]["decisoes"]["aceitos"] == [achado["id"]]
    item = next(i for i in aceito["items"] if i["id"] == achado["id"])
    prova = {"tipo": "teste", "teste": "tests/test_cancel.py::test_item_depois_do_cancel", "commit": "abc1234",
             "antes": "falha", "depois": "passa"}
    com_prova = await b["http"].patch(f"/api/v1/crew/stages/{sid}/items/{achado['id']}",
                                      json={"version": item["version"], "prova": prova})
    assert com_prova.status_code == 200, com_prova.text
    salvo = next(i for i in com_prova.json()["items"] if i["id"] == achado["id"])
    assert salvo["prova"] == prova and salvo["status"] == "aceito" and salvo["resolved_in_revision"] == 1
    sem_aceite = await b["http"].patch(f"/api/v1/crew/stages/{sid}/items/{outro['id']}",
                                       json={"version": outro["version"] + 1, "prova": prova})
    assert sem_aceite.status_code == 409
