"""P2 da etapa de planejamento: receita `planejamento` (E0–E3), validadores, contexto montado das tabelas e tetos.

A parte com banco usa as rotas reais, o despacho real (`execution.cycle`), a verificação real da resposta
(`panel.verify_answer`) e o avanço real da receita (`planning.advance`), num Postgres descartável.
Só o Mac e o Zion são falsos: o Mac guarda o pedido que cada bot recebeu e devolve a resposta roteirizada.
"""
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
from core.crew import execution, planning
from core.crew.execution import ExecutionStore
from core.crew.stage import blockers
from db.async_client import AsyncPostgresClient
from shared.ajustes import Crew, CrewStage

CFG = CrewStage()
CARTA = {"objetivo": "Cancelar a tarefa no navegador do servidor para de verdade.",
         "criterios": [{"id": "C1", "texto": "Nada entra depois do cancelamento.", "verificacao": "teste do cancel"},
                       {"id": "C2", "texto": "Recibo parcial não conta.", "verificacao": "leitura do adapter"}]}


def proposta(marca: str = "", **sem) -> str:
    value = {"desenho": f"Trava na autoridade comum. {marca}", "janela_de_corrida": "entre o cancel e o gravar",
             "custo": "uma consulta a mais", "modo_de_falha": "cancel perdido", "reversao": "desligar a trava",
             "criterios_atendidos": [{"id": "C1", "atende": True, "como": "teste"},
                                     {"id": "C2", "atende": False, "como": "fora do desenho"}]}
    for key in sem:
        value.pop(key)
    return json.dumps(value, ensure_ascii=False)


ACHADO = {"padrao": "corrida", "alvo": "record_delivery_item × cancel_job", "gravidade": "bloqueante",
          "evidencia": "adapter.py:230 grava recibo depois do cancel", "criterio": "C1"}


# ── validadores, sem banco ───────────────────────────────────────────────────
def test_proposta_sem_campo_e_recusada_e_criterios_sao_conferidos():
    item, reason = planning.validate_proposta(proposta(), CARTA, CFG)
    assert reason is None and item.kind == "proposta" and "## Reversão" in item.body
    _, reason = planning.validate_proposta(proposta(reversao=True), CARTA, CFG)
    assert "reversao" in reason
    falta_c2 = json.loads(proposta())
    falta_c2["criterios_atendidos"].pop()
    _, reason = planning.validate_proposta(json.dumps(falta_c2), CARTA, CFG)
    assert "faltam C2" in reason
    _, reason = planning.validate_proposta("Segue a proposta:\n" + proposta(), CARTA, CFG)
    assert "único objeto JSON" in reason
    item, reason = planning.validate_proposta(f"```json\n{proposta()}\n```", CARTA, CFG)
    assert reason is None
    _, reason = planning.validate_proposta('{"desenho": "a", "desenho": "b"}', CARTA, CFG)
    assert reason is not None


def test_achado_sem_alvo_ou_sem_evidencia_e_recusado():
    ok, reason = planning.validate_auditoria(json.dumps({"escopo": "li o adapter", "achados": [ACHADO]}), CARTA, CFG)
    assert reason is None
    assert [item.kind for item in ok] == ["parecer", "achado"] and ok[1].alvo == ACHADO["alvo"]
    for broken in ({**ACHADO, "alvo": ""}, {**ACHADO, "evidencia": None}, {**ACHADO, "gravidade": "grave"},
                   {**ACHADO, "criterio": "C9"}, {k: v for k, v in ACHADO.items() if k != "padrao"}):
        _, reason = planning.validate_auditoria(json.dumps({"escopo": "x", "achados": [broken]}), CARTA, CFG)
        assert reason is not None, broken
    vazio, reason = planning.validate_auditoria(json.dumps({"escopo": "li tudo", "achados": []}), CARTA, CFG)
    assert reason is None and [item.kind for item in vazio] == ["parecer"]


