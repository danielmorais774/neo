"""Estado que já estava cumprido antes da tarefa (sessão e89667bb, job ad9db2e9, 03/12/2026).

Caso: o Daniel mandou responder um quiz que já estava todo respondido, para ver
a reação. O navegador passou pelas 10, viu cada uma marcada, leu "Avaliação 100%
concluída. Clique em finalizar" e não finalizou. A entrega disse "Ficou
incompleto: a página confirma 0 de 10 respondidas".

Mecanismo: o livro só aceitava como prova de "salva" um evento DESTA tarefa (o
contador avançar depois do envio) ou o botão de envio desabilitado com a
marcada. Nessa página o "Responder" segue habilitado com a resposta salva, e o
placar agregado que a própria página escreve era ignorado. Sem caminho de
prova, o que já estava feito virava "incompleto", e a falta de prova virava uma
negativa atribuída à página.
"""

from __future__ import annotations

import pytest

from core.browser_local.driver import BrowserLocalDriver
from core.browser_local.progresso import Progresso, ler_conclusao
from core.entrega.redacao import fallback

from .test_driver import _FakeLLM, _FakeProvider, _snapshot
from .test_envio_por_item import _MODAL_RESPONDER, _PROXIMA, _RESPONDER
from .test_progresso_da_tarefa import _ALTERNATIVAS

_COMPLETA = "Avaliação 100% concluída. Clique em finalizar"


#: Os quadradinhos numerados da barra "QUESTÕES": é por eles que o job
#: ad9db2e9 passou de uma questão à outra (não é botão de envio).
_QUADRO = 40


def _prova(questao: int, *, total: int = 3, marcada: int | None = None, salvas: int = 0,
           com_placar: bool = True, responder_desabilitado: bool = False) -> dict:
    """A página do job ad9db2e9 (quiz de teste): ao abrir uma
    questão, o "Responder" vem HABILITADO sempre que há marcada, salva ou não.
    Só fica desabilitado logo depois de salvar a última pendente. O placar
    agregado da página fica ao lado."""
    elementos = []
    for k, texto in _ALTERNATIVAS.items():
        elementos.append({"ref": 2 * k, "tag": "label", "text": f"Alternativa {k}: {texto}",
                          "checked": k == marcada})
    elementos.append({"ref": _RESPONDER, "tag": "button", "text": "Responder",
                      "disabled": marcada is None or responder_desabilitado})
    elementos.append({"ref": _PROXIMA, "tag": "button", "text": "Próxima questão"})
    elementos += [{"ref": _QUADRO + n, "tag": "a", "text": str(n)} for n in range(1, total + 1)]
    pct = round(100 * salvas / total)
    placar = (_COMPLETA if pct == 100 else f"{pct}% concluído do quiz") if com_placar else ""
    return _snapshot(
        url=f"http://localhost:3000/quiz/questoes/{questao}",
        elements=elementos,
        tela=(f"QUESTÃO {questao}\nENUNCIADO {questao}\nTEMPO RESTANTE\n00:48:05\n"
              f"PROGRESSO DA AVALIAÇÃO\n{placar}\nQUESTÕES\n1 2 3"),
        resto=f"Questão {questao} de {total} Responder Finalizar Avaliacao",
    )


