"""O roteador com as frases do protótipo (docs/canais-plan.md §5, §15). Puro."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from core.channels.router import R1, R2, R3, R5, R6, BlockView, Settings, is_short, route

AGORA = datetime(2026, 11, 25, 12, 0, tzinfo=timezone.utc)
S = Settings()


def _b(channel="geral", *, title, keywords, key=None, ago_min=60, neo=None, neo_ago=None, user_ago=None):
    return BlockView(
        session_id=uuid4(), channel=channel, key=key, title=title, keywords=tuple(keywords),
        last_activity_at=AGORA - timedelta(minutes=min(x for x in (ago_min, neo_ago, user_ago) if x is not None)),
        last_user_at=AGORA - timedelta(minutes=user_ago) if user_ago is not None else None,
        last_neo_text=neo, last_neo_at=AGORA - timedelta(minutes=neo_ago) if neo_ago is not None else None,
    )


def _mundo(**perguntas):
    bom_dia = _b(title="Bom dia · 25/11", keywords=("bom dia", "notícias", "noticias"), key="day:2026-11-25",
                 neo=perguntas.get("bom_dia"), neo_ago=2 if perguntas.get("bom_dia") else None, ago_min=120)
    treino = _b(title="Academia · 25/11", keywords=("academia", "treino", "perna"), key="routine:e1:2026-11-25",
                neo=perguntas.get("treino"), neo_ago=5 if perguntas.get("treino") else None, ago_min=90)
    joao = _b(title="Aniversário do João", keywords=("joão", "aniversário", "presente"), ago_min=600)
    portwatch = _b("agenda", title="Portwatch GTA VI — status do port PC", key="task:t1",
                   keywords=("portwatch", "gta", "status", "port"), neo="XCL subiu para 62,5%.", neo_ago=95)
    return bom_dia, treino, joao, portwatch


def test_sim_responde_ao_bom_dia() -> None:
    bom_dia, treino, joao, pw = _mundo(bom_dia="Bom dia, Daniel! Quer ouvir o resumo das notícias?")
    r = route("sim", "geral", "general", [bom_dia, treino, joao, pw], AGORA, settings=S)
    assert (r.rule, r.session_id) == (R2, bom_dia.session_id)


def test_resposta_ao_como_foi_o_treino_mesmo_longa() -> None:
    """Começa com "foi": é resposta, por mais palavras que tenha."""
    bom_dia, treino, joao, pw = _mundo(treino="E aí, como foi o treino de perna?")
    r = route("foi bom o treino, subi o leg press pra 160", "geral", "general",
              [bom_dia, treino, joao, pw], AGORA, settings=S)
    assert (r.rule, r.session_id) == (R2, treino.session_id)


def test_portwatch_no_geral_vira_bloco_ponte() -> None:
    bom_dia, treino, joao, pw = _mundo()
    r = route("o portwatch mudou algo?", "geral", "general", [bom_dia, treino, joao, pw], AGORA, settings=S)
    assert r.rule == R3
    assert r.session_id is None  # a ponte ainda não existe: o turno cria
    assert r.bridge_to == pw.session_id
    assert r.title == "Sobre: Portwatch GTA VI — status do port PC"


def test_ponte_que_ja_existe_continua() -> None:
    bom_dia, treino, joao, pw = _mundo()
    ponte = _b(title="Sobre: Portwatch", keywords=("portwatch",), key=f"bridge:{pw.session_id}", ago_min=30)
    r = route("e o portwatch, mudou de novo?", "geral", "general", [bom_dia, treino, joao, pw, ponte], AGORA,
              settings=S)
    assert (r.rule, r.session_id) == (R3, ponte.session_id)


def test_pergunta_em_aberto_nao_captura_quem_cita_outro_assunto() -> None:
    bom_dia, treino, joao, pw = _mundo(bom_dia="Quer ouvir o resumo das notícias?")
    r = route("sim, e o portwatch?", "geral", "general", [bom_dia, treino, joao, pw], AGORA, settings=S)
    assert r.rule == R3 and r.bridge_to == pw.session_id
    assert any(s.rule == R2 and not s.matched and "Portwatch" in s.note for s in r.steps)


def test_parecenca_desligada_manda_lembrete_novo_para_bloco_novo() -> None:
    """O erro do protótipo com R4 ligada: "pagar a internet" caía no bloco do João."""
    bom_dia, treino, joao, pw = _mundo()
    r = route("me lembra de pagar a internet amanhã cedo", "geral", "general", [bom_dia, treino, joao, pw],
              AGORA, settings=S)
    assert (r.rule, r.session_id) == (R6, None)
    assert r.title.startswith("me lembra de pagar")
    assert any(s.rule == "R4" and "desligada" in s.note for s in r.steps)


def test_sobre_o_treino_por_voz_escolhe_o_bloco() -> None:
    bom_dia, treino, joao, pw = _mundo(bom_dia="Quer ouvir as notícias?")
    r = route("sobre o treino, quanto peso eu fiz na semana passada", "geral", "general",
              [bom_dia, treino, joao, pw], AGORA, settings=S)
    assert (r.rule, r.session_id) == (R1, treino.session_id)


def test_escolha_no_vai_para_manda() -> None:
    bom_dia, treino, joao, pw = _mundo(bom_dia="Quer ouvir as notícias?")
    r = route("sim", "geral", "general", [bom_dia, treino, joao, pw], AGORA, pick=joao.session_id, settings=S)
    assert (r.rule, r.session_id) == (R1, joao.session_id)


def test_escolha_de_bloco_de_outro_canal_nao_vale() -> None:
    bom_dia, treino, joao, pw = _mundo()
    r = route("me lembra de pagar a internet amanhã", "geral", "general", [bom_dia, treino, joao, pw], AGORA,
              pick=pw.session_id, settings=S)
    assert r.rule != R1


def test_mensagem_curta_continua_o_bloco_em_foco() -> None:
    bom_dia, treino, joao, pw = _mundo()
    foco = _b(title="Presente da Ana", keywords=("ana", "presente"), user_ago=1)
    r = route("e o segundo?", "geral", "general", [bom_dia, treino, joao, pw, foco], AGORA, settings=S)
    assert (r.rule, r.session_id) == (R5, foco.session_id)


def test_pergunta_vencida_nao_captura_o_sim() -> None:
    bom_dia, treino, joao, pw = _mundo()
    velha = _b(title="Bom dia · 25/11", keywords=("bom dia",), neo="Quer ouvir as notícias?", neo_ago=40)
    r = route("sim", "geral", "general", [velha, treino, joao, pw], AGORA, settings=S)
    assert r.rule == R6


def test_pergunta_respondida_nao_captura_de_novo() -> None:
    bom_dia, treino, joao, pw = _mundo()
    respondida = _b(title="Bom dia · 25/11", keywords=("bom dia",), neo="Quer ouvir as notícias?", neo_ago=5,
                    user_ago=2)
    r = route("ok", "geral", "general", [respondida, treino, joao, pw], AGORA, settings=S)
    # Não é R2 (ele já respondeu); é R5, porque ele acabou de falar ali.
    assert (r.rule, r.session_id) == (R5, respondida.session_id)
    assert any(s.rule == R2 and not s.matched for s in r.steps)


def test_no_agenda_assunto_novo_vai_para_a_tarefa_mais_recente() -> None:
    bom_dia, treino, joao, pw = _mundo()
    r = route("pode rodar de 4 em 4 horas", "agenda", "schedule", [bom_dia, treino, joao, pw], AGORA, settings=S)
    assert (r.rule, r.session_id) == (R6, pw.session_id)


def test_cita_a_tarefa_no_proprio_agenda_sem_ponte() -> None:
    bom_dia, treino, joao, pw = _mundo()
    r = route("o portwatch pode rodar de hora em hora?", "agenda", "schedule", [bom_dia, treino, joao, pw],
              AGORA, settings=S)
    assert (r.rule, r.session_id, r.bridge_to) == (R3, pw.session_id, None)


def test_curta_e_resposta() -> None:
    assert is_short("sim", S) and is_short("pode mandar", S) and is_short("foi ótimo, subi a carga e fiz 4 séries", S)
    assert not is_short("me lembra de pagar a internet amanhã", S)


def test_rota_vira_dict_com_os_passos() -> None:
    bom_dia, treino, joao, pw = _mundo()
    d = route("o portwatch mudou?", "geral", "general", [bom_dia, treino, joao, pw], AGORA, settings=S).as_dict()
    assert d["rule"] == R3 and d["bridge_to"] == str(pw.session_id) and d["session_id"] is None
    assert [s["rule"] for s in d["steps"]] == ["R1", "R2", "R3"]


# ── R3 lendo o corpo do bloco, pesado pela raridade (25/11) ───────────────
# Pesos reais do histórico dele (862 conversas): ln(863 / (conversas com a palavra + 1)).

from core.channels.router import Evidence, keyword_evidence, subject_terms  # noqa: E402


def _blocos_de_25_11():
    volta = _b(title="Enquanto você estava fora · 25/11", keywords=("portwatch", "gta", "status", "port"),
               key="arrival:2026-11-25", ago_min=170)
    disco = _b(title="quanto espaço livre tem no meu disco?", keywords=("quanto", "espaco", "livre", "disco"),
               ago_min=380)
    bom_dia = _b(title="bom dia", keywords=("bom", "dia"), ago_min=420)
    return volta, disco, bom_dia


def test_palavra_rara_da_resposta_leva_ao_bloco() -> None:
    volta, disco, bom_dia = _blocos_de_25_11()
    ev = Evidence(weight={"zettrox": 4.81}, body={volta.session_id: frozenset({"zettrox"})})
    r = route("e o ZETTROX?", "geral", "general", [volta, disco, bom_dia], AGORA, settings=S, evidence=ev)
    assert (r.rule, r.session_id) == (R3, volta.session_id)
    assert "zettrox" in r.why and "conversa" in r.why


def test_varias_palavras_medias_somam() -> None:
    volta, disco, bom_dia = _blocos_de_25_11()
    ev = Evidence(weight={"ocupando": 3.58, "volume": 3.29, "dados": 2.02},
                  body={disco.session_id: frozenset({"ocupando", "volume", "dados"}),
                        bom_dia.session_id: frozenset({"dados"})})
    r = route("o que tá ocupando o volume de dados?", "geral", "general", [volta, disco, bom_dia], AGORA,
              settings=S, evidence=ev)
    assert (r.rule, r.session_id) == (R3, disco.session_id)


def test_palavra_media_sozinha_nao_manda() -> None:
    """"porta" casa com "port" (mesmo radical), mas está em 38 conversas: peso 3,1 < 3,3."""
    volta, disco, bom_dia = _blocos_de_25_11()
    ev = Evidence(weight={"fecha": 2.0, "porta": 3.1, "garagem": 6.07}, head={volta.session_id: frozenset({"porta"})})
    r = route("fecha a porta da garagem", "geral", "general", [volta, disco, bom_dia], AGORA, settings=S, evidence=ev)
    assert (r.rule, r.session_id) == (R6, None)
    assert any(s.rule == R3 and "porta" in s.note and "3.1 < 3.3" in s.note for s in r.steps)


def test_palavras_comuns_nao_somam() -> None:
    """Corpo longo tem quase toda palavra comum: abaixo do piso, elas não entram na soma."""
    volta, disco, bom_dia = _blocos_de_25_11()
    ev = Evidence(weight={"resumo": 1.76, "ficou": 1.15, "pronto": 1.39},
                  body={bom_dia.session_id: frozenset({"resumo", "ficou", "pronto"})})
    r = route("o resumo ficou pronto?", "geral", "general", [volta, disco, bom_dia], AGORA, settings=S, evidence=ev)
    assert r.rule == R6


def test_quanto_e_algo_nao_sao_assunto() -> None:
    """"quanto" era palavra do assunto do bloco do disco e puxava "quanto custa…" para lá."""
    volta, disco, bom_dia = _blocos_de_25_11()
    for frase in ("quanto custa a passagem pra Fortaleza?", "esse filme é bom?", "bom dia"):
        r = route(frase, "geral", "general", [volta, disco, bom_dia], AGORA, settings=S)  # sem banco: keywords
        assert r.rule == R6, frase
    assert "quanto" not in subject_terms("quanto custa a passagem pra Fortaleza?")


def test_sem_banco_cai_nas_keywords() -> None:
    volta, disco, bom_dia = _blocos_de_25_11()
    ev = keyword_evidence("quanto espaço sobrou no disco?", [volta, disco, bom_dia], S)
    assert ev.head == {disco.session_id: frozenset({"espaco", "disco"})}
    r = route("quanto espaço sobrou no disco?", "geral", "general", [volta, disco, bom_dia], AGORA, settings=S)
    assert (r.rule, r.session_id) == (R3, disco.session_id)


def test_corpo_de_outro_canal_vira_ponte() -> None:
    bom_dia, treino, joao, pw = _mundo()
    ev = Evidence(weight={"belobug": 4.81}, body={pw.session_id: frozenset({"belobug"})})
    r = route("e o belobug?", "geral", "general", [bom_dia, treino, joao, pw], AGORA, settings=S, evidence=ev)
    assert r.rule == R3 and r.bridge_to == pw.session_id and r.session_id is None


def test_mesmo_canal_ganha_de_soma_maior_em_outro() -> None:
    bom_dia, treino, joao, pw = _mundo()
    ev = Evidence(weight={"portwatch": 4.46, "scores": 4.68},
                  head={pw.session_id: frozenset({"portwatch", "scores"})},
                  body={joao.session_id: frozenset({"portwatch"})})
    r = route("e os scores do portwatch?", "geral", "general", [bom_dia, treino, joao, pw], AGORA, settings=S,
              evidence=ev)
    assert (r.rule, r.session_id, r.bridge_to) == (R3, joao.session_id, None)


def test_palavra_forte_de_outro_bloco_nao_deixa_a_r2_capturar() -> None:
    bom_dia, treino, joao, pw = _mundo(bom_dia="Quer ouvir o resumo das notícias?")
    ev = Evidence(weight={"zettrox": 4.81}, body={pw.session_id: frozenset({"zettrox"})})
    r = route("sim, e o zettrox?", "geral", "general", [bom_dia, treino, joao, pw], AGORA, settings=S, evidence=ev)
    assert r.rule == R3 and r.bridge_to == pw.session_id


def test_palavra_fraca_de_outro_bloco_nao_atrapalha_a_r2() -> None:
    bom_dia, treino, joao, pw = _mundo(bom_dia="Quer ouvir o resumo das notícias?")
    ev = Evidence(weight={"manda": 2.1}, body={joao.session_id: frozenset({"manda"})})
    r = route("sim, manda", "geral", "general", [bom_dia, treino, joao, pw], AGORA, settings=S, evidence=ev)
    assert (r.rule, r.session_id) == (R2, bom_dia.session_id)


def test_palavra_forte_ganha_do_foco_e_fraca_nao() -> None:
    bom_dia, treino, joao, pw = _mundo()
    foco = _b(title="Presente da Ana", keywords=("ana", "presente"), user_ago=1)
    blocos = [bom_dia, treino, joao, pw, foco]
    forte = Evidence(weight={"aniversario": 3.9}, body={joao.session_id: frozenset({"aniversario"})})
    r = route("e o aniversário?", "geral", "general", blocos, AGORA, settings=S, evidence=forte)
    assert (r.rule, r.session_id) == (R3, joao.session_id)
    fraca = Evidence(weight={"segundo": 1.9}, body={joao.session_id: frozenset({"segundo"})})
    r = route("e o segundo?", "geral", "general", blocos, AGORA, settings=S, evidence=fraca)
    assert (r.rule, r.session_id) == (R5, foco.session_id)


def test_palavras_de_assunto() -> None:
    t = subject_terms("Quanto espaço LIVRE tem no meu disco? 13 GiB, algo assim")
    assert list(t) == ["espaco", "livre", "disco", "gib"]
    assert t["espaco"] == ("espaço", "espaco") and t["disco"] == ("disco",)
    assert subject_terms("sim, ok, bom dia") == {}


# ── Palavras fracas e link (26/11) ─────────────────────────────────────────
from core.channels.router import PICK_NEW, parse_pick  # noqa: E402

MIX = "salva esse mix para mim https://youtube.com/playlist?list=RDAD6wqKo51MU&playnext=1&si=euAC1Yh8bMnjjcCM"


def test_link_nao_vira_palavra_de_assunto() -> None:
    """``?list=`` casava com "lista" no corpo do Portwatch; o link do corpo é um token só e nunca casa."""
    assert list(subject_terms(MIX)) == ["salva", "mix"]
    assert list(subject_terms("olha www.portwatch-vi.xyz/data e o youtube.com/watch?v=abc123 aí")) == ["olha"]
    assert list(subject_terms("toca http://192.168.0.5:8096/web de novo")) == ["toca", "novo"]


def test_so_palavras_fracas_nao_mandam_nem_abrem_ponte() -> None:
    """Pesos de prod de 26/11: "list" (1,83) + "salva" (1,67) = 3,5 passavam da soma no Portwatch."""
    bom_dia, treino, joao, pw = _mundo()
    ev = Evidence(weight={"list": 1.83, "salva": 1.67}, body={pw.session_id: frozenset({"list", "salva"})})
    r = route("salva esse mix list", "geral", "general", [bom_dia, treino, joao, pw], AGORA, settings=S, evidence=ev)
    assert (r.rule, r.session_id, r.bridge_to) == (R6, None, None)
    assert any(s.rule == R3 and "nenhuma palavra chega a 2.5" in s.note for s in r.steps)
    # o título do bloco novo sai sem o link
    assert route(MIX, "geral", "general", [], AGORA, settings=S).title == "salva esse mix para mim"
    assert route("https://youtu.be/abc", "geral", "general", [], AGORA, settings=S).title == "https://youtu.be/abc"


def test_ancora_media_com_fraca_ainda_soma() -> None:
    volta, disco, bom_dia = _blocos_de_25_11()
    ev = Evidence(weight={"status": 2.6, "olha": 2.13}, head={volta.session_id: frozenset({"status"})},
                  body={volta.session_id: frozenset({"olha"})})
    r = route("olha o status", "geral", "general", [volta, disco, bom_dia], AGORA, settings=S, evidence=ev)
    assert (r.rule, r.session_id) == (R3, volta.session_id)


def test_bloco_novo_pedido_ganha_de_tudo() -> None:
    bom_dia, treino, joao, pw = _mundo(bom_dia="Quer ouvir o resumo das notícias?")
    r = route("o portwatch mudou algo?", "geral", "general", [bom_dia, treino, joao, pw], AGORA,
              pick=PICK_NEW, settings=S)
    assert (r.rule, r.session_id, r.bridge_to) == (R1, None, None)
    assert r.title == "o portwatch mudou algo?" and r.why == "você pediu um bloco novo"


def test_parse_pick() -> None:
    sid = uuid4()
    assert parse_pick(None) is None and parse_pick("  ") is None
    assert parse_pick("new") == PICK_NEW and parse_pick(str(sid)) == sid
    try:
        parse_pick("lixo")
    except ValueError:
        pass
    else:
        raise AssertionError("pick inválido passou")


# ── R2 fraca (27/11): só "curta" não diz que é resposta ──────────────────────

def test_curta_sem_sim_nao_e_r2_fraca_no_bloco_da_pergunta() -> None:
    """O "Quer ouvir?" do bom dia levava "liga o ar": a rota fica lá, mas marcada para o juiz."""
    bom_dia, treino, joao, pw = _mundo(bom_dia="Quer ouvir o resumo das notícias?")
    r = route("liga o ar", "geral", "general", [bom_dia, treino, joao, pw], AGORA, settings=S)
    assert (r.rule, r.session_id, r.weak) == (R2, bom_dia.session_id, True)
    assert r.as_dict()["weak"] is True
    assert "curta" in r.why


def test_comeca_com_sim_e_r2_certa() -> None:
    bom_dia, treino, joao, pw = _mundo(bom_dia="Quer ouvir o resumo das notícias?")
    for texto in ("sim", "pode tocar", "agora não", "depois eu escuto"):
        r = route(texto, "geral", "general", [bom_dia, treino, joao, pw], AGORA, settings=S)
        assert (r.rule, r.session_id, r.weak) == (R2, bom_dia.session_id, False), texto
    assert route("foi bom o treino, subi o leg press pra 160", "geral", "general",
                 [*_mundo(treino="E aí, como foi o treino de perna?")], AGORA, settings=S).weak is False


def test_curta_no_bloco_onde_ele_acabou_de_falar_e_r2_certa() -> None:
    """"noticias do dia" 13 s depois do "bom dia", com o Neo perguntando ali (25/11): a R5 levaria igual."""
    bom_dia = _b(title="bom dia", keywords=("bom dia",), user_ago=1, neo="Dormiu bem?", neo_ago=0.5)
    treino, joao, pw = _mundo()[1:]
    r = route("noticias do dia", "geral", "general", [bom_dia, treino, joao, pw], AGORA, settings=S)
    assert (r.rule, r.session_id, r.weak) == (R2, bom_dia.session_id, False)


def test_regras_que_nao_sao_r2_nao_ficam_fracas() -> None:
    bom_dia, treino, joao, pw = _mundo()
    r = route("me lembra de pagar a internet amanhã cedo", "geral", "general", [bom_dia, treino, joao, pw],
              AGORA, settings=S)
    assert r.rule == R6 and r.weak is False


# ── R5 fraca (27/11): curta no foco, mas com assunto que o foco não tem ─────

def test_curta_com_palavra_que_o_foco_nao_tem_e_r5_fraca() -> None:
    """"placar do flamengo ontem?" 2 min depois de falar no bom dia: fica no foco, o juiz confere."""
    bom_dia, treino, joao, pw = _mundo()
    foco = _b(title="Presente da Ana", keywords=("ana", "presente"), user_ago=1)
    blocos = [bom_dia, treino, joao, pw, foco]
    ev = Evidence(weight={"placar": 4.2, "flamengo": 5.1})
    r = route("placar do flamengo ontem?", "geral", "general", blocos, AGORA, settings=S, evidence=ev)
    assert (r.rule, r.session_id, r.weak) == (R5, foco.session_id, True)
    assert "flamengo, placar" in r.why


def test_curta_sem_palavra_nova_continua_r5_certa() -> None:
    bom_dia, treino, joao, pw = _mundo()
    foco = _b(title="Presente da Ana", keywords=("ana", "presente"), user_ago=1)
    blocos = [bom_dia, treino, joao, pw, foco]
    # pronome só: nenhuma palavra de assunto
    r = route("e o outro?", "geral", "general", blocos, AGORA, settings=S, evidence=Evidence(weight={}))
    assert (r.rule, r.weak) == (R5, False)
    # a palavra está no bloco em foco; e palavra comum demais (abaixo do piso) não conta
    ev = Evidence(weight={"embrulho": 3.0, "ficou": 1.0}, body={foco.session_id: frozenset({"embrulho"})})
    r = route("e o embrulho, ficou?", "geral", "general", blocos, AGORA, settings=S, evidence=ev)
    assert (r.rule, r.session_id, r.weak) == (R5, foco.session_id, False)