def test_replica_e_carta():
    alvo = uuid4()
    item, reason = planning.validate_replica(json.dumps({
        "objecoes": [{"alvo": "trava global", "texto": "serializa tudo", "criterio": None}], "o_que_mudou": "nada"}),
        CARTA, CFG, alvo)
    assert reason is None and item.responde_a == alvo and "serializa tudo" in item.body
    _, reason = planning.validate_replica(json.dumps({"objecoes": []}), CARTA, CFG, alvo)
    assert "o_que_mudou" in reason
    _, reason = planning.validate_carta(json.dumps({**CARTA, "criterios": [{"id": "C1", "texto": "x"}]}), CFG)
    assert "C1" in reason and "verificados" in reason
    carta, reason = planning.validate_carta(json.dumps(CARTA), CFG)
    assert reason is None and len(carta.criterios) == 2


def test_papeis_decididos_em_codigo():
    bots = {name: {"id": uuid4(), "provider": provider, "spec": {}} for name, provider in (
        ("g", "claude"), ("a", "claude"), ("b", "codex"), ("i", "claude"), ("c", "codex"), ("d", "claude"),
        ("r", "neo"))}
    roster = list(bots.values())
    papeis = {"guardiao": bots["g"]["id"], "proponente_a": bots["a"]["id"], "proponente_b": bots["b"]["id"],
              "idempotencia": bots["i"]["id"], "concorrencia": bots["c"]["id"], "desempenho": bots["d"]["id"],
              "relator": bots["r"]["id"]}
    required = planning.check_papeis(papeis, roster, CFG.papeis_obrigatorios)
    assert {step.step for step in required} == {"E1:proponente_a", "E1:proponente_b", "E2:proponente_a",
                                                "E2:proponente_b", "E3:idempotencia", "E3:concorrencia",
                                                "E3:desempenho", "E4:relator", "E5:guardiao"}
    with pytest.raises(ValueError, match="Desempenho"):
        planning.check_papeis({k: v for k, v in papeis.items() if k != "desempenho"}, roster, CFG.papeis_obrigatorios)
    with pytest.raises(ValueError, match="cérebro Neo"):
        planning.check_papeis({**papeis, "proponente_a": bots["r"]["id"]}, roster, CFG.papeis_obrigatorios)
    with pytest.raises(ValueError, match="diferentes"):
        planning.check_papeis({**papeis, "proponente_b": bots["a"]["id"]}, roster, CFG.papeis_obrigatorios)


def test_parecer_dado_sobre_carta_anterior_nao_conta():
    bot = uuid4()
    stage = {"carta_hash": None, "status": "em_curso", "blocked_reason": None,
             "required_steps": [{"step": "E1:proponente_a", "author_bot_id": str(bot)}]}
    revision = {"carta": CARTA}
    items = [{"kind": "proposta", "step": "E1:proponente_a", "author_bot_id": bot, "born_in_revision": 2,
              "gravidade": None, "status": "aberto"}]
    codes = lambda desde: [item["code"] for item in blockers(stage, revision, items, desde)]  # noqa: E731
    assert "parecer_ausente" not in codes(2)
    assert "parecer_ausente" in codes(3)


def test_material_obrigatorio_nao_cabe_e_o_opcional_sai_avisado():
    details = {"title": "Etapa", "revision": 1, "plan_path": None, "items": [], "carta_desde": None,
               "current": {"carta": {**CARTA, "regras": ["regra longa " * 300] * 30}}}
    bot = {"id": uuid4(), "spec": {"chat_instructions": "instrução " * 2000}}
    with pytest.raises(planning.PromptOverflow, match="Nada foi cortado"):
        planning.build_prompt("E0", "guardiao", bot, details, {}, CFG)
    details["current"]["carta"] = CARTA
    pequeno = CFG.model_copy(update={"prompt_max_bytes": 8000})
    prompt, omitted, sizes = planning.build_prompt("E0", "guardiao", bot, details, {}, pequeno)
    assert omitted == ["Instruções do bot"] and "Recibo parcial não conta." in prompt
    assert sizes["total"] <= 8000


