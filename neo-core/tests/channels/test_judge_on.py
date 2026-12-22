"""O juiz valendo (J4, docs/canais-contexto-plan.md): decide no turno, prévia e cache, pergunta em aberto.

Blocos inventados: nada de conversa real no repo (é público).
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import pytest

from core.channels import judge as j
from core.channels import store as store_module
from core.channels.router import R4, BlockView, Settings, route

AGORA = datetime(2026, 11, 27, 17, 38, 50, tzinfo=timezone.utc)
RS = Settings()
ON = j.JudgeSettings(mode="on", timeout_s=0.5, timeout_voice_s=0.05)


def _b(channel="geral", *, title, ago_min, user_ago=None, neo=None, neo_ago=None):
    marcas = [x for x in (ago_min, user_ago, neo_ago) if x is not None]
    return BlockView(session_id=uuid4(), channel=channel, key=None, title=title, keywords=(),
                     last_activity_at=AGORA - timedelta(minutes=min(marcas)),
                     last_user_at=AGORA - timedelta(minutes=user_ago) if user_ago is not None else None,
                     last_neo_text=neo, last_neo_at=AGORA - timedelta(minutes=neo_ago) if neo_ago is not None else None)


@pytest.fixture
def mundo(monkeypatch):
    """O #geral do caso da academia: o Neo perguntou há 32 min e ele não respondeu."""
    j._verdicts.clear()
    academia = _b(title="academia · 27/11", ago_min=32.7, neo="E aí, como foi a academia hoje?", neo_ago=32.7)
    bom_dia = _b(title="Bom dia · 27/11", ago_min=163)
    volta = _b(title="Enquanto você estava fora · 27/11", ago_min=207)
    blocks = [academia, bom_dia, volta]

    async def fake_block_messages(db, ids, *, per_block):
        return {b.session_id: [{"role": "assistant", "content": f"fala do Neo em {b.title}", "created_at": AGORA}]
                for b in blocks if b.session_id in ids}

    monkeypatch.setattr(store_module, "block_messages", fake_block_messages)
    return academia, bom_dia, volta, blocks


def _llm(raw, chamadas=None, atraso=0.0, confirmation='{"continua": true}'):
    async def call(system, user, max_tokens, temperature):
        if chamadas is not None:
            chamadas.append(user)
        if atraso:
            await asyncio.sleep(atraso)
        return confirmation if system == j.CONFIRM_SYSTEM else raw
    return call


TXT = "nao fui hoje, dor de cabeca"


async def _decide(blocks, llm, s=ON, voice=False, user_id="u1", text=TXT):
    r = route(text, "geral", "general", blocks, AGORA, settings=RS)
    return r, await j.decide(None, llm, user_id=user_id, text=text, channel="geral", blocks=blocks,
                             evidence=None, route=r, now=AGORA, rs=RS, s=s, voice=voice)


# ── pergunta em aberto ───────────────────────────────────────────────────────

def test_pergunta_do_neo_sem_resposta_conta_como_recente(mundo):
    academia, bom_dia, volta, blocks = mundo
    assert j.waiting_question(academia, AGORA, ON)
    assert not j.waiting_question(bom_dia, AGORA, ON)  # não terminou em pergunta
    velha = _b(title="velha", ago_min=300, neo="e aí, foi?", neo_ago=300)
    assert not j.waiting_question(velha, AGORA, ON)  # mais de question_recent_min
    respondida = _b(title="respondida", ago_min=5, user_ago=5, neo="foi bom?", neo_ago=8)
    assert not j.waiting_question(respondida, AGORA, ON)
    r = route(TXT, "geral", "general", blocks, AGORA, settings=RS)
    cands = j.candidates("geral", blocks, [], [], r, AGORA, RS, ON)
    assert [(c.block.title, c.recent) for c in cands][0] == ("academia · 27/11", True)


def test_pergunta_em_aberto_entra_mesmo_fora_dos_tres_mais_recentes(mundo):
    academia, *_ = mundo
    outros = [_b(title=f"outro {i}", ago_min=i + 1) for i in range(4)]
    blocks = [academia, *outros]
    r = route("algo totalmente diferente agora", "geral", "general", blocks, AGORA, settings=RS)
    cands = j.candidates("geral", blocks, [], [], r, AGORA, RS, ON)
    assert academia.session_id in {c.block.session_id for c in cands}
    assert next(c for c in cands if c.block.session_id == academia.session_id).recent