def _vivo(total: int = 3, *, com_placar: bool = True):
    """Device dublê com estado: o Responder salva e avança; a Próxima avança."""
    estado = {"q": 1, "marcada": {}, "salva": set(), "travado": False}
    cliques: list[int] = []

    async def act(action, args, timeout):
        q = estado["q"]
        if action == "browser.claim":
            return {"tab_ref": 42}
        if action == "browser.snapshot":
            return _prova(q, total=total, marcada=estado["marcada"].get(q),
                          salvas=len(estado["salva"]), com_placar=com_placar,
                          responder_desabilitado=estado["travado"])
        if action == "browser.click":
            ref = args.get("ref")
            cliques.append(ref)
            if ref in (_RESPONDER, _MODAL_RESPONDER):
                if estado["marcada"].get(q):
                    estado["salva"].add(q)
                    # Como a página real: vai para a próxima PENDENTE; sem pendente,
                    # fica e o "Responder" segue desabilitado.
                    pendentes = [n for n in range(1, total + 1) if n not in estado["salva"]]
                    proxima = next((n for n in pendentes if n > q), pendentes[0] if pendentes else q)
                    estado["travado"] = proxima == q
                    estado["q"] = proxima
                return {"ok": True, "label": "Responder", "saiu": True}
            if ref == _PROXIMA:
                estado["q"], estado["travado"] = min(q + 1, total), False
                return {"ok": True, "label": "Próxima questão", "saiu": True}
            if ref and ref > _QUADRO:
                estado["q"], estado["travado"] = ref - _QUADRO, False
                return {"ok": True, "label": str(ref - _QUADRO), "saiu": True}
            k = ref // 2
            estado["marcada"][q] = k
            return {"ok": True, "label": f"Alternativa {k}: {_ALTERNATIVAS[k]}", "checked": True}
        return {"ok": True}

    return act, estado, cliques


def _passar_por_todas(total: int, fim: str) -> list[dict]:
    passos = [{"thought": f"ver a {n + 1}", "action": "click", "args": {"ref": _QUADRO + n + 1}}
              for n in range(1, total)]
    return passos + [{"action": "done", "args": {"answer": fim}}]


# ── o placar agregado da página ─────────────────────────────────────────────


def test_le_o_placar_agregado_da_pagina():
    assert ler_conclusao(_snapshot(tela=f"PROGRESSO\n{_COMPLETA}")) == (100, _COMPLETA)
    assert ler_conclusao(_snapshot(tela="40% concluído do quiz"))[0] == 40
    assert ler_conclusao(_snapshot(tela="Pergunta 14 de 36 39% concluído"))[0] == 39
    assert ler_conclusao(_snapshot(tela="Quiz 100% complete"))[0] == 100
    assert ler_conclusao(_snapshot(tela="página sem placar")) is None


def test_dois_percentuais_na_mesma_tela_nao_dizem_qual_e_o_da_serie():
    assert ler_conclusao(_snapshot(tela="Módulo 1: 100% concluído\nMódulo 2: 40% concluído")) is None


# ── o livro ─────────────────────────────────────────────────────────────────


def test_marcada_que_a_pagina_trazia_com_placar_100_e_respondida():
    p = Progresso()
    p.ver(_prova(1, marcada=3, salvas=3))
    item = p.series["questao"].itens[1]
    assert item.respondida and item.como == "já estava"
    # As não vistas contam pela página: ela diz que a série está completa.
    assert p.placar() == (3, 3)
    detalhe = p.placar_detalhado()
    assert detalhe["nao_vistas"] == [] and detalhe["pagina"] == _COMPLETA
    assert detalhe["nada_marcado_nesta_tarefa"]
    assert any("contam como respondidas" in l for l in p.linhas())


def test_sem_placar_agregado_a_marcada_encontrada_fica_sem_prova():
    p = Progresso()
    p.ver(_prova(1, marcada=3, com_placar=False))
    assert not p.series["questao"].itens[1].respondida
    assert p.placar_detalhado()["pendentes_encontradas"] == [1]


def test_placar_abaixo_de_100_nao_da_prova_a_ninguem():
    p = Progresso()
    p.ver(_prova(1, marcada=3, salvas=2))
    assert not p.series["questao"].itens[1].respondida
    prompt = p.para_o_prompt()
    assert "A página mostra 67% concluído (cerca de 2 de 3 salvas)." in prompt
    assert "Já estavam marcadas quando você chegou: 1" in prompt
    assert "envio não confirmado" not in prompt


def test_marcacao_minha_sem_envio_numa_pagina_100_continua_sem_prova():
    # O 100% é da resposta ANTIGA: trocar de alternativa sem "Responder" não
    # está salvo, e o placar da página não pode dizer o contrário.
    p = Progresso()
    p.ver(_prova(1, marcada=3, salvas=3))
    p.marcou(f"Alternativa 5: {_ALTERNATIVAS[5]}")
    p.ver(_prova(1, marcada=5, salvas=3))
    item = p.series["questao"].itens[1]
    assert item.como == "marquei" and not item.respondida
    assert p.placar() == (2, 3)
    assert not p.nada_marcado_nesta_tarefa()


