"""Envio por item, recusas honestas e a guarda de saída da página (job 542b36dc).

Caso (29/11/2026): formulário paginado com um envio por item. A
trava "um clique de envio por job" barrou o "Responder" da Q2 depois do da Q1.
A recusa entrou como ação executada, e a trava de repetição mandou clicar no
mesmo botão que recusava. O job morreu com 1 de 10 salva, e o relatório dizia
2 de 10 (docs/browser-envio-por-item-e-recusas-plan.md).
"""

from __future__ import annotations

import pytest

from core.browser_local.driver import BrowserLocalDriver, RecusaDoPortao, _eh_fechar
from core.entrega.efeito import chave_do_efeito
from core.browser_local.progresso import Progresso

from .test_driver import _FakeLLM, _FakeProvider, _driver, _snapshot
from .test_progresso_da_tarefa import _ALTERNATIVAS, _portal

_RESPONDER = 20
_PROXIMA = 21
_MODAL_DESCARTAR = 30
_MODAL_RESPONDER = 31


def _campus(questao: int, *, total: int = 3, marcada: int | None = None, salva: bool = False,
            modal: bool = False) -> dict:
    """A página do teste de progresso + "Próxima questão" + a guarda de saída da página."""
    snap = _portal(questao, total=total, marcada=marcada, salva=salva)
    elementos = list(snap["elements"])
    elementos.append({"ref": _PROXIMA, "tag": "button", "text": "Próxima questão"})
    if modal:
        elementos += [
            {"ref": _MODAL_DESCARTAR, "tag": "button", "text": "Descartar alteração", "menu": True},
            {"ref": _MODAL_RESPONDER, "tag": "button", "text": "Responder", "menu": True},
        ]
    return {**snap, "elements": elementos}


def _campus_vivo(total: int = 3):
    """Device dublê com estado: marcar, Responder (salva e avança), Próxima (guarda de saída)."""
    estado = {"q": 1, "marcada": {}, "salva": set(), "modal": False}
    cliques: list[int] = []

    async def act(action, args, timeout):
        q = estado["q"]
        if action == "browser.claim":
            return {"tab_ref": 42}
        if action == "browser.snapshot":
            return _campus(q, total=total, marcada=estado["marcada"].get(q),
                           salva=q in estado["salva"], modal=estado["modal"])
        if action == "browser.click":
            ref = args.get("ref")
            cliques.append(ref)
            if ref in (_RESPONDER, _MODAL_RESPONDER):
                estado["modal"] = False
                if estado["marcada"].get(q):
                    estado["salva"].add(q)
                    estado["q"] = min(q + 1, total)
                return {"ok": True, "label": "Responder", "saiu": True}
            if ref == _PROXIMA:
                if estado["marcada"].get(q) and q not in estado["salva"]:
                    # A guarda da página: "você alterou a questão e não clicou em responder".
                    estado["modal"] = True
                    return {"ok": True, "label": "Próxima questão"}
                estado["q"] = min(q + 1, total)
                return {"ok": True, "label": "Próxima questão", "saiu": True}
            k = ref // 2
            estado["marcada"][q] = k
            return {"ok": True, "label": f"Alternativa {k}: {_ALTERNATIVAS[k]}", "checked": True}
        return {"ok": True}

    return act, estado, cliques


@pytest.mark.asyncio
async def test_cada_questao_tem_o_seu_envio_e_o_modal_da_guarda_de_saida_passa():
    act, estado, cliques = _campus_vivo(total=3)
    passos = [
        {"thought": "Q1", "action": "click", "args": {"ref": 10}},
        {"thought": "salvar Q1", "action": "click", "args": {"ref": _RESPONDER}},
        {"thought": "Q2", "action": "click", "args": {"ref": 6}},
        # A Q2 era barrada pela trava única no job 542b36dc.
        {"thought": "salvar Q2", "action": "click", "args": {"ref": _RESPONDER}},
        {"thought": "Q3", "action": "click", "args": {"ref": 4}},
        # Avançar sem salvar abre a guarda; o "Responder" DELA é outro envio.
        {"thought": "próxima", "action": "click", "args": {"ref": _PROXIMA}},
        {"thought": "responder no modal", "action": "click", "args": {"ref": _MODAL_RESPONDER}},
        {"action": "done", "args": {"answer": "Respondi as 3 questões, sem finalizar."}},
    ]
    driver = BrowserLocalDriver(act=act, llm=_FakeLLM(_FakeProvider(passos)), model="fake",
                                delivery_contract={"tipo": "acao"}, operation_id="autorizacao")
    result = await driver.run("responda as 3 questões sem finalizar")

    assert cliques.count(_RESPONDER) == 2 and cliques.count(_MODAL_RESPONDER) == 1
    assert estado["salva"] == {1, 2, 3}
    recusas = [s.detail for s in driver.steps if not s.ok]
    assert not any("já foi" in r for r in recusas), recusas
    assert result.progresso[0].startswith("Progresso — Questão: 3 de 3 respondidas")