# ── receita pelas rotas, com banco ──────────────────────────────────────────
EQUIPE = (("guardiao", "Guardião", "claude"), ("proponente_a", "Proponente A", "claude"),
          ("proponente_b", "Proponente B", "codex"), ("idempotencia", "Idempotência", "claude"),
          ("concorrencia", "Concorrência", "codex"), ("desempenho", "Desempenho", "claude"),
          ("relator", "Relator", "neo"))


class MacFalso:
    def __init__(self):
        self.envios: dict[str, dict] = {}      # assignment → payload recebido
        self.respostas: dict[str, str] = {}    # papel → resposta roteirizada
        self.sessoes: dict[str, dict] = {}
        self.papel_do_bot: dict[str, str] = {}

    async def inspecionar(self, device, action, data):
        assert action == "crew.panel.inspect"
        return {"base_sha": None, "profiles": {agent: "a" * 64 for agent in data["agents"]}}

    async def host(self, device, action, data):
        if action == "crew.panel.start":
            self.envios[data["assignment_id"]] = data
            return {"status": "accepted"}
        assert action == "crew.status", action
        payload = self.envios[data["assignment_id"]]
        papel = self.papel_do_bot[payload["task_id"]]
        session = f"ses_20261216_{len(self.sessoes):04d}"
        self.sessoes[session] = {"assignment": data["assignment_id"], "provider": payload["step"]["provider"]}
        return {"status": "panel_answered", "events": [{"seq": data["after"] + 1, "kind": "panel_answered"}],
                "last_seq": data["after"] + 1, "result": {
                    "tree_stopped": True, "zion_session_id": session, "provider_session_id": f"prov-{session}",
                    "base_sha": None, "profile": payload["step"]["profile"], "answer": self.respostas[papel]}}

    async def chamar(self, tool, args):
        assert tool == "record_get"
        info = self.sessoes[args["id"]]
        return {"domain": "etapa", "agent": {"claude": "claude_code", "codex": "codex"}[info["provider"]],
                "agent_session_id": f"prov-{args['id']}", "origin": f"crew:{info['assignment']}", "status": "done"}


@pytest_asyncio.fixture
async def bancada(monkeypatch):
    dsn = os.environ.get("CREW_STAGE_TEST_DSN")
    if not dsn:
        pytest.skip("Informe CREW_STAGE_TEST_DSN com as migrations da Oficina (até st2b3c4d5e6f) num Postgres descartável.")
    db = AsyncPostgresClient(dsn)
    owner = uuid4()
    store = ExecutionStore(db, owner)
    await store.sync_rooms([{"slug": "etapa", "name": "Etapa", "repos": []}], set())
    room = (await store.rooms())[0]
    bots = {}
    for papel, name, provider in EQUIPE:
        bots[papel] = await store.create_bot(name, provider, f"Você é {name}.", {})
    await store.set_room_agents(room["id"], [bot["id"] for bot in bots.values()], 8)
    mac = MacFalso()
    monkeypatch.setattr(planning, "host_request", mac.inspecionar)
    monkeypatch.setattr(execution, "host_request", mac.host)
    monkeypatch.setattr(execution, "get_device_control_broadcaster",
                        lambda: SimpleNamespace(is_connected=lambda _device: True))
    cfg = Crew(enabled=True, max_running_per_account=4, active_per_room=8)
    app = FastAPI()
    app.include_router(crew_stage.router, prefix="/api/v1/crew")
    ctx = crew.Context(store, cfg, None, 10, "mac")
    app.dependency_overrides[crew_stage._context] = lambda: ctx
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://bancada") as http:
        yield SimpleNamespace(http=http, room=room, store=store, db=db, bots=bots, mac=mac, cfg=cfg, ctx=ctx)
    await db.engine.dispose()


async def _ok(response, status=(200, 201)):
    assert response.status_code in status, response.text
    return response.json()


