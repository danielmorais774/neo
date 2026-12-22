"""Régua de aceitação opt-in. Rodar com pytest apontando para este arquivo."""
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from uuid import UUID

import pytest

from core.channels import judge, store
from core.channels.router import BlockView, Evidence, Settings, route

NOW = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)
CARTAZ = UUID(int=1)
VIAGEM = UUID(int=2)
RS = Settings.from_ajustes()


def bloco(sid, titulo, minutos, fala, *, usuario=True):
    quando = NOW - timedelta(minutes=minutos)
    return BlockView(sid, "geral", None, titulo, (), quando,
                     quando - timedelta(seconds=1) if usuario else None, fala, quando)


@pytest.mark.parametrize("texto, pergunta, palavra_antiga, escolha, esperado", [
    pytest.param("sim", True, None, None, CARTAZ, id="resposta-afirmativa"),
    pytest.param("liga o ar", True, None, None, None, id="pedido-novo-apos-pergunta"),
    pytest.param("e o segundo?", False, None, None, CARTAZ, id="elipse-no-foco"),
    pytest.param("refaz aquela segunda opção usando cores mais claras", False, None, None,
                 CARTAZ, id="continuacao-longa"),
    pytest.param("coloca a mala na segunda versão", False, "mala", None, CARTAZ,
                 id="palavra-antiga-contra-edicao-atual"),
    pytest.param("quanto custou a passagem?", False, "passagem", None, VIAGEM,
                 id="retomada-do-bloco-antigo"),
    pytest.param("quanto custou a passagem?", False, "passagem", "new", None,
                 id="escolha-explicita-novo"),
    pytest.param("e o segundo?", False, None, VIAGEM, VIAGEM, id="escolha-explicita-antigo"),
])
def test_destino_do_codigo(texto, pergunta, palavra_antiga, escolha, esperado):
    atual = bloco(CARTAZ, "Cartaz", 1, "Quer ver as duas versões?" if pergunta
                  else "Fiz duas versões do cartaz. A segunda tem uma mochila azul.")
    antigo = bloco(VIAGEM, "Viagem", 60, "A passagem inclui uma mala.")
    # Snapshot sintético do retorno de route_evidence (peso IDF alto em um corpo antigo).
    evidencia = Evidence({palavra_antiga: 4.0}, body={VIAGEM: frozenset([palavra_antiga])}
                         ) if palavra_antiga else Evidence({})
    r = route(texto, "geral", "general", [antigo, atual], NOW, pick=escolha,
              settings=RS, evidence=evidencia)
    assert (r.session_id, r.bridge_to) == (esperado, None), (r.rule, r.why)


@pytest.mark.asyncio
@pytest.mark.parametrize("mudou", [False, True], ids=["contexto-identico", "nova-resposta"])
async def test_previa_e_envio(monkeypatch, mudou):
    monkeypatch.setattr(judge, "_verdicts", {})
    a = bloco(CARTAZ, "Cartaz", 5, "Aqui estão duas versões.")
    b = bloco(VIAGEM, "Viagem", 20, "Vou preparar duas opções.")
    texto = "desenvolve melhor aquela segunda opção que você acabou de mencionar"

    async def mensagens(db, ids, *, per_block):
        return {x.session_id: [dict(role="assistant", content=x.last_neo_text,
                                    created_at=x.last_neo_at)] for x in blocos if x.session_id in ids}

    async def juiz(system, user, max_tokens, temperature):
        # A lista real do juiz põe o bloco de atividade mais recente na letra A.
        return '{"continua":true}' if system == judge.CONFIRM_SYSTEM else '{"bloco":"A","certeza":"alta"}'

    monkeypatch.setattr(store, "block_messages", mensagens)
    blocos = [a, b]

    def contexto():
        return dict(user_id="teste", text=texto, channel="geral", blocks=blocos, evidence=None,
                    route=route(texto, "geral", "general", blocos, NOW, settings=RS), now=NOW,
                    rs=RS, s=judge.JudgeSettings(mode="on"))

    previa, _ = await judge.preview(None, juiz, ask=True, **contexto())
    assert previa.session_id == CARTAZ
    if mudou:
        blocos[1] = replace(b, last_activity_at=NOW, last_neo_at=NOW,
                            last_neo_text="Aqui estão os dois roteiros de viagem.")
    destino, voto = await judge.decide(None, juiz, **contexto())
    assert destino.session_id == (VIAGEM if mudou else CARTAZ), voto
    assert bool(voto.get("cached")) == (not mudou)
