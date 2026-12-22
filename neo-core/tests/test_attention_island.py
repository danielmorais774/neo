"""Saudação curta na ilha da notch e o bom dia sem a agenda (§22, 27/11).

O caso real (contato 1c6ec69c, sessão 306d6a51): o redator escreveu "Bom dia,
Daniel. As notícias de hoje estão prontas…", a trava ``mentions_items`` recusou
porque o texto não citava o resultado do Portwatch guardado 2 min antes, e o
template despejou a rotina do dia inteira, as horas de ontem e a linha crua do
resultado (markdown cortado no meio da palavra).
"""

from __future__ import annotations

import asyncio
from datetime import datetime
from uuid import uuid4

import pytest

from core.attention import composer as cp
from core.attention import island
from shared.ajustes import AttentionIsland
from tests.test_attention_f3 import bom_dia  # noqa: F401 — fixture

CFG = AttentionIsland()
MANHA = datetime(2026, 11, 27, 8, 22)
BOM_DIA = "Bom dia, Daniel. As notícias de hoje estão prontas, são 18 tópicos e quase 5 minutos de áudio. Quer ouvir?"
PORTWATCH = ("O andamento do port de GTA VI para PC no PortWatch está assim:\n\n* **Líder:** Belobug "
             "(Belobug/VIctory-Belobug-AMD), com **91.3%** de progresso.")


# ── a regra (pura) ──────────────────────────────────────────────────────────


def test_saudacao_curta_sem_item_vai_para_a_ilha():
    out = island.fit(BOM_DIA, trigger="first_of_day", items=[], items_in_text=False, mode="text", cfg=CFG,
                     now_local=MANHA, news=True)
    assert out == {"text": BOM_DIA, "hold_s": 8.4, "icon": "morning", "title": "Bom dia",
                   "busy_wait_s": CFG.busy_wait_s, "action": "news"}
    sem_noticias = island.fit(BOM_DIA, trigger="first_of_day", items=[], items_in_text=False, mode="text",
                              cfg=CFG, now_local=MANHA)
    assert "action" not in sem_noticias


def test_nome_do_cabecalho():
    rotina = {"source": "routine", "title": "academia", "ref_json": {"activity": "academia"}}
    assert island.title("arrival", [rotina], MANHA) == "Academia"
    assert island.title("first_of_day", [], MANHA.replace(hour=14)) == "Boa tarde"
    assert island.title("long_return", [], MANHA) == "De volta"
    assert island.title("tick", [], MANHA) == "Neo"
    volta = island.fit("E aí!", trigger="long_return", items=[], items_in_text=False, mode="text", cfg=CFG,
                       now_local=MANHA, news=True)
    assert "action" not in volta, "o Ouvir é só do bom dia"


def test_o_que_nao_cabe_vai_para_o_popup():
    kw = dict(trigger="first_of_day", items=[], cfg=CFG, now_local=MANHA)
    assert island.fit(BOM_DIA, items_in_text=True, mode="text", **kw) is None  # cita item guardado
    assert island.fit(BOM_DIA, items_in_text=False, mode="voice", **kw) is None  # abre o Live
    assert island.fit("x" * (CFG.max_chars + 1), items_in_text=False, mode="text", **kw) is None
    assert island.fit("Bom dia.\nGuardei pra você:", items_in_text=False, mode="text", **kw) is None
    assert island.fit("  ", items_in_text=False, mode="text", **kw) is None
    off = AttentionIsland(enabled=False)
    assert island.fit(BOM_DIA, trigger="first_of_day", items=[], items_in_text=False, mode="text", cfg=off,
                      now_local=MANHA) is None


def test_tempo_na_tela_e_icone():
    assert island.hold_s("E aí, como foi a academia?", CFG) == CFG.hold_min_s
    assert island.hold_s("x" * 160, CFG) == CFG.hold_max_s
    assert island.icon("long_return", []) == "return"
    assert island.icon("arrival", [{"source": "routine"}]) == "routine"
    assert island.icon("first_of_day", []) == "morning"