@pytest.mark.asyncio
async def test_o_mesmo_envio_repetido_e_recusado_no_portao_sem_virar_acao_executada():
    # A página não reage ao Responder (nada marcado não salva): repetir é o
    # mesmo envio, na mesma tela. A recusa sai do portão, com o motivo dele.
    act, _, cliques = _campus_vivo(total=3)
    passos = [
        {"thought": "enviar", "action": "click", "args": {"ref": _RESPONDER}},
        {"thought": "de novo", "action": "click", "args": {"ref": _RESPONDER}},
        {"thought": "de novo", "action": "click", "args": {"ref": _RESPONDER}},
        {"action": "give_up", "args": {"reason": "fim do roteiro"}},
    ]
    driver = BrowserLocalDriver(act=act, llm=_FakeLLM(_FakeProvider(passos)), model="fake",
                                delivery_contract={"tipo": "acao"}, operation_id="autorizacao")
    await driver.run("responda")

    assert cliques.count(_RESPONDER) == 1
    recusas = [s.detail for s in driver.steps if not s.ok and s.args.get("recusado")]
    assert len(recusas) == 2
    assert all("esse mesmo envio" in r for r in recusas), recusas
    assert not any("acabou de rodar" in r for r in recusas), "a recusa do portão não arma a trava de repetição"


def test_chave_separa_item_rotulo_e_conteudo_e_ignora_o_relogio_da_pagina():
    com = {"url": "https://x/q", "effect_region": {"text": "Questão 2 · 17:25:12", "fields": ["A: marcado"]}}
    relogio = {"url": "https://x/q", "effect_region": {"text": "Questão 2 · 17:25:59", "fields": ["A: marcado"]}}
    outra = {"url": "https://x/q", "effect_region": {"text": "Questão 3 · 17:25:12", "fields": ["A: marcado"]}}
    base = chave_do_efeito("click", "Responder", com, ("questao", 2))
    assert base == chave_do_efeito("click_text", "Responder", relogio, ("questao", 2))
    assert base != chave_do_efeito("click", "Responder", com, ("questao", 3))
    assert base != chave_do_efeito("click", "Confirmar envio", com, ("questao", 2))
    assert base != chave_do_efeito("click", "Responder", {**com, "effect_region": {"text": "x", "fields": ["B: marcado"]}},
                                   ("questao", 2))
    assert outra["effect_region"]["text"] != com["effect_region"]["text"]


def test_portao_no_validate_levanta_recusa_do_portao():
    driver = _driver([], delivery_contract={"tipo": "acao"}, operation_id="autorizacao")
    snap = _snapshot(elements=[{"ref": 2, "tag": "button", "text": "Enviar"}])
    driver._efeitos_feitos[chave_do_efeito("click", "Enviar", snap, None)] = 1
    with pytest.raises(RecusaDoPortao, match="esse mesmo envio"):
        driver._validate({"action": "click", "args": {"ref": 2}}, snap)
    # Outro botão na mesma tela é outro efeito.
    snap2 = _snapshot(elements=[{"ref": 2, "tag": "button", "text": "Enviar"},
                                {"ref": 3, "tag": "button", "text": "Confirmar", "menu": True}])
    assert driver._validate({"action": "click", "args": {"ref": 3}}, snap2)[0] == "click"