# ── decide (turno) ───────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_caso_da_academia_vai_para_o_bloco_mesmo_com_certeza_media(mundo):
    academia, *_, blocks = mundo
    r, (nova, vote) = await _decide(blocks, _llm('{"bloco": "A", "certeza": "media", "motivo": "responde à academia"}'))
    assert r.rule == "R6"
    assert nova.rule == R4 and nova.session_id == academia.session_id
    assert vote["mode"] == "on" and vote["accepted"] is True and vote["dest"] == str(academia.session_id)


@pytest.mark.asyncio
async def test_media_em_bloco_que_nao_e_recente(mundo):
    academia, bom_dia, volta, blocks = mundo
    raw = '{"bloco": "B", "certeza": "media", "motivo": "talvez o bom dia"}'
    # o código abriria bloco novo: a média vale (judge_media_when_new, 27/11)
    _, (nova, vote) = await _decide(blocks, _llm(raw))
    assert nova.rule == R4 and nova.session_id == bom_dia.session_id and vote["accepted"] is True
    # desligado no neo.toml: fica o código, e o "por quê?" diz por quê
    sem = j.JudgeSettings(mode="on", timeout_s=0.5, media_when_new=False)
    _, (nova, vote) = await _decide(blocks, _llm(raw), s=sem, user_id="u-sem")
    assert nova.rule == "R6" and nova.session_id is None
    r4 = next(s for s in nova.steps if s.rule == R4)
    assert not r4.matched and "só aceita certeza alta" in r4.note and vote["accepted"] is False


@pytest.mark.asyncio
async def test_no_live_o_prazo_e_menor(mundo):
    *_, blocks = mundo
    lento = _llm('{"bloco": "A", "certeza": "alta"}', atraso=0.15)
    _, (nova, vote) = await _decide(blocks, lento, voice=True)
    assert nova.rule == "R6" and vote["error"] == "prazo de 0.05 s"
    assert "não respondeu" in next(s for s in nova.steps if s.rule == R4).note
    _, (nova, _) = await _decide(blocks, lento, voice=False, user_id="u2")
    assert nova.rule == R4


@pytest.mark.asyncio
async def test_codigo_com_certeza_nao_chama_o_modelo(mundo):
    academia, *_ = mundo
    foco = _b(title="o jogo", ago_min=1, user_ago=1)
    chamadas: list = []
    r = route("e o outro?", "geral", "general", [foco, academia], AGORA, settings=RS)
    nova, vote = await j.decide(None, _llm("x", chamadas), user_id="u", text="e o outro?", channel="geral",
                                blocks=[foco, academia], evidence=None, route=r, now=AGORA, rs=RS, s=ON)
    assert r.rule == "R5" and nova.rule == "R5" and vote is None and chamadas == []
    assert "o código tem certeza" in next(s for s in nova.steps if s.rule == R4).note


# ── prévia e cache ───────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_previa_pergunta_e_o_turno_usa_o_mesmo_veredito(mundo):
    academia, *_, blocks = mundo
    chamadas: list = []
    llm = _llm('{"bloco": "A", "certeza": "alta", "motivo": "responde à academia"}', chamadas)
    r = route(TXT, "geral", "general", blocks, AGORA, settings=RS)
    kw = dict(user_id="u1", text=TXT, channel="geral", blocks=blocks, evidence=None, route=r, now=AGORA, rs=RS, s=ON)
    sem, extra = await j.preview(None, llm, ask=False, **kw)
    assert extra == {"judge_wanted": True} and sem.rule == "R6" and chamadas == []
    com, extra = await j.preview(None, llm, ask=True, **kw)
    assert com.rule == R4 and com.session_id == academia.session_id and len(chamadas) == 2
    assert extra["judge"]["letter"] == "A"
    # outra prévia sem perguntar: usa o guardado
    de_novo, extra = await j.preview(None, llm, ask=False, **kw)
    assert de_novo.session_id == academia.session_id and extra["judge"]["cached"] and len(chamadas) == 2
    # o turno com o mesmo texto (espaços e acento à parte): sem chamada, mesmo destino
    nova, vote = await j.decide(None, llm, user_id="u1", text="  Nao fui hoje,  dor de cabeça ", channel="geral",
                                blocks=blocks, evidence=None, route=r, now=AGORA, rs=RS, s=ON)
    assert nova.session_id == academia.session_id and vote["cached"] and len(chamadas) == 2


