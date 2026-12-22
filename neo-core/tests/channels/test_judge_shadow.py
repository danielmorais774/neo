"""A sombra do juiz (J2) e as sugestões do compositor (J3), docs/canais-contexto-plan.md.

Blocos inventados: nada de conversa real no repo (é público).
"""

from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from core.channels import judge as j
from core.channels import store as store_module
from core.channels import suggestions as sug
from core.channels.router import BlockView, Settings, route

AGORA = datetime(2026, 11, 27, 1, 43, tzinfo=timezone.utc)
RS = Settings()
JS = j.JudgeSettings(mode="shadow", suggest_enabled=True)


def _b(channel="off-topic", *, title, ago_min, user_ago=None):
    return BlockView(session_id=uuid4(), channel=channel, key=None, title=title, keywords=(),
                     last_activity_at=AGORA - timedelta(minutes=ago_min),
                     last_user_at=AGORA - timedelta(minutes=user_ago) if user_ago is not None else None)


def _msgs(*blocks):
    return {b.session_id: [{"role": "user", "content": f"pergunta sobre {b.title}", "created_at": AGORA},
                           {"role": "assistant", "content": f"resposta sobre {b.title}", "created_at": AGORA}]
            for b in blocks}


def _llm(raw, chamadas=None):
    async def call(system, user, max_tokens, temperature):
        if chamadas is not None:
            chamadas.append(user)
        if isinstance(raw, Exception):
            raise raw
        return '{"continua": true}' if system == j.CONFIRM_SYSTEM else raw
    return call


@pytest.fixture
def mundo(monkeypatch):
    jogo = _b(title="o jogo tem como jogar só com o herói…", ago_min=1, user_ago=1.1)
    filas = _b(title="qual a melhor fila, a ou b?", ago_min=170, user_ago=171)
    blocks = [jogo, filas]

    async def fake_block_messages(db, ids, *, per_block):
        return {k: v for k, v in _msgs(*blocks).items() if k in ids}

    monkeypatch.setattr(store_module, "block_messages", fake_block_messages)
    return jogo, filas, blocks


# ── J2: o voto ───────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_voto_da_sombra_no_caso_da_lucia(mundo):
    jogo, filas, blocks = mundo
    text = "eu vi que tinha como deixar ela na cadeia"
    r = route(text, "off-topic", "general", blocks, AGORA, settings=RS)
    vote = await j.shadow_vote(None, _llm('{"bloco": "A", "certeza": "alta", "motivo": "ela = a personagem"}'),
                               text=text, channel="off-topic", blocks=blocks, evidence=None, route=r,
                               now=AGORA, rs=RS, s=JS)
    assert vote["mode"] == "shadow" and vote["needs_judge"] is True
    assert vote["code"] == "novo" and vote["dest"] == str(jogo.session_id)
    assert vote["accepted"] is True and vote["would_go"] == str(jogo.session_id)
    assert vote["letter"] == "A" and vote["certeza"] == "alta" and vote["candidates"] == 2
    json.dumps(vote)  # vai para o jsonb


@pytest.mark.asyncio
async def test_sombra_vota_tambem_onde_o_codigo_tem_certeza(mundo):
    jogo, filas, blocks = mundo
    r = route("e o outro?", "off-topic", "general", blocks, AGORA, settings=RS)  # R5: curta + foco
    vote = await j.shadow_vote(None, _llm('{"bloco": "B", "certeza": "alta", "motivo": "m"}'), text="e o outro?",
                               channel="off-topic", blocks=blocks, evidence=None, route=r, now=AGORA, rs=RS, s=JS)
    assert r.rule == "R5" and vote["needs_judge"] is False
    assert vote["dest"] == str(filas.session_id) and vote["accepted"] is False  # o código nem chamaria
    assert vote["accepted_if_called"] is True
    assert vote["would_go"] == vote["code"] == str(jogo.session_id)


@pytest.mark.asyncio
async def test_sombra_nao_vota_na_escolha_dele_e_registra_falha(mundo):
    jogo, filas, blocks = mundo
    r1 = route("sim", "off-topic", "general", blocks, AGORA, pick=jogo.session_id, settings=RS)
    assert await j.shadow_vote(None, _llm("x"), text="sim", channel="off-topic", blocks=blocks, evidence=None,
                               route=r1, now=AGORA, rs=RS, s=JS) is None
    r = route("algo totalmente diferente agora", "off-topic", "general", blocks, AGORA, settings=RS)
    vote = await j.shadow_vote(None, _llm(RuntimeError("402 Payment Required")), text="algo", channel="off-topic",
                               blocks=blocks, evidence=None, route=r, now=AGORA, rs=RS, s=JS)
    assert vote["error"] == "erro: 402 Payment Required" and "dest" not in vote