def test_trava_de_repeticao_nao_aponta_o_proprio_item_do_painel():
    driver = _driver([])
    snap = _campus(2, marcada=3, modal=True)
    driver._stuck = 1
    driver._stuck_signature = driver._signature("click", {"ref": _MODAL_RESPONDER})
    with pytest.raises(ValueError) as erro:
        driver._validate({"action": "click", "args": {"ref": _MODAL_RESPONDER}}, snap)
    texto = str(erro.value)
    assert f"[{_MODAL_RESPONDER}]" in texto and "item do painel aberto" in texto
    assert f'[{_MODAL_RESPONDER}] "Responder"' not in texto, "a saída sugerida não pode ser o alvo recusado"
    assert f'[{_MODAL_DESCARTAR}] "Descartar alteração"' in texto


def test_trava_armada_por_falha_solta_quando_a_tela_muda():
    driver = _driver([])
    driver._note_change(_snapshot(url="https://x/home"))
    # O `except` do laço arma a trava sem `_pending_signature` (clique `stale`).
    driver._stuck, driver._stuck_signature = 1, "click:49"
    driver._note_change(_snapshot(url="https://x/projeto", elements=[{"ref": 5, "tag": "a", "text": "Cadastro"}]))
    assert driver._stuck == 0 and driver._stuck_signature is None


# ── progresso pelo desfecho ─────────────────────────────────────────────────


def test_proxima_com_marcada_e_guarda_de_saida_nao_da_respondida():
    p = Progresso()
    p.ver(_campus(2))
    p.marcou(f"Alternativa 3: {_ALTERNATIVAS[3]}")
    p.ver(_campus(2, marcada=3))
    p.clicou("Próxima questão")
    p.ver(_campus(2, marcada=3, modal=True))
    assert not p.series["questao"].itens[2].respondida
    assert any("Questão 2 ◐ marcada, envio não confirmado" in l for l in p.linhas())


def test_responder_que_avanca_da_respondida_no_snapshot_seguinte():
    p = Progresso()
    p.ver(_campus(1))
    p.marcou(f"Alternativa 5: {_ALTERNATIVAS[5]}")
    p.clicou("Responder")
    assert not p.series["questao"].itens[1].respondida, "o rótulo não basta"
    p.ver(_campus(2))
    assert p.series["questao"].itens[1].respondida


# ── miudezas ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("rotulo,esperado", [
    ("× Fechar", True), ("Fechar", True), ("×", True), ("x", True), ("✕ Close", True),
    ("Voltar", False), ("Descartar alteração", False), ("Xadrez", False), ("Responder", False),
])
def test_rotulo_de_fechar(rotulo, esperado):
    assert _eh_fechar(rotulo) is esperado


def test_mesma_questao_anotada_duas_vezes_vira_uma_nota():
    driver = _driver([])
    driver.progresso.ver(_campus(1))
    driver._guardar_nota("Q1: itens de um backup completo = I, II, III → Alternativa 5 (I, II e III, apenas).")
    driver._guardar_nota("Q1: itens que entram no backup — I, II e III corretos (IV 'arquivos temporários "
                         "do sistema' não entra) → Alternativa 5")
    driver._guardar_nota("Q2: frequência do backup incremental → Alternativa 3")
    assert len(driver.notes) == 2
    assert driver.notes[0].startswith("Q1: itens que entram")


# ── diálogo nativo do navegador ─────────────────────────────────────────────


@pytest.mark.asyncio
async def test_confirm_cancelado_avisa_e_a_repeticao_passa_pela_trava_e_pelo_portao():
    # "Enviar" abre um confirm() nativo. O desktop cancela na 1ª vez e aceita
    # quando a mesma ação o abre de novo (`decidir_dialogo`).
    vezes = {"n": 0}
    acted: list[tuple[str, dict]] = []
    snap = _snapshot(elements=[{"ref": 2, "tag": "button", "text": "Enviar"}])

    async def act(action, args, timeout):
        acted.append((action, dict(args)))
        if action == "browser.claim":
            return {"tab_ref": 42}
        if action == "browser.snapshot":
            return snap
        if action == "browser.click":
            vezes["n"] += 1
            aceito = vezes["n"] > 1
            return {"ok": True, "label": "Enviar",
                    "dialogos": [{"tipo": "confirm", "mensagem": "Tem certeza?", "aceito": aceito}]}
        return {"ok": True}

    passos = [
        {"thought": "enviar", "action": "click", "args": {"ref": 2}},
        {"thought": "confirmar", "action": "click", "args": {"ref": 2}},
        {"action": "give_up", "args": {"reason": "fim do roteiro"}},
    ]
    driver = BrowserLocalDriver(act=act, llm=_FakeLLM(_FakeProvider(passos)), model="fake",
                                delivery_contract={"tipo": "acao"}, operation_id="autorizacao")
    await driver.run("envie o formulário")

    assert vezes["n"] == 2, "a repetição que aceita chegou ao device"
    detalhes = [s.detail for s in driver.steps if s.action == "click"]
    assert "CANCELEI" in detalhes[0] and "repita esta mesma ação" in detalhes[0]
    assert "ACEITEI" in detalhes[1]