def test_clicar_na_alternativa_que_ja_estava_nao_vira_marcacao_minha():
    p = Progresso()
    p.ver(_prova(1, marcada=3, salvas=3))
    p.marcou(f"Alternativa 3: {_ALTERNATIVAS[3]}")
    p.ver(_prova(1, marcada=3, salvas=3))
    item = p.series["questao"].itens[1]
    assert item.como == "já estava" and item.respondida
    assert p.nada_marcado_nesta_tarefa()


# ── a tarefa inteira (o job ad9db2e9) ───────────────────────────────────────


@pytest.mark.asyncio
async def test_quiz_ja_respondido_entrega_ja_estava_feito_e_nada_enviado():
    act, estado, cliques = _vivo(total=3)
    estado["marcada"].update({1: 3, 2: 2, 3: 1})
    estado["salva"].update({1, 2, 3})
    driver = BrowserLocalDriver(
        act=act, llm=_FakeLLM(_FakeProvider(_passar_por_todas(3, "A página mostra 100% concluída; não finalizei."))),
        model="fake", delivery_contract={"tipo": "acao"}, operation_id="autorizacao")
    result = await driver.run("responda todas as questões, sem finalizar")

    assert not [s for s in driver.steps if s.action == "done" and not s.ok], "o done passa de primeira"
    assert _RESPONDER not in cliques and _MODAL_RESPONDER not in cliques, "nada foi reenviado"
    entrega = result.delivery_result
    assert entrega["outcome"] == "complete"
    assert entrega["effect"]["ja_estava"] and entrega["effect"]["excerpt"] == _COMPLETA
    conclusao, relatorio = fallback(entrega)
    assert conclusao == "**Já estava feito: a página já mostrava 3 de 3 respondidas. Não marquei nem enviei nada.**"
    assert "Avaliação 100% concluída" in relatorio
    assert "3 de 3 respondidas" in relatorio and "◐" not in relatorio
    assert "Ficou incompleto" not in conclusao + relatorio


@pytest.mark.asyncio
async def test_ja_marcado_sem_placar_da_pagina_nao_vira_a_pagina_confirma_zero():
    # A mesma cena num site que não escreve placar agregado: não há prova de
    # que estão salvas, e também não há de que faltam.
    act, estado, cliques = _vivo(total=3, com_placar=False)
    estado["marcada"].update({1: 3, 2: 2, 3: 1})
    estado["salva"].update({1, 2, 3})
    passos = _passar_por_todas(3, "As 3 já estavam marcadas.") + [
        {"action": "done", "args": {"answer": "As 3 já estavam marcadas; não finalizei."}}]
    driver = BrowserLocalDriver(act=act, llm=_FakeLLM(_FakeProvider(passos)), model="fake",
                                delivery_contract={"tipo": "acao"}, operation_id="autorizacao")
    result = await driver.run("responda todas as questões, sem finalizar")

    assert _RESPONDER not in cliques
    conclusao, relatorio = fallback(result.delivery_result)
    assert conclusao == ("**3 de 3 já estavam marcadas quando cheguei, mas a página não mostra se estão "
                         "salvas. Não marquei nem enviei nada.**")
    assert "a página confirma 0" not in conclusao
    assert "Já estavam marcadas quando cheguei, sem prova de que estão salvas: 1–3." in relatorio
    assert "Sem envio confirmado pela página" not in relatorio