@pytest.mark.asyncio
async def test_sem_candidato_nao_chama(monkeypatch):
    async def nada(db, ids, *, per_block):
        return {}

    monkeypatch.setattr(store_module, "block_messages", nada)
    chamadas: list = []
    r = route("primeira mensagem do canal", "novo-canal", "general", [], AGORA, settings=RS)
    vote = await j.shadow_vote(None, _llm("x", chamadas), text="primeira", channel="novo-canal", blocks=[],
                               evidence=None, route=r, now=AGORA, rs=RS, s=JS)
    assert vote["skipped"] == "sem candidato" and chamadas == []


# ── J2: gravar e medir ───────────────────────────────────────────────────────

class _Db:
    def __init__(self, rowcounts):
        self.rowcounts, self.params = list(rowcounts), []

    @asynccontextmanager
    async def get_session(self):
        db = self

        class _S:
            async def execute(self, stmt, params):
                db.params.append(params)

                class _R:
                    rowcount = db.rowcounts.pop(0) if db.rowcounts else 0
                return _R()

            async def commit(self):
                pass
        yield _S()


@pytest.mark.asyncio
async def test_grava_o_voto_pela_route_id():
    db, sid = _Db([1]), uuid4()
    assert await store_module.save_route_vote(db, sid, "rid-1", {"dest": "novo", "ms": 900}, wait_s=1)
    p = db.params[0]
    assert p["s"] == sid and p["rid"] == "rid-1" and json.loads(p["v"]) == {"dest": "novo", "ms": 900}


@pytest.mark.asyncio
async def test_sem_a_mensagem_desiste_no_prazo():
    assert await store_module.save_route_vote(_Db([0]), uuid4(), "rid", {}, wait_s=0) is False


def test_medida_da_sombra():
    a, b = str(uuid4()), str(uuid4())
    rows = [
        {"rule": "R6", "judge": {"dest": a, "code": "novo", "accepted": True, "ms": 900}, "moved_to": a, "first": False},
        {"rule": "R6", "judge": {"dest": "novo", "code": "novo", "accepted": False, "ms": 1100}, "moved_to": None},
        {"rule": "R3", "judge": {"dest": b, "code": b, "accepted": False, "ms": 1300}, "moved_to": None},
        {"rule": "R5", "judge": {"dest": "novo", "code": a, "ms": 2000}, "moved_to": str(uuid4()), "first": True},
        {"rule": "R6", "judge": {"error": "prazo de 10 s", "ms": 10000}, "moved_to": None},
    ]
    m = store_module.judge_stats(rows)
    assert m["votes"] == 4 and m["errors"] == 1
    assert m["by_rule"]["R6"] == {"votes": 2, "agree": 1, "would_change": 1}
    assert m["by_rule"]["R3"]["agree"] == 1
    assert m["moved"] == 2 and m["moved_model_right"] == 2  # um pelo id, outro "novo" num bloco que ela abriu
    assert m["ms_p50"] == 1300 and m["ms_p95"] == 2000


# ── J2: o turno dispara a sombra ─────────────────────────────────────────────

