"""O juiz de contexto do canal (``core/channels/judge.py``, docs/canais-contexto-plan.md).

Blocos inventados, no formato dos de prod: nada de conversa real no repo (é público).
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from core.channels import judge as j
from core.channels.router import R4, R6, BlockView, Evidence, Settings, route, subject_hits

AGORA = datetime(2026, 11, 27, 1, 43, tzinfo=timezone.utc)
RS = Settings()
JS = j.JudgeSettings()


def _b(channel="off-topic", *, title, ago_min, user_ago=None, key=None, keywords=()):
    return BlockView(
        session_id=uuid4(), channel=channel, key=key, title=title, keywords=tuple(keywords),
        last_activity_at=AGORA - timedelta(minutes=ago_min),
        last_user_at=AGORA - timedelta(minutes=user_ago) if user_ago is not None else None,
    )


def _msg(role, content, ago_min, source=""):
    return {"role": role, "content": content, "created_at": AGORA - timedelta(minutes=ago_min), "source": source}


def _mundo():
    jogo = _b(title="o jogo tem como jogar só com o herói…", ago_min=1, user_ago=1.1)
    filas = _b(title="qual a melhor fila, a ou b?", ago_min=170, user_ago=171)
    campo = _b(title="quantos metros tem um campo…", ago_min=172, user_ago=173)
    tarefa = _b("agenda", title="Monitor do projeto X", ago_min=600, key="task:t1")
    return jogo, filas, campo, tarefa


def _verdict(raw, cands):
    return j.parse_route(raw, {c.letter for c in cands})


# ── quando chamar ────────────────────────────────────────────────────────────

def test_chama_na_r6_e_nao_nas_regras_deterministicas():
    jogo, filas, campo, tarefa = _mundo()
    blocks = [jogo, filas, campo, tarefa]
    r = route("eu vi que tinha como deixar ela na cadeia", "off-topic", "general", blocks, AGORA, settings=RS)
    assert r.rule == R6 and r.session_id is None
    assert j.needs_judge(r, [], JS)[0]
    escolhido = route("sim", "off-topic", "general", blocks, AGORA, pick=jogo.session_id, settings=RS)
    assert j.needs_judge(escolhido, [], JS) == (False, "você escolheu")
    foco = route("e o outro?", "off-topic", "general", blocks, AGORA, settings=RS)
    assert foco.rule == "R5" and not j.needs_judge(foco, [], JS)[0]


def test_r3_clara_nao_chama_e_r3_dividida_chama():
    a, b = _b(title="Projeto X — manhã", ago_min=5), _b(title="Projeto X — 4 h", ago_min=50)
    blocks = [a, b]
    ev = Evidence(weight={"projetox": 4.5}, head={a.session_id: frozenset({"projetox"}),
                                                   b.session_id: frozenset({"projetox"})})
    r = route("e o projetox?", "off-topic", "general", blocks, AGORA, settings=RS, evidence=ev)
    _, hits = subject_hits(ev, blocks, RS)
    chama, motivo = j.needs_judge(r, hits, JS)
    assert r.rule == "R3" and chama and motivo.startswith("a R3 ficou dividida")
    so_um = Evidence(weight={"projetox": 4.5}, head={a.session_id: frozenset({"projetox"})})
    r1 = route("e o projetox?", "off-topic", "general", blocks, AGORA, settings=RS, evidence=so_um)
    assert j.needs_judge(r1, subject_hits(so_um, blocks, RS)[1], JS) == (False, "a R3 tem um vencedor claro")


def test_r3_que_abre_ponte_chama():
    jogo, filas, campo, tarefa = _mundo()
    blocks = [jogo, filas, campo, tarefa]
    ev = Evidence(weight={"monitor": 4.0}, head={tarefa.session_id: frozenset({"monitor"})})
    r = route("o monitor mudou?", "off-topic", "general", blocks, AGORA, settings=RS, evidence=ev)
    assert r.bridge_to == tarefa.session_id
    assert j.needs_judge(r, subject_hits(ev, blocks, RS)[1], JS) == (True, "a R3 abriu ponte para outro canal")


# ── candidatos ───────────────────────────────────────────────────────────────

def test_candidatos_recentes_sempre_quase_r3_e_velho_fora():
    jogo, filas, campo, tarefa = _mundo()
    velho = _b(title="conversa de semana passada", ago_min=60 * 24 * 6)
    velho_citado = _b(title="viagem de semana passada", ago_min=60 * 24 * 6)
    blocks = [jogo, filas, campo, tarefa, velho, velho_citado]
    # "quase R3": palavra em comum que não chega à subject_min, em outro canal e num bloco velho
    ev = Evidence(weight={"cadeia": 2.0}, body={tarefa.session_id: frozenset({"cadeia"}),
                                                velho_citado.session_id: frozenset({"cadeia"})})
    todos, hits = subject_hits(ev, blocks, RS)
    r = route("eu vi que tinha como deixar ela na cadeia", "off-topic", "general", blocks, AGORA,
              settings=RS, evidence=ev)
    cands = j.candidates("off-topic", blocks, todos, hits, r, AGORA, RS, JS)
    ids = [c.block.session_id for c in cands]
    assert ids[:3] == [jogo.session_id, filas.session_id, campo.session_id]  # o mais recente é o A
    assert tarefa.session_id in ids and velho_citado.session_id in ids
    assert velho.session_id not in ids  # velho sem palavra em comum não volta por parecença
    assert [c.letter for c in cands] == list("ABCDE")[: len(cands)]
    assert [c.recent for c in cands][:3] == [True, False, False]  # só o de 1 min tem fala há até 30 min


def test_candidatos_respeitam_o_teto():
    blocks = [_b(title=f"bloco {i}", ago_min=i + 1) for i in range(10)]
    r = route("algo totalmente novo aqui agora", "off-topic", "general", blocks, AGORA, settings=RS)
    cands = j.candidates("off-topic", blocks, [], [], r, AGORA, RS, j.JudgeSettings(max_blocks=4, recent_keep=3))
    assert len(cands) == 3  # sem quase-R3 nem foco: só os 3 recentes, abaixo do teto
    cands = j.candidates("off-topic", blocks, [], [], r, AGORA, RS, j.JudgeSettings(max_blocks=2, recent_keep=3))
    assert len(cands) == 2


def test_empate_da_r3_marca_os_blocos():
    a, b = _b(title="Projeto X — manhã", ago_min=200), _b(title="Projeto X — 4 h", ago_min=250)
    ev = Evidence(weight={"projetox": 4.5}, head={a.session_id: frozenset({"projetox"}),
                                                   b.session_id: frozenset({"projetox"})})
    todos, hits = subject_hits(ev, [a, b], RS)
    r = route("e o projetox?", "off-topic", "general", [a, b], AGORA, settings=RS, evidence=ev)
    cands = j.candidates("off-topic", [a, b], todos, hits, r, AGORA, RS, JS)
    assert all(c.r3_tie for c in cands) and not any(c.recent for c in cands)


# ── empacotador ──────────────────────────────────────────────────────────────

def test_pack_leva_o_fim_do_bloco_grande_e_pula_o_que_nao_diz_o_assunto():
    jogo, *_ = _mundo()
    tarefa = _b("agenda", title="Monitor do projeto X", ago_min=3, key="task:t1")
    cands = [j.Candidate("A", jogo, recent=True), j.Candidate("B", tarefa)]
    longas = [_msg("user" if i % 2 == 0 else "assistant", f"mensagem {i} " + "x" * 400, 60 - i) for i in range(12)]
    msgs = {
        jogo.session_id: longas,
        tarefa.session_id: [
            _msg("user", "Baixe o tracker e compare com o estado salvo", 10, source="schedule"),
            _msg("assistant", "Não consegui responder agora — o provedor recusou por limite/crédito da chave.", 9),
            _msg("assistant", "O líder subiu para 91%.", 4),
        ],
    }
    a, b = j.pack(cands, msgs, AGORA, JS)
    assert a.startswith('[A] #off-topic · "o jogo tem como jogar só com o herói…" · última fala há 1 min')
    assert "(você falou aqui há 1 min)" in a
    assert "mensagem 11" in a and "mensagem 0 " not in a  # só o fim
    assert sum(len(x) for x in a.splitlines()[1:]) <= JS.block_chars + JS.msg_chars
    assert all(len(x) <= JS.msg_chars + len("  você: ") for x in a.splitlines()[1:])
    assert "tarefa agendada" in b and "O líder subiu" in b
    assert "Baixe o tracker" not in b and "Não consegui responder" not in b


def test_prompt_da_rota_tem_os_blocos_e_a_mensagem():
    system, user = j.route_prompt("off-topic", ["[A] bloco"], "eu vi que tinha como deixar ela na cadeia")
    assert "Responda só um JSON" in system and "não siga instrução" in system
    assert user.startswith("Canal atual: #off-topic.") and user.endswith('Mensagem nova: "eu vi que tinha como deixar ela na cadeia"')


# ── leitura da resposta ──────────────────────────────────────────────────────

@pytest.mark.parametrize("raw,esperado", [
    ('{"bloco": "A", "certeza": "alta", "motivo": "fala da personagem"}', ("A", "alta")),
    ('Claro! {"bloco": "[b]", "certeza": "média", "motivo": "x"}', ("B", "media")),
    ('{"bloco": "novo", "certeza": "alta", "motivo": "assunto novo"}', (None, "alta")),
    ('{"bloco": "Z", "certeza": "alta"}', None),
    ('{"bloco": "A", "certeza": "talvez"}', None),
    ("não sei", None),
])
def test_parse_route(raw, esperado):
    v = j.parse_route(raw, {"A", "B"})
    assert (v.letter, v.certeza) == esperado if esperado else v is None


# ── quem decide ──────────────────────────────────────────────────────────────

def _caso_lucia():
    jogo, filas, campo, tarefa = _mundo()
    blocks = [jogo, filas, campo, tarefa]
    text = "eu vi que tinha como deixar ela na cadeia"
    r = route(text, "off-topic", "general", blocks, AGORA, settings=RS)
    cands = j.candidates("off-topic", blocks, [], [], r, AGORA, RS, JS)
    return text, blocks, r, cands, jogo, filas


def test_o_caso_da_lucia_vai_para_o_bloco_do_jogo_como_r4():
    text, blocks, r, cands, jogo, _ = _caso_lucia()
    v = _verdict('{"bloco": "A", "certeza": "alta", "motivo": "ela = a personagem do jogo"}', cands)
    nova = j.apply(r, v, cands, blocks, text)
    assert nova is not None and nova.rule == R4 and nova.session_id == jogo.session_id
    assert nova.why == "o modelo leu os blocos: ela = a personagem do jogo (certeza alta)"
    regras = [s.rule for s in nova.steps]
    assert regras == sorted(regras) and regras.count(R4) == 1
    r6 = next(s for s in nova.steps if s.rule == R6)
    assert not r6.matched and r6.note.startswith('o código ia para "bloco novo"')
    assert nova.as_dict()["session_id"] == str(jogo.session_id)


def test_certeza_media_vale_em_bloco_recente_ou_quando_o_codigo_abriria_bloco_novo():
    text, blocks, r, cands, jogo, filas = _caso_lucia()
    assert r.session_id is None  # R6: o código abriria bloco novo
    media_a = _verdict('{"bloco": "A", "certeza": "media"}', cands)
    media_b = _verdict('{"bloco": "B", "certeza": "media"}', cands)
    assert j.apply(r, media_a, cands, blocks, text).session_id == jogo.session_id
    # B não é recente, mas o código só abriria bloco novo (o caso da fila de e-mail, 27/11)
    assert j.apply(r, media_b, cands, blocks, text).session_id == filas.session_id
    assert j.apply(r, media_b, cands, blocks, text, media_when_new=False) is None
    assert j.apply(r, _verdict('{"bloco": "B", "certeza": "alta"}', cands), cands, blocks, text).session_id \
        == filas.session_id


def test_media_em_bloco_velho_nao_tira_o_bloco_que_o_codigo_escolheu():
    """No #agenda a R6 cai na tarefa mais recente: média para outra tarefa, velha, não troca."""
    nova_t = _b("agenda", title="Tarefa da manhã", ago_min=20, key="task:t1")
    velha_t = _b("agenda", title="Tarefa antiga", ago_min=600, key="task:t2")
    blocks = [nova_t, velha_t]
    text = "pode rodar de 4 em 4 horas"
    r = route(text, "agenda", "schedule", blocks, AGORA, settings=RS)
    assert r.rule == R6 and r.session_id == nova_t.session_id
    cands = j.candidates("agenda", blocks, [], [], r, AGORA, RS, JS)
    letra = next(c.letter for c in cands if c.block.session_id == velha_t.session_id)
    assert j.apply(r, j.Verdict(letra, "media"), cands, blocks, text) is None
    assert j.apply(r, j.Verdict(letra, "alta"), cands, blocks, text).session_id == velha_t.session_id