def test_linha_do_item_sem_markdown_e_cortada_entre_palavras():
    short = cp._short(PORTWATCH, 100)
    assert "*" not in short and short.endswith("…") and len(short) <= 100
    assert not short[:-1].endswith("progres")
    assert cp._short("relatorio_final.pdf pronto") == "relatorio_final.pdf pronto"


# ── o bom dia de 27/11 de ponta a ponta ─────────────────────────────────────


def _portwatch_guardado(bom_dia, monkeypatch):  # noqa: F811
    item_id = uuid4()
    bom_dia.state["items"] = [{
        "id": item_id, "source": "result", "urgency": 45, "trigger": "any",
        "title": "Andamento do port de GTA VI (manhã)", "line": PORTWATCH,
        "notification_class": "result", "hold_reason": "presence:away", "ref_json": {},
    }]
    row = {"id": uuid4(), "user_id": uuid4(), "mission_id": None, "kind": "chat_message",
           "title": "Andamento do port de GTA VI (manhã)", "body": PORTWATCH,
           "payload": {"session_id": str(uuid4()), "task_name": "Portwatch"},
           "created_at": datetime(2026, 11, 27, 11, 20, 29), "held_by": item_id}

    async def held(db, ids):
        return [row]

    monkeypatch.setattr(bom_dia.release, "_held_notifications", held)
    return row


def _redator(bom_dia, monkeypatch, text: str):  # noqa: F811
    async def llm(system, user):
        return text

    monkeypatch.setattr(cp, "llm_from_router", lambda db, router: llm)
    bom_dia.release._ctx["llm_router"] = object()


def test_bom_dia_sai_na_ilha_e_o_guardado_no_popup_dele(bom_dia, monkeypatch):  # noqa: F811
    row = _portwatch_guardado(bom_dia, monkeypatch)
    _redator(bom_dia, monkeypatch, BOM_DIA)

    async def rotina_do_dia(*a, **k):  # não pode nem ser lida (greeting_routine = false)
        raise AssertionError("a rotina do dia não entra no bom dia")

    monkeypatch.setattr("core.presence.routine_store.today", rotina_do_dia)
    cid = asyncio.run(bom_dia.release.release_if_due(bom_dia.db, uuid4(), arrived=True, cause="presence"))
    assert cid is not None
    (rec,) = bom_dia.state["recorded"]
    assert "composer=llm" in rec["decision_reason"], "o redator não pode ser recusado pelo item guardado"
    greeting, own = bom_dia.state["pushed"]
    assert greeting["body"] == BOM_DIA
    assert greeting["payload"]["attention_island"]["icon"] == "morning"
    assert greeting["payload"]["attention_island"]["action"] == "news"  # o bom dia ofereceu as notícias
    assert greeting["payload"]["attention_island"]["contact_id"] == str(cid)
    assert [a["action_type"] for a in greeting["actions"]] == ["attention_news"], "'Depois' só com item no texto"
    assert own["id"] == str(row["id"])
    assert not own["payload"].get("attention_quiet"), "o resultado guardado volta com o próprio popup"


def test_bom_dia_pelo_template_tambem_fica_curto(bom_dia, monkeypatch):  # noqa: F811
    _portwatch_guardado(bom_dia, monkeypatch)
    cid = asyncio.run(bom_dia.release.release_if_due(bom_dia.db, uuid4(), arrived=True, cause="presence"))
    assert cid is not None
    greeting = bom_dia.state["pushed"][0]
    body = greeting["body"]
    assert "Hoje:" not in body and "Ontem" not in body and "Guardei" not in body and "**" not in body
    assert body.endswith("Quer ouvir?") and "attention_island" in greeting["payload"]


