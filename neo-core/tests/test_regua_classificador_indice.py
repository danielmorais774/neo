import runpy
from pathlib import Path

comparar = runpy.run_path(str(Path(__file__).parents[1] / "scripts/regua_classificador_indice.py"))["comparar"]

_REGUA = {
    "reais": [{"id": "fotos", "sessao_prefixo": "a59331a5", "passado": "atual"}],
    "soltas": [{"id": "ruido", "passado": "atual"}, {"id": "antigo", "passado": "outra"},
               {"id": "conta", "passado": "nenhuma"}],
}


def _item(caso, tool=None, passado=None, onde="nenhum"):
    return {"id": caso, "intent": "direct_response", "tool_name": tool, "tipo_tarefa": "simples",
            "needs_plan": False, "onde": onde, "pede_arquivo": False, "passado": passado,
            "latencia_ms": 1.0, "bytes_saida": 1}


def _rodada(**trocas):
    padrao = {"fotos": "atual", "ruido": "atual", "antigo": "outra", "conta": "nenhuma"}
    return [trocas.get(c, _item(c, passado=p)) for c, p in padrao.items()]


def test_oscilacao_da_base_nao_conta_contra_o_candidato():
    base = [_rodada(), _rodada(ruido=_item("ruido", onde="maquina"))]
    candidato = [_rodada(), _rodada()]
    placar = comparar(_REGUA, base, candidato)
    assert placar["oscilacao_rota_atual"] == 1
    assert placar["desvio_pareado_por_rodada"] == [0, 1]
    assert placar["desvio_rota_candidato_por_rodada"] == [0, 0]
    assert placar["passou"]


def test_busca_de_memoria_em_pedido_de_outra_conversa_fica_a_parte():
    base = [_rodada(), _rodada(ruido=_item("ruido", onde="maquina"))]
    memoria = _item("antigo", tool="search_pks", passado="outra")
    fora = _item("conta", tool="pks_reveal", passado="nenhuma")
    placar = comparar(_REGUA, base, [_rodada(antigo=memoria), _rodada(antigo=memoria, conta=fora)])
    assert placar["para_memoria_ids_por_rodada"] == [["antigo"], ["antigo"]]
    assert placar["desvio_ids_por_rodada"] == [[], ["conta"]]
    assert placar["passou"]


def test_campos_com_hash_tambem_reconhecem_busca_de_memoria():
    modulo = runpy.run_path(str(Path(__file__).parents[1] / "scripts/regua_classificador_indice.py"))
    base = [_rodada(), _rodada()]
    memoria = _item("antigo", tool=modulo["_hash"]("search_pks"), passado="outra")
    placar = comparar(_REGUA, base, [_rodada(antigo=memoria), _rodada()])
    assert placar["para_memoria_por_rodada"] == [1, 0]
    assert placar["desvio_rota_candidato_por_rodada"] == [0, 0]


def test_busca_de_memoria_em_pedido_da_conversa_atual_conta_como_desvio():
    base = [_rodada(), _rodada()]
    errado = _item("ruido", tool="search_pks", passado="atual")
    placar = comparar(_REGUA, base, [_rodada(ruido=errado), _rodada()])
    assert placar["desvio_ids_por_rodada"] == [["ruido"], []]
    assert not placar["passou"]