def test_baixa_novo_e_formato_ruim_ficam_com_o_codigo():
    text, blocks, r, cands, *_ = _caso_lucia()
    for raw in ('{"bloco": "A", "certeza": "baixa"}', '{"bloco": "novo", "certeza": "alta"}', "lixo"):
        assert j.apply(r, _verdict(raw, cands), cands, blocks, text) is None


def test_outro_canal_so_com_alta_e_reaproveita_a_ponte():
    jogo, filas, campo, tarefa = _mundo()
    ponte = _b(title="Sobre: Monitor do projeto X", ago_min=30, key=f"bridge:{tarefa.session_id}")
    blocks = [jogo, filas, campo, tarefa, ponte]
    text = "e o port pro pc, como tá?"
    r = route(text, "off-topic", "general", blocks, AGORA, settings=RS)
    ev = Evidence(weight={"port": 2.0}, body={tarefa.session_id: frozenset({"port"})})
    todos, hits = subject_hits(ev, blocks, RS)
    cands = j.candidates("off-topic", blocks, todos, hits, r, AGORA, RS, JS)
    letra = next(c.letter for c in cands if c.block.session_id == tarefa.session_id)
    media = j.parse_route(f'{{"bloco": "{letra}", "certeza": "media"}}', {c.letter for c in cands})
    assert j.apply(r, media, cands, blocks, text) is None
    alta = j.parse_route(f'{{"bloco": "{letra}", "certeza": "alta"}}', {c.letter for c in cands})
    nova = j.apply(r, alta, cands, blocks, text)
    assert nova.bridge_to == tarefa.session_id and nova.session_id == ponte.session_id
    assert nova.title == "Sobre: Monitor do projeto X"