@pytest.mark.asyncio
async def test_parte_minha_parte_encontrada_com_placar_100_e_acao_desta_tarefa():
    act, estado, cliques = _vivo(total=3)
    estado["marcada"].update({1: 3})
    estado["salva"].update({1})
    passos = [
        {"thought": "a 1 já está; ir à 2", "action": "click", "args": {"ref": _QUADRO + 2}},
        {"thought": "Q2", "action": "click", "args": {"ref": 10}},
        {"thought": "salvar", "action": "click", "args": {"ref": _RESPONDER}},
        {"thought": "Q3", "action": "click", "args": {"ref": 4}},
        {"thought": "salvar", "action": "click", "args": {"ref": _RESPONDER}},
        {"action": "done", "args": {"answer": "Respondi a 2 e a 3; a 1 já estava."}},
    ]
    driver = BrowserLocalDriver(act=act, llm=_FakeLLM(_FakeProvider(passos)), model="fake",
                                delivery_contract={"tipo": "acao"}, operation_id="autorizacao")
    result = await driver.run("responda as questões que faltam, sem finalizar")

    assert estado["salva"] == {1, 2, 3}
    entrega = result.delivery_result
    assert entrega["outcome"] == "complete" and not entrega["effect"]["ja_estava"]
    conclusao, relatorio = fallback(entrega)
    assert conclusao == ("**A página confirmou a ação: 3 de 3 respondidas. Marquei e enviei 2 (2–3). "
                         "Já estava marcada: 1.**")
    assert "Questão 1 ✓ respondida — já estava marcada" in relatorio
    assert "Questão 2 ✓ respondida — marquei" in relatorio


def test_placar_da_pagina_que_sobe_depois_do_envio_prova_a_ultima():
    # Na última questão nada avança; se o botão também seguir habilitado, o
    # placar que subiu é a única prova de que a página contou a resposta.
    p = Progresso()
    p.ver(_prova(3, marcada=None, salvas=2))
    p.marcou(f"Alternativa 2: {_ALTERNATIVAS[2]}")
    p.ver(_prova(3, marcada=2, salvas=2))
    p.clicou("Responder")
    p.ver(_prova(3, marcada=2, salvas=3))
    assert p.series["questao"].itens[3].respondida


def test_placar_que_nao_sobe_depois_do_envio_nao_prova():
    p = Progresso()
    p.ver(_prova(3, marcada=None, salvas=2))
    p.marcou(f"Alternativa 2: {_ALTERNATIVAS[2]}")
    p.ver(_prova(3, marcada=2, salvas=2))
    p.clicou("Responder")
    p.ver(_prova(3, marcada=2, salvas=2))
    assert not p.series["questao"].itens[3].respondida


# ── a continuação não pede preço de quem não tem preço ──────────────────────


@pytest.mark.parametrize("contrato, com_preco", [
    ({"tipo": "acao"}, False),
    ({"tipo": "ranqueada", "campos": ["nome", "preco", "link"]}, True),
    ({"tipo": "coleta", "campos": ["nome", "preco"]}, True),
    ({"tipo": "coleta", "campos": ["nome", "valor"]}, False),
    (None, False),
])
def test_aviso_de_ja_entregue_segue_o_contrato(contrato, com_preco):
    from uuid import uuid4

    from core.jobs.manager import _ja_entregue_pelo_navegador
    from db.models.agent_job import AgentJob

    job = AgentJob(user_id=uuid4(), session_id=uuid4(), kind="browser_local", title="t",
                   spec_json={"delivery_contract": contrato} if contrato else {}, status="completed")
    aviso = _ja_entregue_pelo_navegador(job)
    assert ("preço" in aviso) is com_preco
    assert "JÁ" in aviso and "sem repetir a lista" in aviso
    if contrato and contrato["tipo"] == "acao":
        assert "sem contradizer esse desfecho" in aviso


# ── o modelo vê o progresso e o livro fecha sem `done` (job eb2843da) ───────


class _Gravador(_FakeProvider):
    """Guarda o prompt de cada decisão."""

    def __init__(self, steps):
        super().__init__(steps)
        self.prompts: list[str] = []

    async def complete(self, **kwargs):
        self.prompts.append("\n".join(str(getattr(m, "content", "") or "") for m in kwargs.get("messages") or []))
        return await super().complete(**kwargs)


