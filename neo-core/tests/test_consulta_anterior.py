from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from core.cognitive.read_tools import CognitiveReadExecutor
from core.email_watch.reference import same_email_series
from core.memory import acompanhamento, consulta_anterior
from core.memory.consulta_anterior import resolver_consulta
from shared import ToolCall
from shared.ajustes import IndiceDeContexto


BASE = datetime(2026, 12, 16, 1, 22)
MAILBOX = "neo@example.test"
QUEM = "GitHub <notifications@example.test>"
LISTA = "<clancy.example.test>"
PEDIDO = "A última que olhamos antes foi qual?"


def _email(versao, *, sender=QUEM, lista=LISTA):
    return {"mailbox": MAILBOX, "uid": str(versao), "sender": sender,
            "subject": f"[Clancy] Release v1.9.{versao}", "headers": {"list-id": lista}}


def _leitura(versao, *, legado=False):
    ref = _email(versao)
    step = {"tool": "email_message", "ok": True, "id": ref["uid"], "caixa": MAILBOX,
            "de": ref["sender"], "assunto": ref["subject"]}
    if not legado:
        step["email_reference"] = ref
    return {"tool_trace": [step]}


def _msg(role, content, at, meta=None):
    return {"id": uuid4(), "role": role, "content": content, "created_at": at,
            "msg_metadata": meta or {}, "service": "neo-desktop-tauri"}


@pytest.fixture
def chat():
    mais_cedo = BASE - timedelta(minutes=1)
    pedido_base = _msg("user", "Parece que teve novidades do Clancy", mais_cedo)
    ancora = _msg("assistant", "Conferimos o e-mail e vimos o Clancy v1.9.2.", BASE, _leitura(2, legado=True))
    reconsulta = _msg("user", "Olha de novo", BASE + timedelta(days=2))
    recente = _msg("assistant", "O Clancy chegou à v1.9.8.", reconsulta["created_at"] + timedelta(minutes=1), _leitura(8))
    qual = _msg("user", PEDIDO, recente["created_at"] + timedelta(minutes=1))
    errado = _msg("assistant", "A última que vimos foi a v1.9.7.", qual["created_at"] + timedelta(seconds=2))
    certeza = _msg("user", "tem certeza?", errado["created_at"] + timedelta(seconds=1))
    linhas = (pedido_base, ancora, reconsulta, recente, qual, errado, certeza)
    dono, sessao = uuid4(), uuid4()

    async def select(sql, params):
        assert params["dono"] == dono and params["sessao"] == sessao
        assert "cm.created_at < atual.created_at" in str(sql)
        atual = next(m for m in linhas if params["turno"] == m["id"])
        corte = atual["created_at"]
        return SimpleNamespace(mappings=lambda: SimpleNamespace(all=lambda: [
            {**m, "corte": corte} for m in reversed(linhas) if m["created_at"] < corte
        ] or [{"id": None, "msg_metadata": None, "corte": corte}]))

    session = MagicMock()
    session.__aenter__ = AsyncMock(return_value=SimpleNamespace(execute=select))
    session.__aexit__ = AsyncMock()
    db = SimpleNamespace(get_session=MagicMock(return_value=session))
    return SimpleNamespace(db=db, dono=dono, sessao=sessao, inicio=pedido_base, ancora=ancora, reconsulta=reconsulta,
                           recente=recente, qual=qual, errado=errado, certeza=certeza)


async def _resolver(chat, msg, *, cfg=None, proposta=None, keywords=None):
    return await resolver_consulta(chat.db, chat.dono, chat.sessao, msg["id"], msg["content"],
                                   cfg or IndiceDeContexto(), proposta=proposta, keywords=keywords)


