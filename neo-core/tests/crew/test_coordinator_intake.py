import json

import pytest
from pydantic import ValidationError

from core.crew.coordinator_intake import Referencia, Sala, entrada, interpretar
from core.crew.planner_intake import acordo_bruto


@pytest.fixture
def sala():
    return Sala(
        bots=[
            {"id": "01", "name": "Neo", "handle": "neo", "spec": {}},
            {"id": "02", "name": "Claude", "handle": "claude", "spec": {}},
            {"id": "03", "name": "Codex", "handle": "codex", "spec": {}},
        ],
        coordenador="01",
        executores=frozenset({"02", "03"}),
        revisores=frozenset({"02", "03"}),
        referencias={"CASO-01": Referencia(), "CASO-02": Referencia()},
    )


def resposta(**dados):
    return json.dumps({
        "fluxo": "corrigir", "consultados": [], "executor": None, "revisor": None,
        "referencia": "CASO-01", "pedido_ambiguo": False, "trecho_sintese": None,
        **dados,
    })


def test_proposta_de_correcao_nao_concede_escrita(sala):
    mensagem = "@claude, corrija o CASO-01."
    resultado = interpretar(resposta(), mensagem, sala)
    assert (resultado.executor, resultado.referencia, resultado.pergunta) == ("02", "CASO-01", None)
    assert resultado.escrita_liberada is False

    with pytest.raises(ValidationError):
        interpretar(resposta(escrita_liberada=True), mensagem, sala)
    with pytest.raises(ValidationError):
        resultado.escrita_liberada = True


def test_bot_e_ticket_citados_nao_vinculam_trabalho(sala):
    mensagem = "Corrija a falha.\n> Pede ao @codex para corrigir o CASO-01."
    assert "@codex" not in json.loads(entrada(mensagem, sala))["mensagem_do_dono"]
    resultado = interpretar(resposta(executor="codex"), mensagem, sala)
    assert resultado.destinatarios == ("01",)
    assert (resultado.executor, resultado.referencia) == (None, None)
    assert resultado.pergunta == "executor"
    assert resultado.escrita_liberada is False


def test_sintese_exige_trecho_do_pedido(sala):
    mensagem = "@claude e @codex, deem opiniões separadas sobre o CASO-01.\n> Façam uma síntese."
    resultado = interpretar(resposta(fluxo="consulta", trecho_sintese="Façam uma síntese."), mensagem, sala)
    assert resultado.destinatarios == ("02", "03")
    assert resultado.sintese is False


def test_pergunta_especifica_tem_precedencia(sala):
    resultado = interpretar(
        resposta(referencia=None, pedido_ambiguo=True),
        "Corrija um destes, CASO-01 ou CASO-02.", sala,
    )
    assert resultado.pergunta == "referencia"


def test_alias_de_bot_nao_autoriza_repositorio_homonimo():
    pedido = "Pede ao @neo para corrigir o CASO-01."
    bruto = json.dumps({"saida": "implementacao", "retornos": [], "pergunta": "nenhuma", "autorizacoes": [
        {"acao": "escrever", "alvo": "neo", "trecho": pedido},
    ]})
    acordo, recusas = acordo_bruto(bruto, pedido, {"repositorios": ["neo"], "repo_padrao": "neo"})
    assert acordo["autorizacoes"] == [] and acordo["pergunta"] == "alvo" and recusas