@pytest.mark.asyncio
async def test_cache_vencido_ou_bloco_sumido_chama_de_novo(mundo):
    academia, bom_dia, volta, blocks = mundo
    chamadas: list = []
    llm = _llm('{"bloco": "A", "certeza": "alta"}', chamadas)
    j.remember("u1", "geral", TXT, str(uuid4()), j.Verdict("A", "alta"), 900)  # bloco que não está mais lá
    await _decide(blocks, llm)
    assert len(chamadas) == 2
    vencido = j.JudgeSettings(mode="on", timeout_s=0.5, cache_s=0)
    await _decide(blocks, llm, s=vencido)
    assert len(chamadas) == 4


@pytest.mark.asyncio
async def test_previa_desligada_ou_com_escolha_nao_mexe(mundo):
    academia, *_, blocks = mundo
    r = route(TXT, "geral", "general", blocks, AGORA, settings=RS)
    kw = dict(user_id="u1", text=TXT, channel="geral", blocks=blocks, evidence=None, now=AGORA, rs=RS)
    mesma, extra = await j.preview(None, _llm("x"), route=r, s=j.JudgeSettings(mode="shadow"), ask=True, **kw)
    assert mesma is r and extra == {"judge_wanted": False}
    r1 = route(TXT, "geral", "general", blocks, AGORA, pick=academia.session_id, settings=RS)
    mesma, extra = await j.preview(None, _llm("x"), route=r1, s=ON, ask=True, **kw)
    assert mesma is r1 and extra == {"judge_wanted": False}


# ── o turno com o juiz valendo ───────────────────────────────────────────────

@pytest.mark.asyncio
async def test_turno_vai_para_o_bloco_que_o_modelo_escolheu(monkeypatch, mundo):
    from modules.desktop import ai_service
    from modules.desktop.ai_service import AIService

    class _Relogio(datetime):
        """O turno lê a hora do sistema; sem isto os blocos de AGORA vencem em dois dias."""

        @classmethod
        def now(cls, tz=None):
            return AGORA.astimezone(tz)

    monkeypatch.setattr(ai_service, "datetime", _Relogio)

    academia, *_, blocks = mundo
    criados, gravados = [], []

    class _Store:
        def __init__(self, db):
            pass

        async def channel_kind(self, user_id, slug):
            return "general"

        async def new_block(self, user_id, slug, *, title, keywords=()):
            criados.append(title)
            return uuid4()

    async def candidatos(db, user_id, **kw):
        return blocks

    async def evidencia(db, user_id, text, blocks_):
        return None

    async def fake_save(db, sid, rid, vote, *, wait_s):
        gravados.append((sid, vote))
        return True

    async def fake_cfg(db, role):
        return {"provider": "openrouter", "model": "anthropic/claude-haiku-5.5"}

    import modules.model_config as mc

    monkeypatch.setattr("core.channels.ChannelStore", _Store)
    monkeypatch.setattr("core.channels.store.route_candidates", candidatos)
    monkeypatch.setattr("core.channels.store.route_evidence", evidencia)
    monkeypatch.setattr(store_module, "save_route_vote", fake_save)
    monkeypatch.setattr(mc, "get_model_config", fake_cfg)
    monkeypatch.setattr(j.JudgeSettings, "from_ajustes", classmethod(lambda cls: ON))
    monkeypatch.setattr(j, "llm_from_router",
                        lambda db, router: _llm('{"bloco": "A", "certeza": "alta", "motivo": "academia"}'))

    svc = AIService.__new__(AIService)
    svc.db, svc.llm, svc._bg_tasks = object(), object(), set()
    rota, ctx = await svc._route_channel_turn(uuid4(), TXT, {"channel": "geral"})
    assert rota["rule"] == R4 and UUID(rota["session_id"]) == academia.session_id and criados == []
    await asyncio.gather(*svc._bg_tasks)
    [(sid, vote)] = gravados
    assert sid == academia.session_id and vote["accepted"] and vote["model"] == "anthropic/claude-haiku-5.5"