def test_beforeunload_no_erro_do_navigate_libera_a_repeticao():
    driver = _driver([])
    driver._repetir_para_aceitar = None
    from core.browser_local.driver import _DIALOGO_CANCELADO
    erro = ("o navegador não respondeu a 'Page.navigate' a tempo — a página abriu um diálogo do navegador "
            "(beforeunload) e eu CANCELEI; repita a mesma ação para aceitar")
    assert _DIALOGO_CANCELADO.search(erro)
    assert not _DIALOGO_CANCELADO.search("página diz: e eu CANCELEI o pedido")


# ── a entrega diz a verdade ─────────────────────────────────────────────────


def test_freio_de_recusas_diz_o_motivo_e_a_entrega_traz_o_placar():
    from core.entrega.redacao import fallback

    result = {"v": 2, "contract": {"tipo": "acao", "quantidade": 1, "fonte": "pagina_do_item", "campos": []},
              "outcome": "partial", "gaps": ["effect_unconfirmed"],
              "gap_details": [{"code": "effect_unconfirmed", "clicked": True}],
              "items": [], "partial_items": [], "candidates": [], "coverage": {},
              "effect": {"clicked": True, "fields": ["Alternativa 5: marcado"]},
              "failure": {"code": "validation_error", "attempts": 4,
                          "motivo": "esse mesmo envio («Responder») já foi mandado neste job"},
              "progresso": ["Progresso — Questão: 1 de 10 respondidas · agora na Questão 2",
                            "- Questão 1 ✓ respondida — marquei «Alternativa 5»"]}
    _, relatorio = fallback(result)
    assert "corrigir os argumentos" not in relatorio
    assert "travas do navegador" in relatorio and "já foi mandado" in relatorio
    assert "1 de 10 respondidas" in relatorio
    assert "Campos preenchidos" not in relatorio, "o placar substitui os campos"


@pytest.mark.asyncio
async def test_servidor_aceita_o_envio_de_outro_item_e_recusa_o_mesmo():
    from types import SimpleNamespace as NS
    from core.entrega.server import ServerDelivery

    delivery = ServerDelivery({"tipo": "acao"}, operation_id="autorizacao")
    node = NS(node_name="BUTTON", node_value="", attributes={},
              children_nodes=[NS(node_value="Responder", children_nodes=[])],
              parent_node=NS(node_name="FORM", parent_node=None))
    regioes = iter([{"text": "Questão 1 de 10", "fields": ["A: marcado"]},
                    {"text": "Questão 2 de 10", "fields": ["C: marcado"]},
                    {"text": "Questão 2 de 10", "fields": ["C: marcado"]}])

    async def element(index):
        return node

    async def sample(browser):
        return {"url": "https://x/q", "effect_region": next(regioes)}

    delivery.sample = sample
    chamadas = []

    async def click(**kwargs):
        chamadas.append(kwargs)
        return NS(error=None)

    guarded = delivery.guard_effect("click", click, NS)
    args = {"params": NS(index=5), "browser_session": NS(get_element_by_index=element)}
    await guarded(**args)
    await guarded(**args)
    assert len(chamadas) == 2, "a Q2 é outro envio"
    assert "já foi tentado" in (await guarded(**args)).error
    assert len(chamadas) == 2


# ── a prova do efeito pelo progresso (job 8aae58ee) ─────────────────────────