@pytest.mark.asyncio
async def test_tarefa_de_acao_mostra_o_progresso_e_o_livro_fecha_quando_a_serie_fecha():
    # Job eb2843da (Q1 e Q2 respondidas à mão, "responde só as que faltam"):
    # sem o progresso no prompt, o modelo foi e voltou entre a Q1 e a Q2; com
    # a Q10 salva, o livro seguiu pedindo `confirmacao` e ele gastou duas notas.
    act, estado, cliques = _vivo(total=3)
    estado["marcada"].update({1: 3})
    estado["salva"].update({1})
    passos = [
        {"thought": "ir à 2", "action": "click", "args": {"ref": _QUADRO + 2}},
        {"thought": "Q2", "action": "click", "args": {"ref": 10}},
        {"thought": "salvar", "action": "click", "args": {"ref": _RESPONDER}},
        {"thought": "Q3", "action": "click", "args": {"ref": 4}},
        {"thought": "salvar", "action": "click", "args": {"ref": _RESPONDER}},
        {"action": "done", "args": {"answer": "Respondi a 2 e a 3."}},
    ]
    gravador = _Gravador(passos)
    driver = BrowserLocalDriver(act=act, llm=_FakeLLM(gravador), model="fake",
                                delivery_contract={"tipo": "acao"}, operation_id="autorizacao")
    await driver.run("responda as que faltam, sem finalizar")

    primeiro, depois_do_envio, ultimo = gravador.prompts[0], gravador.prompts[3], gravador.prompts[-1]
    assert "SEU PROGRESSO" in primeiro and "Já estavam marcadas quando você chegou: 1" in primeiro
    assert "copie o preço" not in primeiro.lower() and "Tarefa de AÇÃO" in primeiro
    # Depois do "Responder" da Q2: a pendência aponta o placar, não `confirmacao`.
    assert "o placar da série está em" in depois_do_envio
    assert "registre como `confirmacao`" not in depois_do_envio
    # A série fechou no passo anterior: o livro já diz que o contrato está cumprido.
    assert "Contrato cumprido: encerre com done." in ultimo
    assert not [s for s in driver.steps if s.action == "note"], "nenhuma nota de confirmação"


def test_prova_pelo_progresso_cai_quando_a_serie_deixa_de_fechar():
    from .test_driver import _driver

    driver = _driver([], delivery_contract={"tipo": "acao"}, operation_id="autorizacao")
    driver.progresso.ver(_prova(1, marcada=3, salvas=3))
    driver._progresso_na_entrega()
    assert driver.delivery.ledger.effect.get("confirmed")
    # Trocou a alternativa sem "Responder": o 100% é da resposta antiga.
    driver.progresso.marcou(f"Alternativa 5: {_ALTERNATIVAS[5]}")
    driver.progresso.ver(_prova(1, marcada=5, salvas=3))
    driver._progresso_na_entrega()
    efeito = driver.delivery.ledger.effect
    assert not efeito.get("confirmed") and "fonte" not in efeito
    assert driver.delivery.ledger.effect_progress == {"respondidas": 2, "total": 3}


def test_pendencia_de_acao_sem_placar_continua_pedindo_confirmacao_depois_do_envio():
    from core.entrega.termino import render_gap

    com_placar = render_gap({"code": "effect_unconfirmed", "clicked": True,
                             "progresso": {"respondidas": 4, "total": 10}})
    assert "4 de 10" in com_placar and "`confirmacao`" in com_placar and "Não registre" in com_placar
    sem_placar = render_gap({"code": "effect_unconfirmed", "clicked": True})
    assert "registre como `confirmacao`" in sem_placar


# ── o freio de improdutividade conta o progresso (job fbfcbb26) ─────────────