# ── R2 fraca (27/11) ─────────────────────────────────────────────────────────

@pytest.fixture
def bom_dia_perguntando(monkeypatch):
    """O #geral às 18:12 de 27/11: o bom dia perguntou "Quer ouvir?" há 4 min; a academia parou há 33."""
    j._verdicts.clear()
    agora = AGORA
    bom_dia = _b(title="Bom dia · 27/11", ago_min=4, neo="As notícias estão prontas. Quer ouvir?", neo_ago=4)
    academia = _b(title="academia · 27/11", ago_min=33, user_ago=33.2, neo="Treino perdoa.", neo_ago=33)
    blocks = [bom_dia, academia]

    async def fake_block_messages(db, ids, *, per_block):
        return {b.session_id: [{"role": "assistant", "content": f"fala do Neo em {b.title}", "created_at": agora}]
                for b in blocks if b.session_id in ids}

    monkeypatch.setattr(store_module, "block_messages", fake_block_messages)
    return agora, bom_dia, academia, blocks


async def _decide_em(agora, blocks, text, llm, s=ON, user_id="u-r2"):
    r = route(text, "geral", "general", blocks, agora, settings=RS)
    return r, await j.decide(None, llm, user_id=user_id, text=text, channel="geral", blocks=blocks,
                             evidence=None, route=r, now=agora, rs=RS, s=s)


def test_r2_fraca_chama_o_modelo_e_a_certa_nao(bom_dia_perguntando):
    agora, bom_dia, academia, blocks = bom_dia_perguntando
    fraca = route("amanhã eu compenso o treino", "geral", "general", blocks, agora, settings=RS)
    assert fraca.rule == "R2" and fraca.weak
    assert j.needs_judge(fraca, [], ON) == (True, "a R2 só tem a mensagem curta, sem sim/não")
    assert j.needs_judge(fraca, [], j.JudgeSettings(mode="on", r2_weak=False))[0] is False
    certa = route("sim", "geral", "general", blocks, agora, settings=RS)
    assert certa.rule == "R2" and not certa.weak and not j.needs_judge(certa, [], ON)[0]


def test_aceite_da_r2_fraca(bom_dia_perguntando):
    agora, bom_dia, academia, blocks = bom_dia_perguntando
    text = "amanhã eu compenso o treino"
    r = route(text, "geral", "general", blocks, agora, settings=RS)
    cands = j.candidates("geral", blocks, [], [], r, agora, RS, ON)
    letra = {c.block.session_id: c.letter for c in cands}
    assert not next(c for c in cands if c.block.session_id == academia.session_id).recent
    # outro bloco do canal: alta tira da pergunta; média num bloco que não é recente, não
    assert j.apply(r, j.Verdict(letra[academia.session_id], "alta"), cands, blocks, text).session_id \
        == academia.session_id
    assert j.apply(r, j.Verdict(letra[academia.session_id], "media"), cands, blocks, text) is None
    # "novo": só com alta (com média errava "tem algo de tecnologia?", resposta ao "Quer ouvir?")
    novo = j.apply(r, j.Verdict(None, "alta"), cands, blocks, "liga o ar")
    assert novo.rule == R4 and novo.session_id is None and novo.title == "liga o ar"
    assert j.apply(r, j.Verdict(None, "media"), cands, blocks, text) is None
    # o próprio bloco da pergunta: fica a R2
    assert j.apply(r, j.Verdict(letra[bom_dia.session_id], "alta"), cands, blocks, text) is None


@pytest.mark.asyncio
async def test_r2_fraca_no_turno_e_sem_resposta_fica_na_pergunta(bom_dia_perguntando):
    agora, bom_dia, academia, blocks = bom_dia_perguntando
    raw = '{"bloco": "novo", "certeza": "alta", "motivo": "pedido novo"}'
    r, (nova, vote) = await _decide_em(agora, blocks, "liga o ar", _llm(raw))
    assert r.rule == "R2" and nova.rule == R4 and nova.session_id is None and vote["accepted"] is True
    lento = _llm(raw, atraso=0.8)
    r, (nova, vote) = await _decide_em(agora, blocks, "liga o ar", lento, user_id="u-lento")
    assert (nova.rule, nova.session_id) == ("R2", bom_dia.session_id) and vote["error"] == "prazo de 0.5 s"