@pytest.mark.asyncio
@pytest.mark.parametrize("turno", ["reconsulta", "qual", "certeza"])
async def test_tres_turnos_recuperam_a_mesma_ancora_e_avisos_das_duas_sessoes(chat, monkeypatch, turno):
    msg = getattr(chat, turno)
    consulta = await _resolver(chat, msg)
    assert consulta.ancora.id == chat.ancora["id"]
    assert consulta.limite == chat.reconsulta["created_at"]
    if turno != "reconsulta":
        assert consulta.referencia == chat.recente["id"]
    if turno == "certeza":
        assert consulta.pergunta == PEDIDO

    at = msg["created_at"]
    # A origem antiga vem do texto_literal; a lista vem de cabeçalhos conferidos na caixa.
    flags = [(3, True), (4, True), (5, True), (6, False), (7, False), (8, False)]
    avisos = [acompanhamento.Aviso(uuid4(), BASE + timedelta(hours=i),
                                   {k: v for k, v in _email(i).items() if k != "headers" or not legado},
                                   ("geral",), legado) for i, legado in flags]
    avisos += [
        acompanhamento.Aviso(uuid4(), BASE + timedelta(hours=9), _email(9, sender="outro@example.test"), ("geral",), False),
        acompanhamento.Aviso(uuid4(), BASE + timedelta(hours=10), _email(10, lista="<outra.example.test>"), ("geral",), False),
    ]
    publicados = AsyncMock(return_value=avisos)
    monkeypatch.setattr(acompanhamento, "_publicados", publicados)
    monkeypatch.setattr(acompanhamento, "_cabecalhos", AsyncMock(return_value=(_email(2), {
        acompanhamento.subject_key(_email(i)): [{**_email(i), "received_at": BASE + timedelta(hours=i-1)}]
        for i in (3, 4, 5)
    })))
    await acompanhamento.montar_acompanhamento(chat.db, chat.dono, consulta, IndiceDeContexto(), agora=at)
    assert publicados.await_args.args[2:6] == (chat.sessao, BASE, at, MAILBOX)
    prompt = consulta.prompt()
    visto, fora = prompt.split("## Desde então, fora desta conversa")
    assert "Visto nesta conversa" in visto and "Clancy v1.9.2" in visto and "v1.9.7" not in visto
    assert prompt.count("publicado no #geral") == (7 if turno == "certeza" else 6)
    assert consulta.avisos == [a.id for a in avisos[:6]]
    assert "v1.9.9" not in fora and "v1.9.10" not in fora
    assert "Sem essa fonte" in fora
    assert "publicado no #geral — v1.9.3, v1.9.4, v1.9.5, v1.9.6, v1.9.7, v1.9.8." in consulta.resumo_acompanhamento
    if turno == "reconsulta":
        assert "Confira o estado atual em fonte externa agora" in visto
        assert consulta.resposta_historica_da_versao() == ""
    else:
        assert consulta.resposta_historica_da_versao().startswith("A versão que vimos juntos foi a **v1.9.2**.")
    if turno == "certeza":
        assert f"versão contestada aparece no aviso {avisos[4].id}" in fora
        assert "A v1.9.7 aparece em um aviso" in consulta.resposta_historica_da_versao()


@pytest.mark.asyncio
async def test_aviso_so_entra_com_lista_ou_thread_confirmada_e_respeita_o_limite(chat, monkeypatch):
    consulta = await _resolver(chat, chat.qual)
    at = chat.qual["created_at"]
    conhecidos = [_email(i) for i in range(3, 9)]
    candidatos = [acompanhamento.Aviso(uuid4(), BASE + timedelta(hours=i), ref, ("geral",), False)
                  for i, ref in enumerate(conhecidos, 1)]
    legado = acompanhamento.Aviso(uuid4(), BASE + timedelta(hours=7), {"sender": QUEM, "subject": "Clancy X"},
                                    ("geral",), True)
    monkeypatch.setattr(acompanhamento, "_publicados", AsyncMock(return_value=[legado]))
    await acompanhamento.montar_acompanhamento(chat.db, chat.dono, consulta, IndiceDeContexto(), agora=at)
    assert consulta.avisos == [] and "Desde então" not in consulta.prompt()
    assert consulta.resumo_acompanhamento == ""
    monkeypatch.setattr(acompanhamento, "_publicados", AsyncMock(return_value=candidatos))
    monkeypatch.setattr(acompanhamento, "_cabecalhos", AsyncMock(return_value=(_email(2), {})))
    cfg = IndiceDeContexto(recall_acompanhamento_itens=2)
    await acompanhamento.montar_acompanhamento(chat.db, chat.dono, consulta, cfg, agora=at)
    assert "4 item(ns) confirmado(s) ficaram de fora" in consulta.acompanhamento
    assert consulta.avisos == [a.id for a in candidatos[-2:]]
    assert "v1.9.7, v1.9.8." in consulta.resumo_acompanhamento
    assert "v1.9.6" not in consulta.resumo_acompanhamento
    assert "4 item(ns) confirmado(s) ficaram de fora" in consulta.resumo_acompanhamento

    consulta = await _resolver(chat, chat.qual)
    cfg = IndiceDeContexto(recall_acompanhamento_dias=1)
    await acompanhamento.montar_acompanhamento(chat.db, chat.dono, consulta, cfg, agora=at)
    assert "6 item(ns) confirmado(s) ficaram de fora pelo limite de data" in consulta.acompanhamento
    assert consulta.avisos == []