@pytest.mark.asyncio
async def test_serie_completa_no_contador_prova_o_efeito_e_o_done_passa_de_primeira():
    # Job 8aae58ee: 10/10 respondidas com prova da página, e o portão recusou o
    # `done` três vezes porque a prova de `acao` só conhecia `note` + `confirmacao`.
    from core.entrega.redacao import fallback

    act, estado, _ = _campus_vivo(total=2)
    passos = [
        {"thought": "Q1", "action": "click", "args": {"ref": 10}},
        {"thought": "salvar", "action": "click", "args": {"ref": _RESPONDER}},
        {"thought": "Q2", "action": "click", "args": {"ref": 6}},
        {"thought": "salvar", "action": "click", "args": {"ref": _RESPONDER}},
        {"action": "done", "args": {"answer": "Respondi as 2, sem finalizar."}},
    ]
    driver = BrowserLocalDriver(act=act, llm=_FakeLLM(_FakeProvider(passos)), model="fake",
                                delivery_contract={"tipo": "acao"}, operation_id="autorizacao")
    result = await driver.run("responda as 2 questões sem finalizar")

    assert estado["salva"] == {1, 2}
    assert not [s for s in driver.steps if s.action == "done" and not s.ok], "o done não pode ser recusado"
    entrega = result.delivery_result
    assert entrega["outcome"] == "complete" and entrega["effect"]["fonte"] == "progresso"
    assert {k: entrega["progresso_placar"][k] for k in ("respondidas", "total", "nao_vistas")} == {
        "respondidas": 2, "total": 2, "nao_vistas": []}
    conclusao, relatorio = fallback(entrega)
    assert conclusao == "**A página confirmou a ação: 2 de 2 respondidas. Marquei e enviei 2 (1–2).**"
    assert "2 de 2 respondidas" in relatorio and "Campos preenchidos" not in relatorio


@pytest.mark.asyncio
async def test_serie_incompleta_nao_confirma_e_a_conclusao_cita_o_placar():
    from core.entrega.redacao import fallback

    act, _, _ = _campus_vivo(total=3)
    passos = [
        {"thought": "Q1", "action": "click", "args": {"ref": 10}},
        {"thought": "salvar", "action": "click", "args": {"ref": _RESPONDER}},
        {"action": "give_up", "args": {"reason": "acabou o tempo"}},
    ]
    driver = BrowserLocalDriver(act=act, llm=_FakeLLM(_FakeProvider(passos)), model="fake",
                                delivery_contract={"tipo": "acao"}, operation_id="autorizacao")
    result = await driver.run("responda as 3 questões")

    entrega = result.delivery_result
    assert not entrega["effect"].get("confirmed")
    conclusao, relatorio = fallback(entrega)
    # A Q2 foi vista sem resposta; a Q3 nunca foi aberta: são coisas diferentes.
    assert conclusao == "**Conferi 2 de 3 questões (1 respondida); não abri 3.**"
    assert "Sem envio confirmado pela página: 2." in relatorio
    assert "esta tarefa não as viu" in relatorio
    assert "não encontrei uma confirmação nova" not in relatorio


def test_recusa_do_portao_diz_como_provar_o_efeito():
    from core.entrega.termino import render_gap

    texto = render_gap({"code": "effect_unconfirmed", "clicked": True})
    assert "não vi confirmação nova" in texto and "`confirmacao`" in texto


@pytest.mark.asyncio
async def test_wait_for_que_parou_porque_a_pagina_trocou_diz_isso():
    snap = _snapshot(url="https://sistema/#!/access/login")

    async def act(action, args, timeout):
        if action == "browser.wait_for":
            return {"ok": False, "mudou": True, "url": "https://sistema/#!/access/rules"}
        return {"ok": True}

    driver = BrowserLocalDriver(act=act, llm=_FakeLLM(_FakeProvider([])), model="fake")
    detalhe = await driver._executar("wait_for", {"text": "PROJETO DE ENSINO"}, snap)
    assert "a página trocou para https://sistema/#!/access/rules" in detalhe
    assert "«PROJETO DE ENSINO»" in detalhe


# ── nada a fazer: o portão nunca pede um efeito (job b6e4f89b) ──────────────