def test_volta_com_item_no_texto_continua_no_popup(bom_dia, monkeypatch):  # noqa: F811
    from datetime import timedelta, timezone

    _portwatch_guardado(bom_dia, monkeypatch)
    arrival = datetime.now(timezone.utc) - timedelta(minutes=1)
    bom_dia.state["snap"] = {"state": "active", "busy": [], "first_of_day": None,
                             "last_arrival": {"kind": "arrival", "ts": arrival.isoformat(), "away_for_s": 600}}
    asyncio.run(bom_dia.release.release_if_due(bom_dia.db, uuid4(), arrived=True, cause="presence"))
    contact = bom_dia.state["pushed"][0]
    assert "Andamento do port" in contact["body"]
    assert "attention_island" not in contact["payload"]
    assert bom_dia.state["pushed"][1]["payload"].get("attention_quiet") is True, "citado no contato: silêncio"


@pytest.mark.parametrize("mixed", [False, True])
def test_e_mails_guardados_na_volta_tem_um_resumo_na_ilha(bom_dia, monkeypatch, mixed):  # noqa: F811
    from datetime import timedelta, timezone

    original = _portwatch_guardado(bom_dia, monkeypatch)
    rows = []
    items = []
    for topic in ("A transportadora confirmou a entrega amanhã",
                  "O fornecedor pediu confirmação de quantidade até sexta",
                  "A fatura do mês venceu; confira o pagamento",
                  "O evento foi transferido para o próximo sábado"):
        item_id = uuid4()
        items.append({**bom_dia.state["items"][0], "id": item_id, "notification_class": "awaits_owner"})
        rows.append({**original, "id": uuid4(), "held_by": item_id, "payload": {
            "kind_detail": "email_watch_notify", "session_id": str(uuid4()),
            "attention_island": {"text": topic},
        }})
    if mixed:
        origin = bom_dia.state["items"][0]
        items.append({**origin, "notification_class": "awaits_owner"})
    bom_dia.state["items"] = items
    arrival = datetime.now(timezone.utc) - timedelta(minutes=1)
    bom_dia.state["snap"] = {"state": "active", "busy": [], "first_of_day": None,
                             "last_arrival": {"kind": "arrival", "ts": arrival.isoformat(), "away_for_s": 600}}

    async def held(db, ids):
        return [*rows, original] if mixed else rows

    monkeypatch.setattr(bom_dia.release, "_held_notifications", held)
    asyncio.run(bom_dia.release.release_if_due(bom_dia.db, uuid4(), arrived=True, cause="presence"))
    pushed = bom_dia.state["pushed"]
    (island_payload,) = [msg["payload"]["attention_island"] for msg in pushed
                         if msg["payload"].get("attention_island") and not msg["payload"].get("attention_quiet")]
    assert island_payload["text"].startswith("Chegaram 4 e-mails")
    assert "evento foi transferido" in island_payload["text"]
    assert "Mais 1 no #geral" in island_payload["text"]
    assert 140 < len(island_payload["text"]) <= 320
    assert {msg["id"] for msg in pushed if msg["payload"].get("attention_quiet")} == {
        str(row["id"]) for row in rows
    }
    if mixed:
        follow_up = next(msg for msg in pushed if msg["id"] == str(original["id"]))
        assert not follow_up["payload"].get("attention_quiet")


def test_pergunta_em_aberto_segura_o_contato_mas_nao_a_simulacao(bom_dia, monkeypatch):  # noqa: F811
    """27/11: o "Quer ouvir?" do 1º bom dia simulado segurou todos os testes seguintes."""
    async def aberta(*a, **k):
        return "Bom dia · 27/11"

    monkeypatch.setattr(bom_dia.release, "_open_question_hold", aberta)
    real = asyncio.run(bom_dia.release.release_if_due(bom_dia.db, uuid4(), arrived=True, cause="presence"))
    assert real is None and bom_dia.state["pushed"] == []
    teste = asyncio.run(bom_dia.release.release_if_due(bom_dia.db, uuid4(), arrived=True, cause="simulate",
                                                       force_trigger="first_of_day"))
    assert teste is not None and "attention_island" in bom_dia.state["pushed"][0]["payload"]