def test_por_que_diz_quando_o_modelo_concorda_com_o_codigo():
    """"como esta as noticias prontas?" (27/11): R3 dividida, o modelo apontou o mesmo bloco."""
    r = route("e o outro?", "geral", "general", [], AGORA, settings=RS)
    igual = {"needs_judge": True, "code": "b1", "dest": "b1", "motivo": "assunto do bloco B", "certeza": "alta"}
    assert j._note(igual, r) == 'o modelo concorda: "assunto do bloco B" (certeza alta)'
    outro = {**igual, "dest": "b2", "certeza": "media"}
    assert "só aceita certeza alta" in j._note(outro, r)


# ── R5 fraca e ponte com média (27/11) ───────────────────────────────────────

def test_r5_fraca_chama_o_modelo_e_novo_com_alta_tira_do_foco():
    from core.channels.router import Evidence

    foco = _b(title="Bom dia · 27/11", ago_min=1, user_ago=2, neo="Tá tocando a faixa 7.", neo_ago=1)
    outro = _b(title="academia · 27/11", ago_min=50)
    blocks = [foco, outro]
    text = "placar do flamengo ontem?"
    r = route(text, "geral", "general", blocks, AGORA, settings=RS, evidence=Evidence(weight={"flamengo": 5.0}))
    assert (r.rule, r.session_id, r.weak) == ("R5", foco.session_id, True)
    assert j.needs_judge(r, [], ON)[0] and not j.needs_judge(r, [], j.JudgeSettings(mode="on", r5_weak=False))[0]
    cands = j.candidates("geral", blocks, [], [], r, AGORA, RS, ON)
    novo = j.apply(r, j.Verdict(None, "alta", "assunto novo"), cands, blocks, text)
    assert novo.rule == R4 and novo.session_id is None
    assert j.apply(r, j.Verdict(None, "media"), cands, blocks, text) is None


def test_ponte_da_r3_aceita_media_para_outro_bloco_que_passou_na_r3():
    from core.channels.router import Evidence, subject_hits

    academia = _b(title="academia · 26/11", ago_min=1400)
    bom_dia = _b(title="Bom dia · 26/11", ago_min=1300)
    aqui = _b("off-topic", title="outro assunto", ago_min=60)
    blocks = [academia, bom_dia, aqui]
    text = "coloca aquele ultimo mix que te passei para tocar"
    ev = Evidence(weight={"ultimo": 3.57, "tocar": 2.04, "mix": 3.65},
                  body={academia.session_id: frozenset({"ultimo", "tocar"}), bom_dia.session_id: frozenset({"mix"})})
    r = route(text, "off-topic", "general", blocks, AGORA, settings=RS, evidence=ev)
    assert r.rule == "R3" and r.bridge_to == academia.session_id
    todos, hits = subject_hits(ev, blocks, RS)
    sem = j.candidates("off-topic", blocks, todos, hits, r, AGORA, RS, ON)
    letra = next(c.letter for c in sem if c.block.session_id == bom_dia.session_id)
    assert j.apply(r, j.Verdict(letra, "media"), sem, blocks, text) is None  # desligado: só alta
    com = j.candidates("off-topic", blocks, todos, hits, r, AGORA, RS, j.JudgeSettings(mode="on", r3_bridge_media=True))
    nova = j.apply(r, j.Verdict(letra, "media"), com, blocks, text)
    assert nova.rule == R4 and nova.bridge_to == bom_dia.session_id and nova.title == "Sobre: Bom dia · 26/11"


