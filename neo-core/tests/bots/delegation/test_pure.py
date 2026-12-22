"""Sessão filha (docs/bots-sessao-filha-plan.md): as peças puras."""

from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

from core.bots.self import brief as b
from core.bots.self import completion as c
from core.bots.self import envelope as e
from core.bots.self import relay
from core.bots.self.gate import should_delegate
from shared.ajustes import Delegation

CFG = Delegation(mode="on")
PEDIDO = "monta um documento pdf sobre a primeira revolucao industrial em 4 paginas no maximo"


def _gate(text, *, intent="cognitive", onde="sandbox", tool=None, skill=None, pick=None, cfg=CFG):
    return should_delegate(intent=intent, onde=onde, tool_name=tool, skill_hint=skill, text=text, pick=pick, cfg=cfg)


# ── a porta (§5.1) ─────────────────────────────────────────────────────

def test_pedido_do_pdf_delega_com_o_kit_de_documento():
    g = _gate(PEDIDO)
    assert g.delegate and g.kit == "document" and g.why == "artefato:pdf"


def test_artefato_com_acento_conta():
    assert _gate("faz uma apresentação dos gastos do mês").delegate


def test_maquina_navegador_musica_e_agenda_ficam_no_pai():
    assert not _gate(PEDIDO, onde="maquina").delegate
    assert not _gate(PEDIDO, onde="navegador").delegate
    assert not _gate(PEDIDO, skill="music").delegate
    assert not _gate(PEDIDO, tool="schedule_create").delegate
    assert not _gate(PEDIDO, intent="home_assistant").delegate
    assert not _gate(PEDIDO, onde=None).delegate


def test_verbo_sem_artefato_so_conta_em_mensagem_longa():
    assert not _gate("cria ai e pede confirmacao").delegate  # S0: falso positivo real
    assert _gate("pesquisa os tres melhores notebooks ate cinco mil reais e compara").delegate


def test_icones_do_compositor_ganham_da_regra():
    assert _gate("oi", onde=None, intent="home_assistant", pick="force").delegate
    assert not _gate(PEDIDO, pick="never").delegate


# ── o briefing (§4.2) ──────────────────────────────────────────────────

def test_a_guarda_acha_numero_formato_e_nome():
    itens = b.constraints("Faz um pdf de 4 páginas no máximo sobre James Watt, em docx também")
    assert "pdf" in itens and "docx" in itens
    assert any("4 páginas" in i for i in itens)
    assert "James Watt" in itens


def test_o_que_a_reescrita_derrubou_volta():
    itens = b.constraints(PEDIDO)
    faltam = b.missing_constraints("Monte um PDF sobre a Primeira Revolução Industrial.", itens)
    assert any("4" in f for f in faltam)
    assert not b.missing_constraints("Monte um PDF de no máximo 4 páginas.", itens)


def test_planejador_mapeia_refs_e_descarta_as_inventadas():
    mapa = {"m1": "id-1", "m2": "id-2"}
    br = b.parse_planner('ok {"task": "Monte o PDF", "refs": ["m2", "m9"], "unresolved": []}', mapa)
    assert br.ok and br.refs == ["id-2"]
    assert b.parse_planner("sem json", mapa).error
    assert b.parse_planner('{"task": "", "refs": [], "unresolved": []}', mapa).error
    pergunta = b.parse_planner('{"task": "", "unresolved": ["qual forma?"]}', mapa)
    assert pergunta.unresolved == ["qual forma?"] and not pergunta.ok


def test_prompt_do_planejador_vai_em_ordem_e_com_ids():
    msgs = [b.ParentMessage("b", "assistant", "segunda", datetime(2026, 11, 28, 10, 5)),
            b.ParentMessage("a", "user", "primeira", datetime(2026, 11, 28, 10, 0))]
    user, mapa = b.planner_prompt("faz daquela forma", msgs, [], [{"name": "x.pdf", "file_id": "f1"}],
                                  max_chars=4000)
    assert user.index("primeira") < user.index("segunda")
    assert mapa == {"m1": "a", "m2": "b"} and "x.pdf" in user


def test_a_filha_recebe_literal_tarefa_restricoes_e_fonte_integra():
    fonte = b.ParentMessage("a", "assistant", "Use tópicos curtos e uma linha do tempo.", None)
    msg = b.child_message(text="faz daquela forma", brief=b.Brief(task="Monte o PDF em tópicos."),
                          quotes=[fonte], missing=["4 páginas"], files=[], ref_max_chars=3000)
    assert "faz daquela forma" in msg and "Monte o PDF em tópicos." in msg
    assert "4 páginas" in msg and "uma linha do tempo" in msg and "step_deliver" in msg


# ── o envelope (§6) ────────────────────────────────────────────────────