async def _criar(b, carta=None):
    return await _ok(await b.http.post(f"/api/v1/crew/rooms/{b.room['id']}/stages", json={
        "title": "Cancelamento do navegador", "carta": carta or {"objetivo": CARTA["objetivo"]},
        "papeis": {papel: str(bot["id"]) for papel, bot in b.bots.items()}}))


async def _passo(b, stage_id, step, respostas, papeis=None, status=(201,)):
    """Despacha o passo e roda o Mac falso, a verificação e o avanço da receita até o fim."""
    response = await b.http.post(f"/api/v1/crew/stages/{stage_id}/steps", json={
        "step": step, "submission_id": str(uuid4()), **({"papeis": papeis} if papeis else {})})
    details = await _ok(response, status)
    b.mac.respostas.update(respostas)
    async with b.db.get_session() as session:
        from sqlalchemy import text
        rows = (await session.execute(text("""
            SELECT CAST(c.id AS text) AS child, c.owner_agent_id FROM crew_task c
            WHERE c.user_id = :user_id AND c.root_id = :root AND c.recipe = 'panel_answer'
        """), {**b.store.user, "root": UUID(details["dispatched"]["id"])})).mappings().all()
    by_bot = {str(bot["id"]): papel for papel, bot in b.bots.items()}
    for row in rows:
        b.mac.papel_do_bot[row["child"]] = by_bot[str(row["owner_agent_id"])]
    for _ in range(20):
        await execution.cycle(b.store, b.cfg, b.mac)
        if not await b.store.active():
            break
    await planning.advance(b.store)
    return await _ok(await b.http.get(f"/api/v1/crew/stages/{stage_id}"))


def _step(details, key):
    return next(item for item in details["steps"] if item["step"] == key)


def _role(details, step, papel):
    return next(item for item in _step(details, step)["roles"] if item["papel"] == papel)


def _prompt(b, papel, step):
    for payload in b.mac.envios.values():
        if b.mac.papel_do_bot.get(payload["task_id"]) == papel and f"passo {step}" in payload["request"]:
            found = payload
    return found