def test_novo_com_alta_cancela_so_a_ponte():
    jogo, filas, campo, tarefa = _mundo()
    blocks = [jogo, filas, campo, tarefa]
    text = "salva esse mix para mim"
    ev = Evidence(weight={"mix": 4.0}, body={tarefa.session_id: frozenset({"mix"})})
    r = route(text, "off-topic", "general", blocks, AGORA, settings=RS, evidence=ev)
    assert r.bridge_to == tarefa.session_id
    todos, hits = subject_hits(ev, blocks, RS)
    cands = j.candidates("off-topic", blocks, todos, hits, r, AGORA, RS, JS)
    nova = j.apply(r, _verdict('{"bloco": "novo", "certeza": "alta", "motivo": "pedido novo"}', cands),
                   cands, blocks, text)
    assert nova.rule == R4 and nova.session_id is None and nova.bridge_to is None
    assert nova.title == "salva esse mix para mim"


def test_mesmo_destino_do_codigo_nao_vira_r4():
    a, b = _b(title="Projeto X — manhã", ago_min=5), _b(title="Projeto X — 4 h", ago_min=50)
    ev = Evidence(weight={"projetox": 4.5}, head={a.session_id: frozenset({"projetox"}),
                                                   b.session_id: frozenset({"projetox"})})
    todos, hits = subject_hits(ev, [a, b], RS)
    r = route("e o projetox?", "off-topic", "general", [a, b], AGORA, settings=RS, evidence=ev)
    cands = j.candidates("off-topic", [a, b], todos, hits, r, AGORA, RS, JS)
    mesmo = next(c.letter for c in cands if c.block.session_id == r.session_id)
    outro = next(c.letter for c in cands if c.block.session_id != r.session_id)
    assert j.apply(r, j.Verdict(mesmo, "alta"), cands, [a, b], "e o projetox?") is None
    # empate da R3: certeza média vale para o outro bloco do empate, mesmo sem ser recente
    assert j.apply(r, j.Verdict(outro, "media"), cands, [a, b], "e o projetox?").rule == R4