@pytest.mark.asyncio
async def test_turno_dispara_a_sombra_so_com_ela_ligada(monkeypatch, mundo):
    from modules.desktop.ai_service import AIService

    jogo, filas, blocks = mundo
    gravados, agendados = [], []

    class _Fake:
        db, llm = None, object()

        def _spawn_bg(self, coro, *, name):
            agendados.append((name, coro))

    async def fake_vote(db, llm, **kw):
        return {"dest": "novo", "letter": None, "ms": 800}

    async def fake_save(db, sid, rid, vote, *, wait_s):
        gravados.append((sid, rid, vote, wait_s))
        return True

    async def fake_cfg(db, role):
        return {"provider": "openrouter", "model": "anthropic/claude-haiku-5.5"}

    import modules.model_config as mc

    monkeypatch.setattr(j, "shadow_vote", fake_vote)
    monkeypatch.setattr(store_module, "save_route_vote", fake_save)
    monkeypatch.setattr(mc, "get_model_config", fake_cfg)
    r = route("eu vi que tinha como deixar ela na cadeia", "off-topic", "general", blocks, AGORA, settings=RS)

    monkeypatch.setattr(j.JudgeSettings, "from_ajustes", classmethod(lambda cls: j.JudgeSettings(mode="off")))
    AIService._judge_shadow(_Fake(), "x", "off-topic", blocks, None, r, jogo.session_id, "rid-1", RS)
    assert agendados == []

    monkeypatch.setattr(j.JudgeSettings, "from_ajustes", classmethod(lambda cls: JS))
    AIService._judge_shadow(_Fake(), "x", "off-topic", blocks, None, r, jogo.session_id, "rid-1", RS)
    [(nome, coro)] = agendados
    assert nome == "judge-shadow-rid-1"
    await coro
    [(sid, rid, vote, wait_s)] = gravados
    assert sid == jogo.session_id and rid == "rid-1" and wait_s == JS.shadow_timeout_s
    assert vote["model"] == "anthropic/claude-haiku-5.5"


# ── J3: sugestões ────────────────────────────────────────────────────────────

@pytest.fixture
def canal(monkeypatch, mundo):
    jogo, filas, blocks = mundo
    estado = {"last": (uuid4(), "assistant")}
    sug.clear()

    async def fake_last(db, user_id, slug):
        return estado["last"]

    async def fake_cands(db, user_id):
        return blocks

    monkeypatch.setattr(store_module, "last_message", fake_last)
    monkeypatch.setattr(store_module, "route_candidates", fake_cands)
    return jogo, filas, estado


RAW = '{"sugestoes": [{"texto": "e o herói pode ir sozinho?", "bloco": "A"}, {"texto": "e qual escala melhor?", "bloco": "B"}]}'


@pytest.mark.asyncio
async def test_sugestoes_geram_uma_vez_por_mensagem(canal):
    jogo, filas, estado = canal
    chamadas: list = []
    u = uuid4()
    out = await sug.suggestions_for(None, _llm(RAW, chamadas), u, "off-topic", JS)
    assert out["enabled"] and [i["text"] for i in out["items"]] == ["e o herói pode ir sozinho?", "e qual escala melhor?"]
    assert out["items"][0]["session_id"] == str(jogo.session_id) and out["based_on"] == str(estado["last"][0])
    assert "[A] #off-topic" in chamadas[0]
    await sug.suggestions_for(None, _llm(RAW, chamadas), u, "off-topic", JS)
    assert len(chamadas) == 1  # mesma última mensagem: do cache
    estado["last"] = (uuid4(), "assistant")
    await sug.suggestions_for(None, _llm(RAW, chamadas), u, "off-topic", JS)
    assert len(chamadas) == 2


@pytest.mark.asyncio
async def test_sugestoes_esperam_o_neo_e_param_desligadas(canal):
    _, _, estado = canal
    chamadas: list = []
    estado["last"] = (uuid4(), "user")
    out = await sug.suggestions_for(None, _llm(RAW, chamadas), uuid4(), "off-topic", JS)
    assert out["items"] == [] and out["waiting"] and chamadas == []
    off = await sug.suggestions_for(None, _llm(RAW, chamadas), uuid4(), "off-topic", j.JudgeSettings())
    assert off == {"enabled": False, "based_on": None, "items": []}
    assert (await sug.suggestions_for(None, None, uuid4(), "off-topic", JS))["enabled"] is False


@pytest.mark.asyncio
async def test_sugestoes_uma_geracao_por_vez_e_falha_vira_vazio(canal):
    chamadas: list = []

    async def lento(system, user, max_tokens, temperature):
        chamadas.append(1)
        await asyncio.sleep(0.05)
        return RAW

    u = uuid4()
    a, b = await asyncio.gather(sug.suggestions_for(None, lento, u, "off-topic", JS),
                                sug.suggestions_for(None, lento, u, "off-topic", JS))
    assert len(chamadas) == 1 and a["items"] == b["items"]
    sug.clear()
    falha = await sug.suggestions_for(None, _llm(RuntimeError("caiu")), uuid4(), "off-topic", JS)
    assert falha["items"] == []