@pytest.mark.asyncio
async def test_questionario_longo_sem_notas_nao_para_pelo_freio_de_improdutividade():
    # Job fbfcbb26: um `look` no começo pôs uma nota no caderno (o que liga o
    # freio), o "SEU PROGRESSO" diz para não anotar o placar, e o freio, que só
    # contava nota nova, parou o questionário na Q6 de 10 com 12 passos "sem
    # acrescentar nada" — 3 questões salvas e 3 conferidas nesses 12 passos.
    total = 9
    act, estado, cliques = _vivo(total=total)
    passos = [{"action": "note", "args": {"texto": "a prova abriu na Questão 1"}}]
    for _ in range(total):
        passos += [{"thought": "marcar", "action": "click", "args": {"ref": 6}},
                   {"thought": "salvar", "action": "click", "args": {"ref": _RESPONDER}}]
    passos.append({"action": "done", "args": {"answer": "Respondi as 9, sem finalizar."}})
    driver = BrowserLocalDriver(act=act, llm=_FakeLLM(_FakeProvider(passos)), model="fake",
                                delivery_contract={"tipo": "acao"}, operation_id="autorizacao",
                                max_steps=40)
    result = await driver.run("responda todas, sem finalizar")

    assert driver.notes, "o caderno tem nota: o freio está ligado"
    assert estado["salva"] == set(range(1, total + 1))
    assert result.status == "completed", result.summary[:300]
    assert result.delivery_result["outcome"] == "complete"


@pytest.mark.asyncio
async def test_rever_o_que_ja_viu_no_questionario_ainda_para_pelo_freio():
    """O progresso só conta como produção quando ANDA: depois de ver as 3
    questões, passos que não salvam nem mostram questão nova voltam a ser
    improdutivos. (O vai e volta por clique já é barrado antes, pela trava
    de clique repetido na mesma tela; aqui o freio é o que está sob teste.)"""
    from core.browser_local import driver as driver_mod

    act, estado, cliques = _vivo(total=3)
    estado["marcada"].update({1: 3, 2: 2})
    passos = [{"action": "note", "args": {"texto": "começo"}}]
    passos += [{"thought": f"ver a {n}", "action": "click", "args": {"ref": _QUADRO + n}}
               for n in (2, 3)]
    passos += [{"action": "scroll", "args": {"delta": 200 + i * 10}} for i in range(30)]
    driver = BrowserLocalDriver(act=act, llm=_FakeLLM(_FakeProvider(passos)), model="fake",
                                delivery_contract={"tipo": "acao"}, operation_id="autorizacao",
                                max_steps=60)
    result = await driver.run("responda as que faltam, sem finalizar")

    assert result.status == "failed"
    assert "sem acrescentar nada" in result.summary, result.summary[:300]
    assert driver._acting_steps <= 3 + driver_mod._SEM_GANHO_MAX + 1


@pytest.mark.asyncio
async def test_conferir_muitas_que_ja_estavam_marcadas_nao_para_pelo_freio():
    """Questionário longo com 11 de 15 já salvas e o placar parcial: passar
    pelas 11 antes do primeiro envio é descoberta (cada uma conta uma vez, com
    teto no total), não o giro que o freio pega."""
    total, prontas = 15, 11
    act, estado, cliques = _vivo(total=total)
    estado["marcada"].update({n: 3 for n in range(1, prontas + 1)})
    estado["salva"].update(range(1, prontas + 1))
    passos = [{"action": "note", "args": {"texto": "a prova abriu na Questão 1"}}]
    passos += [{"thought": f"conferir a {n}", "action": "click", "args": {"ref": _QUADRO + n}}
               for n in range(2, prontas + 2)]
    for _ in range(prontas + 1, total + 1):
        passos += [{"thought": "marcar", "action": "click", "args": {"ref": 6}},
                   {"thought": "salvar", "action": "click", "args": {"ref": _RESPONDER}}]
    passos.append({"action": "done", "args": {"answer": "Respondi as 4 que faltavam, sem finalizar."}})
    driver = BrowserLocalDriver(act=act, llm=_FakeLLM(_FakeProvider(passos)), model="fake",
                                delivery_contract={"tipo": "acao"}, operation_id="autorizacao",
                                max_steps=60)
    result = await driver.run("responda as que faltam, sem finalizar")

    assert estado["salva"] == set(range(1, total + 1)), result.summary[:300]
    assert "sem acrescentar nada" not in result.summary
    assert result.status == "completed", result.summary[:300]