@pytest.mark.asyncio
@pytest.mark.parametrize('confirmation', ['{"continua": false}', '{"continua": "true"}', 'inválido'])
async def test_alta_sem_evidencia_nao_basta_para_puxar_assunto_novo(mundo, confirmation):
    """Mesmo voto inicial errado com alta: recusa e prévia/turno não oscilam por ?."""
    academia, *_, blocks = mundo
    chamadas = []
    llm = _llm('{"bloco": "A", "certeza": "alta", "motivo": "mesmo assunto"}',
               chamadas, confirmation=confirmation)
    txt = 'quanto custa substituir os pneus do carro?'
    r, (nova, vote) = await _decide(blocks, llm, text=txt)
    assert r.rule == nova.rule == 'R6' and nova.session_id is None
    assert vote['confirmation']['confirmed'] is False
    assert vote['proposed_dest'] == str(academia.session_id)
    assert vote['dest'] == 'novo' and not vote['accepted']
    assert 'não teve continuação confirmada' in next(s.note for s in nova.steps if s.rule == 'R4')
    assert len(chamadas) == 2
    _, (sem_sinal, cache) = await _decide(blocks, llm, text=txt[:-1])
    assert sem_sinal.session_id is None and cache['cached'] and len(chamadas) == 2


@pytest.mark.asyncio
async def test_confirmacao_so_ve_bloco_escolhido_e_mensagem_sem_voto_anterior(mundo):
    academia, *_, blocks = mundo
    chamadas = []
    txt = 'ela melhorou depois disso?'
    _, (nova, vote) = await _decide(
        blocks, _llm('{"bloco": "A", "certeza": "alta", "motivo": "MOTIVO_INDUZIDO"}', chamadas), text=txt,
    )
    assert nova.session_id == academia.session_id and vote['confirmation']['confirmed']
    assert txt in chamadas[1] and academia.title in chamadas[1]
    assert 'MOTIVO_INDUZIDO' not in chamadas[1]
    assert blocks[1].title not in chamadas[1]
    _, (cached, vote) = await _decide(blocks, _llm('não deve chamar'), text=txt[:-1])
    assert cached.session_id == academia.session_id and vote['cached']


@pytest.mark.asyncio
async def test_confirmacao_sem_tempo_recusa_sem_guardar_falha_no_cache(mundo):
    calls = []
    async def llm(system, user, max_tokens, temperature):
        calls.append(system)
        if system == j.CONFIRM_SYSTEM:
            await asyncio.sleep(1)
            return '{"continua": true}'
        return '{"bloco": "A", "certeza": "alta"}'
    *_, blocks = mundo
    s = j.JudgeSettings(mode='on', timeout_s=0.02)
    txt = 'quanto custa substituir os pneus do carro?'
    _, (nova, vote) = await _decide(blocks, llm, s=s, text=txt)
    assert nova.session_id is None and vote['confirmation']['error'].startswith('prazo de')
    assert j.recall('u1', 'geral', txt, s) is None
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_palavra_de_assunto_em_comum_dispensa_segunda_chamada(mundo):
    from core.channels.router import Evidence
    academia, *_, blocks = mundo
    txt = 'quero melhorar meu treino de resistencia'
    ev = Evidence(weight={'treino': 2.0}, body={academia.session_id: frozenset({'treino'})})
    r = route(txt, 'geral', 'general', blocks, AGORA, settings=RS, evidence=ev)
    calls = []
    nova, vote = await j.decide(
        None, _llm('{"bloco": "A", "certeza": "alta"}', calls), user_id='grounded',
        text=txt, channel='geral', blocks=blocks, evidence=ev, route=r, now=AGORA, rs=RS, s=ON,
    )
    assert nova.session_id == academia.session_id
    assert len(calls) == 1 and 'confirmation' not in vote


@pytest.mark.asyncio
async def test_confirmacao_recusada_tambem_desfaz_foco_fraco_quando_juiz_concorda(monkeypatch):
    j._verdicts.clear()
    foco = _b(title='Mix de jazz', ago_min=1, user_ago=1)
    async def messages(db, ids, *, per_block):
        return {foco.session_id: [{'role': 'assistant', 'content': 'A faixa está pausada.'}]}
    monkeypatch.setattr(store_module, 'block_messages', messages)
    r, (nova, vote) = await _decide(
        [foco], _llm('{"bloco": "A", "certeza": "alta"}', confirmation='{"continua": false}'),
        text='preço dos pneus?',
    )
    assert r.rule == 'R5' and r.weak
    assert nova.rule == 'R4' and nova.session_id is None
    assert vote['confirmation']['confirmed'] is False and vote['accepted']