@pytest.mark.asyncio
async def test_receita_e0_a_e3_pelas_rotas(bancada):
    b = bancada
    stage = await _criar(b)
    sid = stage["id"]
    assert {step["step"] for step in stage["required_steps"]} >= {"E1:proponente_a", "E3:concorrencia", "E4:relator"}
    assert _step(stage, "E0")["available"] and not _step(stage, "E1")["available"]
    assert _step(stage, "E1")["reason"] == "Sem carta aprovada, não há passo seguinte."

    # E0: carta fora do formato é recusada; a válida vira revisão e espera o Daniel.
    sem_verificacao = json.dumps({**CARTA, "criterios": [{"id": "C1", "texto": "x", "verificacao": ""}]})
    details = await _passo(b, sid, "E0", {"guardiao": sem_verificacao})
    assert _role(details, "E0", "guardiao")["status"] == "recusado"
    assert details["revision"] == 1 and _step(details, "E0")["available"]
    envio = _prompt(b, "guardiao", "E0")
    assert envio["step"]["answer_max_chars"] == planning.answer_limit("E0", CFG)
    assert envio["step"]["zion_read"] is False and CARTA["objetivo"] in envio["request"]
    details = await _passo(b, sid, "E0", {"guardiao": json.dumps(CARTA)})
    assert _role(details, "E0", "guardiao")["status"] == "gravado"
    assert details["revision"] == 2 and details["status"] == "carta"
    assert details["current"]["carta"]["criterios"][1]["texto"] == "Recibo parcial não conta."
    details = await _ok(await b.http.post(f"/api/v1/crew/stages/{sid}/carta/approve",
                                          json={"revision_hash": details["revision_hash"]}))
    assert details["status"] == "em_curso" and _step(details, "E1")["available"]

    # E1: a proposta sem os campos é recusada; o outro papel grava.
    marca_a = "MARCA-A " + "a" * 1300 + " FIM-A"
    marca_b = "MARCA-B " + "b" * 1300 + " FIM-B"
    details = await _passo(b, sid, "E1", {"proponente_a": proposta(marca_a), "proponente_b": proposta(reversao=True)})
    assert _role(details, "E1", "proponente_a")["status"] == "gravado"
    assert _role(details, "E1", "proponente_b")["status"] == "recusado"
    assert "reversao" in _role(details, "E1", "proponente_b")["reason"]
    assert _step(details, "E2")["reason"] == "A réplica cruzada precisa das duas propostas. Falta a de Proponente B."
    assert _step(details, "E1")["pending"] == ["proponente_b"]
    details = await _passo(b, sid, "E1", {"proponente_b": proposta(marca_b)})
    assert _role(details, "E1", "proponente_b")["status"] == "gravado"

    # E2: cada proponente recebe a proposta inteira do outro, sem o corte de 1.200.
    replica = json.dumps({"objecoes": [{"alvo": "trava", "texto": "serializa", "criterio": "C1"}], "o_que_mudou": "nada"})
    details = await _passo(b, sid, "E2", {"proponente_a": replica, "proponente_b": replica})
    prompt_a = _prompt(b, "proponente_a", "E2")["request"]
    prompt_b = _prompt(b, "proponente_b", "E2")["request"]
    assert "FIM-B" in prompt_a and "FIM-A" in prompt_b
    assert prompt_a.index("FIM-B") > prompt_a.index("Proposta do outro proponente")
    propostas = {item["step"]: item for item in details["items"] if item["kind"] == "proposta"}
    replicas = {item["step"]: item for item in details["items"] if item["kind"] == "replica"}
    assert replicas["E2:proponente_a"]["responde_a"] == propostas["E1:proponente_b"]["id"]
    assert replicas["E2:proponente_b"]["responde_a"] == propostas["E1:proponente_a"]["id"]

    # E3: os achados chegam estruturados; achado sem alvo é recusado; auditoria sem achado conta pelo parecer.
    details = await _passo(b, sid, "E3", {
        "idempotencia": json.dumps({"escopo": "li", "achados": [{**ACHADO, "alvo": ""}]}),
        "concorrencia": json.dumps({"escopo": "li o adapter e o cancel", "achados": [ACHADO]}),
        "desempenho": json.dumps({"escopo": "nada a medir aqui", "achados": []}),
    })
    prompt_c = _prompt(b, "concorrencia", "E3")["request"]
    assert all(marca in prompt_c for marca in ("FIM-A", "FIM-B", "serializa"))
    assert _role(details, "E3", "idempotencia")["status"] == "recusado"
    assert "alvo" in _role(details, "E3", "idempotencia")["reason"]
    achado = next(item for item in details["items"] if item["kind"] == "achado")
    assert (achado["alvo"], achado["gravidade"], achado["criterio"], achado["step"]) == (
        ACHADO["alvo"], "bloqueante", "C1", "E3:concorrencia")
    assert {item["step"] for item in details["items"] if item["kind"] == "parecer"} == {"E3:concorrencia", "E3:desempenho"}
    codes = {(item["code"], item.get("ref")) for item in details["blockers"]}
    assert ("parecer_ausente", "E3:idempotencia") in codes and ("parecer_ausente", "E4:relator") in codes
    assert ("parecer_ausente", "E3:desempenho") not in codes
    assert any(code == "achado_bloqueante_aberto" for code, _ in codes)
    assert _step(details, "E3")["pending"] == ["idempotencia"]
    assert _step(details, "E4")["reason"] == "Este passo chega na P3."

    # O avanço é idempotente: rodar de novo não duplica itens nem revisões.
    await planning.advance(b.store)
    again = await _ok(await b.http.get(f"/api/v1/crew/stages/{sid}"))
    assert len(again["items"]) == len(details["items"]) and again["revision"] == details["revision"]