@pytest.mark.asyncio
async def test_tudo_ja_salvo_o_portao_manda_passar_pelas_nao_vistas_e_nao_enviar():
    # Job b6e4f89b: as 10 já estavam salvas, a tarefa abriu 3 e o portão pediu
    # `confirmacao`. Recusada por falta de clique final, o modelo tentou clicar
    # em "Responder" para ter a prova. Agora o portão manda ver as não vistas.
    act, estado, cliques = _campus_vivo(total=3)
    estado["marcada"].update({1: 5, 2: 3, 3: 2})
    estado["salva"].update({1, 2, 3})
    passos = [
        {"action": "done", "args": {"answer": "Já estavam todas respondidas."}},
        {"thought": "ver a 2", "action": "click", "args": {"ref": _PROXIMA}},
        {"thought": "ver a 3", "action": "click", "args": {"ref": _PROXIMA}},
        {"action": "done", "args": {"answer": "As 3 estão respondidas; não finalizei."}},
    ]
    driver = BrowserLocalDriver(act=act, llm=_FakeLLM(_FakeProvider(passos)), model="fake",
                                delivery_contract={"tipo": "acao"}, operation_id="autorizacao")
    result = await driver.run("responda as questões que faltam, sem finalizar")

    recusas = [s.detail for s in driver.steps if s.action == "done" and not s.ok]
    assert len(recusas) == 1 and "passe pelas não vistas (2–3)" in recusas[0]
    assert "confirmacao" not in recusas[0]
    assert _RESPONDER not in cliques and _MODAL_RESPONDER not in cliques, "nada foi reenviado"
    assert result.delivery_result["outcome"] == "complete"


@pytest.mark.asyncio
async def test_sem_contador_e_sem_envio_o_portao_avisa_uma_vez_e_o_desfecho_diz_nada_enviado():
    from core.entrega.redacao import fallback

    driver = _driver([
        {"action": "done", "args": {"answer": "Já estava enviado."}},
        {"action": "note", "args": {"texto": "fim", "confirmacao": "Enviado com sucesso"}},
        {"action": "done", "args": {"answer": "A página já mostrava o envio."}},
    ], delivery_contract={"tipo": "acao"}, operation_id="autorizacao")
    result = await driver.run("envie o formulário")

    recusas = [s.detail for s in driver.steps if s.action == "done" and not s.ok]
    assert len(recusas) == 1 and "nada foi enviado nesta tarefa" in recusas[0]
    assert "Não clique em enviar ou finalizar só para produzir prova" in recusas[0]
    nota = next(s.detail for s in driver.steps if s.action == "note")
    assert "nada foi enviado nesta tarefa" in nota and "antes e depois do clique final" not in nota
    assert result.status == "completed"
    _, relatorio = fallback(result.delivery_result)
    assert "Nada foi enviado nesta tarefa." in relatorio


def test_recusa_do_portao_sem_envio_nao_pede_confirmacao():
    from core.entrega.termino import render_gap

    texto = render_gap({"code": "effect_unconfirmed", "clicked": False})
    assert "nada foi enviado" in texto and "`confirmacao`" not in texto


# ── tela de transição e orçamento próprio das não vistas (job 2b4028ad) ─────


@pytest.mark.asyncio
async def test_done_numa_pagina_sem_elementos_e_recusado_uma_vez():
    # "#!/access/login" com 0 elementos e "Obtendo suas configurações…" virou
    # "o site pediu login"; um passo depois a página estava logada.
    telas = iter([
        _snapshot(url="about:blank", elements=[{"ref": 0, "tag": "body", "text": ""}]),
        _snapshot(url="https://sistema/#!/access/login", title="Login | Sistema", elements=[],
                  text="Seu ambiente virtual\nObtendo suas configurações..."),
    ])
    pedidos: list[dict] = []
    logada = _snapshot(url="https://sistema/#!/app/home", elements=[{"ref": 1, "tag": "a", "text": "Cadastro"}])

    async def act(action, args, timeout):
        if action == "browser.claim":
            return {"tab_ref": 42}
        if action == "browser.snapshot":
            pedidos.append(dict(args))
            return next(telas, logada)
        if action == "browser.navigate":
            return {"ok": True, "url": args.get("url")}
        return {"ok": True}

    passos = [
        {"action": "navigate", "args": {"url": "https://portal/"}},
        {"action": "done", "args": {"answer": "O site pediu login."}},
        {"action": "done", "args": {"answer": "Está logado na home."}},
    ]
    driver = BrowserLocalDriver(act=act, llm=_FakeLLM(_FakeProvider(passos)), model="fake")
    result = await driver.run("abra o portal")

    recusas = [s.detail for s in driver.steps if s.action == "done" and not s.ok]
    assert len(recusas) == 1 and "NENHUM elemento" in recusas[0]
    assert "Obtendo suas configurações" in recusas[0]
    assert result.status == "completed" and "logado" in result.summary
    assert any(p.get("assentar_ms") for p in pedidos), "o snapshot seguinte espera a página assentar"