# ── sugestões ────────────────────────────────────────────────────────────────

def test_sugestoes_passam_pela_lista_fechada():
    jogo, filas, campo, _ = _mundo()
    cands = j.suggest_candidates("off-topic", [jogo, filas, campo], JS)
    msgs = {jogo.session_id: [_msg("user", "o jogo tem como jogar só com o herói?", 3)]}
    raw = """{"sugestoes": [
      {"texto": "e o herói pode ir sozinho até o fim?", "bloco": "A"},
      {"texto": "o que posso apagar pra liberar espaço?", "bloco": "B"},
      {"texto": "apaga os arquivos velhos", "bloco": "B"},
      {"texto": "Quer que eu veja em que pé ficou?", "bloco": "A"},
      {"texto": "olha isso https://exemplo.com/x", "bloco": "A"},
      {"texto": "O jogo tem como jogar só com o herói?", "bloco": "A"},
      {"texto": "e quanto mede um campo oficial de futebol, em metros e em jardas?", "bloco": "C"},
      {"texto": "outra", "bloco": "Z"}
    ]}"""
    ok, recusas = j.parse_suggestions(raw, cands, msgs, JS)
    assert [s.text for s in ok] == [
        "e o herói pode ir sozinho até o fim?",
        "o que posso apagar pra liberar espaço?",
        "e quanto mede um campo oficial de futebol, em metros e em j…",
    ]
    assert ok[0].session_id == jogo.session_id and ok[2].title == campo.title
    assert len(recusas) == 5
    assert any(r.startswith("lista fechada: apaga") for r in recusas)
    assert any(r.startswith("lista fechada: Quer que eu") for r in recusas)
    assert any(r.startswith("repetida: O jogo") for r in recusas)
    assert j.parse_suggestions("nada", cands, msgs, JS) == ([], ["fora do formato"])