def test_envelope_valido_e_os_erros_que_voltam_ao_modelo():
    a, erros = e.validate({"conclusion": "Montei o PDF.", "text": "# x", "files": ["f1"]},
                          conclusion_max=320, text_max=6000)
    assert not erros and a.files == [{"file_id": "f1", "name": ""}] and a.status == "done"
    _, erros = e.validate({"text": "x", "extra": 1}, conclusion_max=320, text_max=6000)
    assert any("desconhecidos" in x for x in erros) and any("conclusion" in x for x in erros)
    _, erros = e.validate({"conclusion": "ok", "status": "talvez"}, conclusion_max=320, text_max=6000)
    assert erros
    assert e.Answer.from_dict(a.as_dict()) == a and e.Answer.from_dict({"conclusion": "x"}) is None


# ── o fim da etapa (§4.5) ──────────────────────────────────────────────

def test_fim_por_estado_nunca_pela_ultima_fala():
    normal = c.TurnEnd("Pronto.")
    assert c.decide(end=normal, open_jobs=1, delivered=True, nudges=0, nudge_max=1, has_partial=True) == c.WAIT
    assert c.decide(end=normal, open_jobs=0, delivered=True, nudges=0, nudge_max=1, has_partial=True) == c.DELIVER
    assert c.decide(end=normal, open_jobs=0, delivered=False, nudges=0, nudge_max=1, has_partial=True) == c.NUDGE
    assert c.decide(end=normal, open_jobs=0, delivered=False, nudges=1, nudge_max=1, has_partial=True) == c.PARTIAL
    assert c.decide(end=normal, open_jobs=0, delivered=False, nudges=1, nudge_max=1, has_partial=False) == c.FAILED
    prazo = c.TurnEnd(None, timed_out=True)
    assert c.decide(end=prazo, open_jobs=0, delivered=False, nudges=0, nudge_max=1, has_partial=False) == c.FAILED


def test_terminador_falha_e_pedido_do_mac_nao_sao_conclusao():
    assert not c.TurnEnd("Parei este turno aqui. Me diz se quer que eu siga.").normal
    assert not c.TurnEnd("Não consegui responder agora — deu erro do meu lado.").normal
    assert not c.TurnEnd("Bati no limite.", not_conclusion=("Bati no limite.",)).normal
    assert not c.TurnEnd(None, pending_client="run_command").normal
    assert c.TurnEnd("Montei o PDF com 4 páginas.").normal


# ── o repasse (§4.1, passo 7) ──────────────────────────────────────────

def _ans(**kw):
    base = {"conclusion": "Montei o PDF de 4 páginas sobre a Revolução Industrial.", "text": "## Resumo\n...",
            "files": [], "status": "done"}
    base.update(kw)
    return e.Answer(**base)


def test_repasse_vira_camadas_com_relatorio_aberto_e_nota_do_cerebro():
    ent = relay.entrega(_ans(), title="PDF", child_session_id="c-1", step_id="s-1",
                        conclusion_max_chars=320, text_max_chars=6000)
    assert ent["conclusao"].startswith("Montei o PDF") and ent["relatorio"] == "## Resumo\n..."
    assert ent["relatorio_aberto"] is True and not ent["fatos"]
    assert "c-1" in ent["cerebro"][0] and any("c-1" in x for x in ent["bastidores"])


def test_conclusao_com_caminho_vira_texto_fixo_e_parcial_avisa():
    ent = relay.entrega(_ans(conclusion="Salvei em /workspace/out/revolucao.pdf"), title="PDF da revolução",
                        child_session_id="c", step_id="s", conclusion_max_chars=320, text_max_chars=6000)
    assert ent["conclusao"] == "Pronto: PDF da revolução."
    ent = relay.entrega(_ans(status="partial"), title="x", child_session_id="c", step_id="s",
                        conclusion_max_chars=320, text_max_chars=6000, inferred=True)
    assert ent["fatos"] and "parcial" in ent["fatos"][0]


def test_texto_longo_e_cortado_com_aviso():
    ent = relay.entrega(_ans(text="a" * 9000), title="x", child_session_id="c", step_id="s",
                        conclusion_max_chars=320, text_max_chars=1000)
    assert len(ent["relatorio"]) < 1100 and "sessão à parte" in ent["relatorio"]


def test_turno_da_filha_nao_aprende_nem_rotaciona():
    from modules.desktop.ai_service import AIService, _bot_step_work_prompt

    assert AIService._learns_from_turn({"source": "bot_step"}) is False
    assert AIService._learns_from_turn({}) is True
    assert AIService._is_bot_step_turn({"source": "bot_step"})
    assert len(_bot_step_work_prompt()) < 2500


def test_sessao_filha_e_dona_de_si():
    from core.session.session_manager import is_bot_step_session

    assert is_bot_step_session(SimpleNamespace(service="neo-bot-step", extra_metadata={}))
    assert not is_bot_step_session(SimpleNamespace(service="neo-desktop-tauri", extra_metadata={}))