@pytest.mark.asyncio
async def test_repetir_o_done_na_pagina_vazia_passa():
    vazia = _snapshot(elements=[], text="Documento de texto puro")

    async def act(action, args, timeout):
        if action == "browser.claim":
            return {"tab_ref": 42}
        if action == "browser.snapshot":
            return vazia
        return {"ok": True}

    passos = [{"action": "scroll", "args": {"delta": 600}},
              {"action": "done", "args": {"answer": "Li o texto."}},
              {"action": "done", "args": {"answer": "Li o texto, é isso."}}]
    driver = BrowserLocalDriver(act=act, llm=_FakeLLM(_FakeProvider(passos)), model="fake")
    result = await driver.run("leia a página")
    assert result.status == "completed"
    assert len([s for s in driver.steps if s.action == "done" and not s.ok]) == 1


@pytest.mark.asyncio
async def test_done_de_cara_numa_pagina_vazia_nao_e_recusado():
    # Sem ação nossa antes, não há tela em trânsito para esperar.
    vazia = _snapshot(elements=[], text="Documento de texto puro")

    async def act(action, args, timeout):
        if action == "browser.claim":
            return {"tab_ref": 42}
        if action == "browser.snapshot":
            return vazia
        return {"ok": True}

    driver = BrowserLocalDriver(act=act, llm=_FakeLLM(_FakeProvider([{"action": "done", "args": {"answer": "ok"}}])),
                                model="fake")
    result = await driver.run("leia a página")
    assert result.status == "completed"
    assert not [s for s in driver.steps if not s.ok]


@pytest.mark.asyncio
async def test_nao_vistas_tem_orcamento_proprio_mesmo_com_o_prazo_do_portao_vencido():
    act, estado, cliques = _campus_vivo(total=3)
    estado["marcada"].update({1: 5, 2: 3, 3: 2})
    estado["salva"].update({1, 2, 3})
    passos = [
        {"action": "done", "args": {"answer": "Já estavam todas."}},
        {"thought": "ver a 2", "action": "click", "args": {"ref": _PROXIMA}},
        {"thought": "ver a 3", "action": "click", "args": {"ref": _PROXIMA}},
        {"action": "done", "args": {"answer": "As 3 estão respondidas; não finalizei."}},
    ]
    driver = BrowserLocalDriver(act=act, llm=_FakeLLM(_FakeProvider(passos)), model="fake",
                                delivery_contract={"tipo": "acao"}, operation_id="autorizacao")
    # O prazo do `Gate` já se foi (no job 2b4028ad, por uma recusa anterior).
    driver.delivery.gate.refusals = driver.delivery.gate.max_refusals
    result = await driver.run("responda as questões que faltam, sem finalizar")

    recusas = [s.detail for s in driver.steps if s.action == "done" and not s.ok]
    assert len(recusas) == 1 and "passe pelas não vistas" in recusas[0]
    assert _RESPONDER not in cliques
    assert result.delivery_result["outcome"] == "complete"


@pytest.mark.asyncio
async def test_nao_vistas_para_de_insistir_no_limite():
    act, estado, _ = _campus_vivo(total=3)
    estado["marcada"].update({1: 5, 2: 3, 3: 2})
    estado["salva"].update({1, 2, 3})
    passos = [{"action": "done", "args": {"answer": "Já estavam."}}] * 4
    driver = BrowserLocalDriver(act=act, llm=_FakeLLM(_FakeProvider(passos)), model="fake",
                                delivery_contract={"tipo": "acao"}, operation_id="autorizacao")
    result = await driver.run("responda as questões que faltam, sem finalizar")
    recusas = [s.detail for s in driver.steps if s.action == "done" and not s.ok]
    limite = driver.delivery.config.portao_nao_vistas_max
    assert sum("passe pelas não vistas" in r for r in recusas) == limite
    # Depois do limite, as não vistas param de ser cobradas (e o freio de tela
    # repetida, que já existia, encerra quem insiste sem fazer nada).
    assert all("passe pelas não vistas" not in r for r in recusas[limite:])
    assert result.delivery_result["outcome"] == "partial"