@pytest.mark.asyncio
async def test_candidato_do_modelo_precisa_de_id_da_sessao_trecho_e_ordem(chat):
    for id_, trecho in [(uuid4(), "Clancy v1.9.2"), (chat.ancora["id"], "não está lá"),
                        (chat.recente["id"], "Clancy chegou à v1.9.8")]:
        proposta = {"modo": "anterior", "ancora_id": str(id_), "ancora_trecho": trecho}
        consulta = await _resolver(chat, chat.qual, proposta=proposta)
        assert consulta.ancora.id == chat.ancora["id"]
        assert consulta.trecho == chat.ancora["content"]
    proposta = {"modo": "anterior", "ancora_id": str(chat.ancora["id"]), "ancora_trecho": "vimos o Clancy v1.9.2"}
    consulta = await _resolver(chat, chat.qual, proposta=proposta)
    assert consulta.trecho == proposta["ancora_trecho"]


@pytest.mark.asyncio
async def test_versao_cortada_na_janela_e_recuperada_do_registro_original(chat):
    chat.ancora["content"] = ("Contexto longo da consulta. " * 100) + "\nConferimos o Clancy v1.9.2."
    consulta = await _resolver(chat, chat.qual, cfg=IndiceDeContexto(recall_consulta_trecho_chars=220))
    assert consulta.ancora.id == chat.ancora["id"]
    assert consulta.trecho == "Conferimos o Clancy v1.9.2."


@pytest.mark.asyncio
async def test_resposta_da_versao_preserva_pergunta_sobre_outro_detalhe_da_consulta(chat):
    pergunta = {**chat.qual, "content": "Qual mudança na GPU vimos antes?"}
    consulta = await _resolver(chat, pergunta)
    assert consulta.resposta_historica_da_versao() == ""


@pytest.mark.asyncio
async def test_reconsulta_sem_ancora_pede_apenas_o_estado_atual(chat):
    turno = {**chat.inicio, "content": "Olha de novo"}
    consulta = await _resolver(chat, turno)
    assert consulta.modo == "atualizar" and consulta.ancora is None
    assert "Sem âncora, descreva o que confirmou sobre o estado atual" in consulta.prompt()
    assert "Desde então" not in consulta.prompt()


@pytest.mark.asyncio
async def test_reconsulta_preserva_ancora_com_recall_e_leitura_de_email_no_mesmo_turno(chat):
    passos = chat.ancora["msg_metadata"]["tool_trace"]
    passos.insert(0, {"tool": "conversation_recall", "ok": True})
    consulta = await _resolver(chat, chat.reconsulta)
    assert consulta.ancora.id == chat.ancora["id"]
    assert consulta.email["uid"] == "2"

    passos.pop()
    assert await _resolver(chat, chat.reconsulta) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("fonte, coincide", [("pagina", True), ("outra_pagina", False),
                                             ("acerto_citado", True), ("acerto_sem_citacao", False)])