@pytest.mark.asyncio
async def test_resposta_acima_do_teto_bloqueia_sem_cortar_e_desbloqueia(bancada):
    b = bancada
    stage = await _criar(b, CARTA)
    sid = stage["id"]
    stage = await _ok(await b.http.post(f"/api/v1/crew/stages/{sid}/carta/approve",
                                        json={"revision_hash": stage["revision_hash"]}))
    longa = "x" * (planning.answer_limit("E1", CFG) + 1)
    details = await _passo(b, sid, "E1", {"proponente_a": longa, "proponente_b": proposta()})
    role = _role(details, "E1", "proponente_a")
    assert role["status"] == "falhou" and "teto" in role["reason"]
    assert details["status"] == "bloqueada" and "Proponente A em E1" in details["blocked_reason"]
    assert not _step(details, "E1")["available"]
    assert not any(item["step"] == "E1:proponente_a" for item in details["items"])
    details = await _ok(await b.http.post(f"/api/v1/crew/stages/{sid}/unblock", json={"version": details["version"]}))
    assert details["status"] == "em_curso" and _step(details, "E1")["pending"] == ["proponente_a"]


@pytest.mark.asyncio
async def test_material_que_nao_cabe_bloqueia_no_despacho(bancada):
    b = bancada
    enorme = {"objetivo": "x", "regras": ["regra " * 600] * 30}
    stage = await _criar(b, enorme)
    response = await b.http.post(f"/api/v1/crew/stages/{stage['id']}/steps",
                                 json={"step": "E0", "submission_id": str(uuid4())})
    assert response.status_code == 409 and "Nada foi cortado" in response.json()["detail"]
    details = await _ok(await b.http.get(f"/api/v1/crew/stages/{stage['id']}"))
    assert details["status"] == "bloqueada" and not b.mac.envios


@pytest.mark.asyncio
async def test_despacho_duplo_e_reenvio_com_a_mesma_chave(bancada):
    b = bancada
    stage = await _criar(b, CARTA)
    sid = stage["id"]
    await _ok(await b.http.post(f"/api/v1/crew/stages/{sid}/carta/approve", json={"revision_hash": stage["revision_hash"]}))
    key = str(uuid4())
    body = {"step": "E1", "submission_id": key}
    first, second, other = await asyncio.gather(
        b.http.post(f"/api/v1/crew/stages/{sid}/steps", json=body),
        b.http.post(f"/api/v1/crew/stages/{sid}/steps", json=body),
        b.http.post(f"/api/v1/crew/stages/{sid}/steps", json={"step": "E1", "submission_id": str(uuid4())}))
    assert sorted(item.status_code for item in (first, second, other)) == [200, 201, 409]
    roots = await b.store._list("SELECT id FROM crew_task WHERE user_id = :user_id AND recipe = 'planejamento'")
    assert len(roots) == 1
    tarefas = await b.store.tasks(b.room["id"])
    assert all(task["recipe"] != "planejamento" for task in tarefas)


@pytest.mark.asyncio
async def test_cancelar_a_etapa_descarta_o_passo_em_curso(bancada):
    b = bancada
    stage = await _criar(b, CARTA)
    sid = stage["id"]
    stage = await _ok(await b.http.post(f"/api/v1/crew/stages/{sid}/carta/approve",
                                        json={"revision_hash": stage["revision_hash"]}))
    await _ok(await b.http.post(f"/api/v1/crew/stages/{sid}/steps", json={"step": "E1", "submission_id": str(uuid4())}))
    await _ok(await b.http.post(f"/api/v1/crew/stages/{sid}/cancel", json={"version": stage["version"]}))
    await planning.advance(b.store)
    roots = await b.store._list("""
        SELECT status, approval->'processed' AS processed FROM crew_task WHERE user_id = :user_id AND recipe = 'planejamento'
    """)
    assert roots[0]["status"] == "cancelled"
    assert {item["status"] for item in roots[0]["processed"].values()} == {"descartado"}
    stopped = await b.store._list("SELECT stop_requested FROM crew_assignment WHERE user_id = :user_id")
    assert all(row["stop_requested"] for row in stopped)