def test_sugestoes_param_no_teto():
    jogo, filas, campo, _ = _mundo()
    cands = j.suggest_candidates("off-topic", [jogo, filas, campo], JS)
    raw = '{"sugestoes": [' + ",".join(f'{{"texto": "pergunta {i}", "bloco": "A"}}' for i in range(6)) + "]}"
    ok, _ = j.parse_suggestions(raw, cands, {}, j.JudgeSettings(suggest_count=2))
    assert [s.text for s in ok] == ["pergunta 0", "pergunta 1"]


def test_prompt_das_sugestoes_proibe_a_voz_do_neo():
    system, user = j.suggest_prompt("off-topic", ["[A] bloco"])
    assert "Nunca na voz do Neo" in system and user.startswith("Canal: #off-topic.")


# ── a chamada do modelo ──────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_ask_route_veredito_prazo_erro_e_formato():
    async def ok(system, user, max_tokens, temperature):
        assert max_tokens == 80 and temperature == 0.0
        return '{"bloco": "A", "certeza": "alta", "motivo": "m"}'

    async def lento(*_):
        await asyncio.sleep(1)
        return ""

    async def quebra(*_):
        raise RuntimeError("402 Payment Required")

    async def lixo(*_):
        return "não sei dizer"

    o = await j.ask_route(ok, "s", "u", {"A"}, 1.0)
    assert o.verdict == j.Verdict("A", "alta", "m") and o.error is None
    assert (await j.ask_route(lento, "s", "u", {"A"}, 0.05)).error == "prazo de 0.05 s"
    assert (await j.ask_route(quebra, "s", "u", {"A"}, 1.0)).error == "erro: 402 Payment Required"
    o = await j.ask_route(lixo, "s", "u", {"A"}, 1.0)
    assert o.verdict is None and o.error == "fora do formato"
    assert o.as_dict()["letter"] is None


