"""O turno de canal (docs/canais-plan.md §5, §7) e a D1 no porteiro (§13), com dublês."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest

from core.channels.router import BlockView, Evidence


def _bloco(channel, title, keywords, *, key=None, neo=None, neo_ago=None) -> BlockView:
    agora = datetime.now(timezone.utc)
    return BlockView(session_id=uuid4(), channel=channel, key=key, title=title, keywords=tuple(keywords),
                     last_activity_at=agora - timedelta(minutes=neo_ago or 60),
                     last_neo_text=neo, last_neo_at=agora - timedelta(minutes=neo_ago) if neo_ago else None)


class _Store:
    def __init__(self, db) -> None:
        self.criados: list = []
        _Store.ultimo = self

    async def channel_kind(self, user_id, slug):
        if slug not in ("geral", "agenda"):
            raise ValueError(f"canal desconhecido: {slug!r}")
        return "general" if slug == "geral" else "schedule"

    async def session_for(self, user_id, block, **kw):
        sid = uuid4()
        self.criados.append(("ponte", block, kw, sid))
        return sid

    async def new_block(self, user_id, slug, *, title, keywords=()):
        sid = uuid4()
        self.criados.append(("novo", title, keywords, sid))
        return sid

    async def recent_results(self, session_id, n=3, max_chars=600):
        return [{"content": "Belobug assumiu a liderança com 77,4%.", "created_at": "2026-11-25T12:24:00"}]


@pytest.fixture(autouse=True)
def _sem_sombra(monkeypatch):
    """O que estes testes medem é o roteador: a sombra do juiz (J2) fica desligada, qualquer
    que seja o ``judge_mode`` do neo.toml de verdade (ela tem os testes dela)."""
    from core.channels import judge

    monkeypatch.setattr(judge.JudgeSettings, "from_ajustes", classmethod(lambda cls: judge.JudgeSettings()))


def _svc():
    from modules.desktop.ai_service import AIService

    svc = AIService.__new__(AIService)
    svc.db = object()
    return svc


@pytest.mark.asyncio
async def test_portwatch_no_geral_cria_a_ponte_com_o_contexto_da_tarefa(monkeypatch) -> None:
    pw = _bloco("agenda", "Portwatch GTA VI", ("portwatch", "gta"), key="task:t1", neo="XCL subiu.", neo_ago=95)

    async def candidatos(db, user_id, **kw):
        return [pw]

    async def sem_banco(db, user_id, text, blocks):
        return None  # o banco falhou: a R3 cai nas keywords

    monkeypatch.setattr("core.channels.ChannelStore", _Store)
    monkeypatch.setattr("core.channels.store.route_candidates", candidatos)
    monkeypatch.setattr("core.channels.store.route_evidence", sem_banco)

    rota, ctx = await _svc()._route_channel_turn(uuid4(), "o portwatch mudou algo?", {"channel": "geral"})

    tipo, block, kw, sid = _Store.ultimo.criados[0]
    assert tipo == "ponte" and block.key == f"bridge:{pw.session_id}" and block.channel == "geral"
    assert kw["metadata"]["bridge_session_id"] == str(pw.session_id)
    assert rota["rule"] == "R3" and UUID(rota["session_id"]) == sid and rota["bridge_to"] == str(pw.session_id)
    assert "Portwatch GTA VI" in ctx and "Belobug" in ctx and "#agenda" in ctx


@pytest.mark.asyncio
async def test_assunto_novo_no_geral_abre_bloco(monkeypatch) -> None:
    async def candidatos(db, user_id, **kw):
        return []

    monkeypatch.setattr("core.channels.ChannelStore", _Store)
    monkeypatch.setattr("core.channels.store.route_candidates", candidatos)

    rota, ctx = await _svc()._route_channel_turn(uuid4(), "me lembra de pagar a internet amanhã",
                                                 {"channel": "geral"})

    tipo, title, keywords, sid = _Store.ultimo.criados[0]
    # Sem palavras do assunto tiradas da 1ª mensagem: ela fica no corpo, que a R3 lê.
    assert tipo == "novo" and title.startswith("me lembra de pagar") and keywords == ()
    assert rota["rule"] == "R6" and UUID(rota["session_id"]) == sid and ctx is None


@pytest.mark.asyncio
async def test_palavra_do_corpo_leva_ao_bloco(monkeypatch) -> None:
    """"e o ZETTROX?" estava só na resposta do Neo (25/11): antes abria bloco novo."""
    volta = _bloco("geral", "Enquanto você estava fora · 25/11", ("portwatch", "gta"), key="arrival:2026-11-25")
    disco = _bloco("geral", "quanto espaço livre tem no meu disco?", ())

    async def candidatos(db, user_id, **kw):
        return [volta, disco]

    async def evidencia(db, user_id, text, blocks):
        assert text == "e o ZETTROX?" and blocks == [volta, disco]
        return Evidence(weight={"zettrox": 4.81}, body={volta.session_id: frozenset({"zettrox"})})

    monkeypatch.setattr("core.channels.ChannelStore", _Store)
    monkeypatch.setattr("core.channels.store.route_candidates", candidatos)
    monkeypatch.setattr("core.channels.store.route_evidence", evidencia)

    rota, ctx = await _svc()._route_channel_turn(uuid4(), "e o ZETTROX?", {"channel": "geral"})

    assert rota["rule"] == "R3" and rota["session_id"] == str(volta.session_id) and ctx is None
    assert "zettrox" in rota["why"] and "conversa" in rota["why"]
    assert _Store.ultimo.criados == []


@pytest.mark.asyncio
async def test_canal_desconhecido_falha_e_o_chamador_segue(monkeypatch) -> None:
    monkeypatch.setattr("core.channels.ChannelStore", _Store)
    with pytest.raises(ValueError):
        await _svc()._route_channel_turn(uuid4(), "oi", {"channel": "email"})


def test_contexto_da_ponte_entra_no_contexto_do_turno() -> None:
    from modules.desktop.ai_service import AIService

    ctx = AIService._build_system_context({"channel_bridge_context": "## Sobre \"Portwatch\""})
    assert ctx and "Sobre \"Portwatch\"" in ctx


# ── D1: uma pergunta em aberto por canal ──────────────────────────────────


def _cfg(on: bool):
    return lambda: SimpleNamespace(channels=SimpleNamespace(
        attention_blocks=on, open_question_min=10, focus_min=3, short_max_tokens=3, similarity_enabled=False,
        block_idle_min=30, reopen_max_days=2, body_match=True, subject_min=3.3, subject_term_min=1.5,
        subject_anchor_min=2.5,
    ))


@pytest.mark.asyncio
async def test_pergunta_em_aberto_no_geral_segura_o_proximo_contato(monkeypatch) -> None:
    from core.attention import release

    aberta = _bloco("geral", "Bom dia · 25/11", ("bom dia",), neo="Quer ouvir as notícias?", neo_ago=2)

    async def candidatos(db, user_id, **kw):
        return [aberta]

    monkeypatch.setattr("shared.ajustes.ajustes", _cfg(True))
    monkeypatch.setattr("core.channels.store.route_candidates", candidatos)
    cfg = SimpleNamespace(urgent_threshold=95)
    now = datetime.now(timezone.utc)

    assert await release._open_question_hold(None, uuid4(), [{"urgency": 45}], now, cfg) == "Bom dia · 25/11"
    # urgente fura
    assert await release._open_question_hold(None, uuid4(), [{"urgency": 99}], now, cfg) is None


@pytest.mark.asyncio
async def test_sem_canais_a_d1_nao_vale(monkeypatch) -> None:
    from core.attention import release

    async def nunca(*a, **k):
        raise AssertionError("canal desligado não lê blocos")

    monkeypatch.setattr("shared.ajustes.ajustes", _cfg(False))
    monkeypatch.setattr("core.channels.store.route_candidates", nunca)
    assert await release._open_question_hold(None, uuid4(), [], datetime.now(timezone.utc),
                                             SimpleNamespace(urgent_threshold=95)) is None


@pytest.mark.asyncio
async def test_pick_new_abre_bloco_mesmo_citando_outro(monkeypatch) -> None:
    """O ícone de bloco novo do compositor: ``channel_pick = "new"`` (26/11)."""
    pw = _bloco("agenda", "Portwatch GTA VI", ("portwatch", "gta"), key="task:t1", neo="XCL subiu.", neo_ago=95)

    async def candidatos(db, user_id, **kw):
        return [pw]

    async def sem_banco(db, user_id, text, blocks):
        return None

    monkeypatch.setattr("core.channels.ChannelStore", _Store)
    monkeypatch.setattr("core.channels.store.route_candidates", candidatos)
    monkeypatch.setattr("core.channels.store.route_evidence", sem_banco)

    rota, ctx = await _svc()._route_channel_turn(uuid4(), "o portwatch mudou algo?",
                                                 {"channel": "geral", "channel_pick": "new"})

    tipo, title, keywords, sid = _Store.ultimo.criados[0]
    assert tipo == "novo" and title == "o portwatch mudou algo?"
    assert rota["rule"] == "R1" and UUID(rota["session_id"]) == sid and rota["bridge_to"] is None and ctx is None


@pytest.mark.asyncio
async def test_sombra_que_nao_dispara_nao_tira_a_rota(monkeypatch) -> None:
    """Sombra ligada e o disparo falha (aqui: serviço sem ``_bg_tasks``): a rota sai igual."""
    from core.channels import judge

    async def candidatos(db, user_id, **kw):
        return []

    monkeypatch.setattr(judge.JudgeSettings, "from_ajustes",
                        classmethod(lambda cls: judge.JudgeSettings(mode="shadow")))
    monkeypatch.setattr("core.channels.ChannelStore", _Store)
    monkeypatch.setattr("core.channels.store.route_candidates", candidatos)
    svc = _svc()
    svc.llm = object()
    rota, _ = await svc._route_channel_turn(uuid4(), "me lembra de pagar a internet amanhã", {"channel": "geral"})
    assert rota["rule"] == "R6" and rota["route_id"]