@pytest.mark.asyncio
async def test_reaplicar_o_resultado_nao_duplica(bancada):
    """Um reinício entre a gravação na etapa e a marca na raiz: o reenvio devolve o mesmo resultado."""
    b = bancada
    stage = await _criar(b)
    sid = stage["id"]
    stages = crew_stage.StageStore(b.db, b.store.user["user_id"])
    details = await stages.get(UUID(sid))
    approval = {"stage": {"id": sid, "step": "E0", "revision": 1,
                          "carta_hash": planning.carta_hash(details["current"]["carta"])}}
    info = {"bot_id": str(b.bots["guardiao"]["id"]), "label": "Guardião"}
    row = {"status": "delivered", "result": {"answer": json.dumps(CARTA)}}
    first = await planning._apply(stages, approval, "guardiao", info, row, CFG)
    second = await planning._apply(stages, approval, "guardiao", info, row, CFG)
    assert first == second == {"status": "gravado", "revision": 2}
    await _ok(await b.http.post(f"/api/v1/crew/stages/{sid}/carta/approve",
                                json={"revision_hash": (await stages.get(UUID(sid)))["revision_hash"]}))
    approval["stage"] = {**approval["stage"], "step": "E1", "revision": 2,
                         "carta_hash": planning.carta_hash((await stages.get(UUID(sid)))["current"]["carta"])}
    info = {"bot_id": str(b.bots["proponente_a"]["id"]), "label": "Proponente A"}
    row = {"status": "delivered", "result": {"answer": proposta()}}
    first = await planning._apply(stages, approval, "proponente_a", info, row, CFG)
    second = await planning._apply(stages, approval, "proponente_a", info, row, CFG)
    assert first["status"] == "gravado" and first == second
    assert len((await stages.get(UUID(sid)))["items"]) == 1


@pytest.mark.asyncio
async def test_prazo_conta_do_inicio_do_papel_e_bloqueia(bancada):
    """Papel esperando a vez na fila não perde o prazo; papel rodando além do prazo bloqueia a etapa."""
    from sqlalchemy import text

    b = bancada
    stage = await _criar(b, CARTA)
    sid = stage["id"]
    stage = await _ok(await b.http.post(f"/api/v1/crew/stages/{sid}/carta/approve",
                                        json={"revision_hash": stage["revision_hash"]}))
    await _ok(await b.http.post(f"/api/v1/crew/stages/{sid}/steps", json={"step": "E1", "submission_id": str(uuid4())}))
    async with b.db.get_session() as session:
        # A ficou na fila desde cedo (sem started_at); B começou há mais que o prazo.
        await session.execute(text("""
            UPDATE crew_assignment a SET status = CASE WHEN t.owner_agent_id = :b THEN 'running' ELSE 'queued' END,
                started_at = CASE WHEN t.owner_agent_id = :b THEN now() - interval '1 day' END
            FROM crew_task t WHERE (t.user_id, t.id) = (a.user_id, a.task_id) AND a.user_id = :user_id
        """), {**b.store.user, "b": b.bots["proponente_b"]["id"]})
        await session.commit()
    await planning.advance(b.store)
    details = await _ok(await b.http.get(f"/api/v1/crew/stages/{sid}"))
    assert _role(details, "E1", "proponente_a")["status"] == "na_fila"
    assert _role(details, "E1", "proponente_b")["status"] == "prazo"
    assert details["status"] == "bloqueada" and "Proponente B não respondeu" in details["blocked_reason"]
    stopped = await b.store._list("""
        SELECT a.stop_requested, t.owner_agent_id FROM crew_assignment a JOIN crew_task t
        ON (t.user_id, t.id) = (a.user_id, a.task_id) WHERE a.user_id = :user_id
    """)
    assert {row["owner_agent_id"]: row["stop_requested"] for row in stopped} == {
        b.bots["proponente_a"]["id"]: False, b.bots["proponente_b"]["id"]: True}