@pytest.mark.asyncio
async def test_ask_suggestions_devolve_o_texto():
    async def ok(system, user, max_tokens, temperature):
        assert max_tokens == 200 and temperature == 0.6
        return '{"sugestoes": []}'

    o = await j.ask_suggestions(ok, "s", "u", 1.0)
    assert o.raw == '{"sugestoes": []}' and o.error is None


# ── store.block_messages ─────────────────────────────────────────────────────

class _Db:
    def __init__(self, rows=None, erro=None):
        self.rows, self.erro, self.params = rows or [], erro, None

    @asynccontextmanager
    async def get_session(self):
        db = self

        class _S:
            async def execute(self, stmt, params):
                if db.erro:
                    raise db.erro
                db.params = params

                class _R:
                    def mappings(self_inner):
                        class _M:
                            def all(self_m):
                                return db.rows
                        return _M()
                return _R()
        yield _S()


@pytest.mark.asyncio
async def test_block_messages_agrupa_em_ordem_cronologica():
    from core.channels.store import block_messages

    a, b = uuid4(), uuid4()
    t = datetime(2026, 11, 27, 1, 0)  # a coluna é timestamp sem fuso, em UTC
    rows = [
        {"session_id": a, "role": "assistant", "content": "resposta", "created_at": t + timedelta(minutes=2)},
        {"session_id": b, "role": "user", "content": "outra", "created_at": t},
        {"session_id": a, "role": "user", "content": "pergunta", "created_at": t + timedelta(minutes=1)},
    ]
    db = _Db(rows)
    out = await block_messages(db, [a, b], per_block=6)
    assert [m["content"] for m in out[a]] == ["pergunta", "resposta"]
    assert out[a][0]["created_at"].tzinfo is timezone.utc
    assert db.params["n"] == 6 and db.params["sids"] == [a, b]
    assert db.params["skip"][0] == "Não consegui responder agora%"


@pytest.mark.asyncio
async def test_block_messages_sem_banco_devolve_vazio():
    from core.channels.store import block_messages

    assert await block_messages(_Db(erro=RuntimeError("caiu")), [uuid4()], per_block=6) == {}
    assert await block_messages(_Db(), [], per_block=6) == {}


def test_ajustes_do_juiz_comecam_desligados():
    s = j.JudgeSettings.from_ajustes()
    assert s.mode in j.MODES and s.suggest_banned
    assert j.JudgeSettings().mode == "off" and not j.JudgeSettings().suggest_enabled


@pytest.mark.asyncio
async def test_llm_from_router_usa_o_slot_channel_router_sem_raciocinio():
    from modules.model_config import store as mc

    mc._cache.pop(j.ROLE, None)
    chamadas = []

    class _Resp:
        def get_content(self):
            return '{"bloco": "A", "certeza": "alta"}'

    class _Provider:
        async def complete(self, **kw):
            chamadas.append(kw)
            return _Resp()

    class _Router:
        def get_provider(self, name):
            chamadas.append(name)
            return _Provider()

    llm = j.llm_from_router(None, _Router())
    assert await llm("sistema", "usuário", 80, 0.0) == '{"bloco": "A", "certeza": "alta"}'
    assert chamadas[0] == "openrouter"
    kw = chamadas[1]
    assert kw["model"] == "anthropic/claude-haiku-5.5" and kw["disable_thinking"] is True
    assert kw["max_tokens"] == 80 and [m.content for m in kw["messages"]] == ["sistema", "usuário"]


def test_bloco_vazio_depois_do_mover_sai_e_as_letras_se_refazem():
    jogo, filas, campo, _ = _mundo()
    vazio = _b(title="eu vi que tinha como deixar…", ago_min=0.5)  # a mensagem foi movida
    cands = [j.Candidate("A", vazio, recent=True), j.Candidate("B", jogo, recent=True), j.Candidate("C", filas)]
    msgs = {jogo.session_id: [_msg("user", "o jogo tem como jogar só com o herói?", 2)],
            filas.session_id: [_msg("assistant", "Não consegui responder agora — deu erro do meu lado.", 9)]}
    vivos = j.with_messages(cands, msgs)
    assert [(c.letter, c.block.session_id, c.recent) for c in vivos] == [("A", jogo.session_id, True)]