async def test_conferencia_so_na_web_relaciona_consultas_pela_fonte_registrada(chat, fonte, coincide):
    def leitura_web(projeto):
        resumo = str({"title": "Releases", "text": f'<web_content url="https://forge.test/{projeto}/releases">\n'})
        return {"tool": "web_fetch", "ok": True, "summary": resumo}

    chat.ancora["msg_metadata"]["tool_trace"].append(leitura_web("clancy"))
    if fonte.startswith("acerto_"):
        url = "https://forge.test/clancy/releases"
        chat.recente["msg_metadata"]["tool_trace"] = [{"tool": "web_search", "ok": True,
                                                       "summary": str({"results": [{"url": url}]})}]
        if fonte == "acerto_citado":
            chat.recente["content"] += f" [Fonte]({url})."
    else:
        chat.recente["msg_metadata"]["tool_trace"] = [leitura_web("clancy" if coincide else "outro-projeto")]
    for turno in (chat.qual, chat.certeza):
        consulta = await _resolver(chat, turno)
        assert consulta.referencia == chat.recente["id"]
        assert consulta.limite == chat.reconsulta["created_at"]
        if coincide:
            assert consulta.ancora.id == chat.ancora["id"]
            assert consulta.email["uid"] == "2"
        else:
            assert consulta.ancora is None


@pytest.mark.asyncio
async def test_contestacao_revalida_ancora_e_conferencia_sem_depender_de_novas_palavras_chave(chat):
    chat.recente["msg_metadata"]["tool_trace"] = [{"tool": "web_fetch", "ok": True}]
    original = await _resolver(chat, chat.qual, keywords=["Clancy"])
    assert original.ancora.id == chat.ancora["id"]
    memoria = original.memoria_da_pergunta()
    chat.errado["msg_metadata"] = {"consulta_anterior": memoria}

    consulta = await _resolver(chat, chat.certeza, keywords=["outro assunto"])
    assert consulta.ancora == original.ancora and consulta.referencia == original.referencia
    assert consulta.limite == original.limite and consulta.email == original.email

    memoria["resolvida"]["ancora_id"] = str(chat.recente["id"])
    consulta = await _resolver(chat, chat.certeza)
    assert consulta.ancora is None  # A conferência está depois do corte da pergunta.


def test_thread_e_identificada_pelos_cabecalhos_e_respeita_lista_divergente():
    ancora = {**_email(2), "headers": {"message-id": "<release@example.test>"}}
    resposta = {**_email(3), "headers": {"in-reply-to": "<release@example.test>"}}
    assert same_email_series(ancora, resposta)
    ancora["headers"]["list-id"] = LISTA
    resposta["headers"]["list-id"] = "<outra.example.test>"
    assert not same_email_series(ancora, resposta)


@pytest.mark.asyncio
async def test_busca_pedida_pelo_modelo_fica_na_sessao_mas_pedido_sobre_vigia_usa_arquivo(chat):
    consulta = await _resolver(chat, chat.qual)
    executor = CognitiveReadExecutor(global_executor=None, db=chat.db, pks_service=None, user_id=chat.dono,
                                    session_id=chat.sessao, consulta_anterior=consulta)
    executor._recall.execute = AsyncMock()
    chamada = ToolCall(id="1", name="conversation_recall", arguments={"query": "Clancy release v1.9.7"})
    resultado = await executor.execute_tool_call(chamada)
    assert resultado.result["trilho"] == "sessao_atual"
    executor._recall.execute.assert_not_awaited()

    pergunta_vigia = {**chat.qual, "content": "Qual release o Vigia avisou antes da v1.9.8?"}
    assert await _resolver(chat, pergunta_vigia) is None
    executor = CognitiveReadExecutor(global_executor=None, db=chat.db, pks_service=None, user_id=chat.dono,
                                    session_id=chat.sessao)
    executor._recall.execute = AsyncMock(return_value={"trilho": "fts"})
    assert (await executor.execute_tool_call(chamada)).result["trilho"] == "fts"
    executor._recall.execute.assert_awaited_once()
