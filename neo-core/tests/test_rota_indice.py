from datetime import datetime

import pytest

from core.memory.rota_indice import fundir_por_mensagem, proximo_anel, rota_indice


def rota(dados, *, n3=False, original="Qual era o código BX-91 da válvula?", chat_vazio=False):
    return rota_indice(
        original, dados, fuso="America/Fortaleza", n3_habilitado=n3, max_variantes=2,
        chat_vazio=chat_vazio,
    )


@pytest.mark.parametrize("dados", [
    {},
    {"nivel": "N4", "passado": "outra", "fontes": ["conversas"]},
    {"nivel": "N0", "passado": "nenhuma"},
    {"nivel": "N2", "passado": "nenhuma", "fontes": ["conversas"]},
    {"nivel": "N1", "passado": "atual", "fontes": []},
    {"nivel": "N2", "passado": "outra", "fontes": ["conversas"], "recorte": "periodo"},
])
def test_rotulo_ausente_invalido_ou_sem_busca(dados):
    assert rota(dados) is None
    assert rota(dados, chat_vazio=True) is None


@pytest.mark.parametrize("passado, fontes, esperado", [
    ("outra", ["conversas"], ("conversas",)),
    # O prompt manda listas vazias no N0: a fonte vazia vira conversas.
    ("outra", [], ("conversas",)),
    ("atual", [], ("conversas",)),
    ("outra", ["arquivos"], ("arquivos",)),
])
def test_n0_com_passado_vira_a_busca_minima(passado, fontes, esperado):
    """"Você lembra qual foi o último mix?" saiu N0 com outra: vale o passado."""
    decisao = rota({"nivel": "N0", "passado": passado, "fontes": fontes, "consulta": "Não usar",
                    "recorte": "ultimo"})
    assert decisao.consultas == ("Qual era o código BX-91 da válvula?",)
    assert decisao.fontes == esperado
    assert decisao.pode_ampliar is (passado == "outra")
    assert decisao.mais_recente is False
    assert decisao.correcoes == ("n0_com_passado",)


def test_atual_em_chat_vazio_procura_nas_outras_conversas():
    """"De onde você pegou o escudo da Espanha?" num chat novo: só pode estar em outra."""
    dados = {"nivel": "N1", "passado": "atual", "fontes": ["conversas", "arquivos"]}
    com_historico = rota(dados)
    assert com_historico.pode_ampliar is False and com_historico.correcoes == ()
    vazio = rota(dados, chat_vazio=True)
    assert vazio.anel_inicial == "atual" and vazio.pode_ampliar is True
    assert vazio.correcoes == ("atual_em_chat_vazio",)
    assert proximo_anel(vazio, tem_evidencia=False, faltam_termos=False) == "outras"


def test_chat_vazio_nao_amplia_pedido_sem_conversas_nem_sem_passado():
    so_arquivo = rota({"nivel": "N1", "passado": "atual", "fontes": ["arquivos"]}, chat_vazio=True)
    assert so_arquivo.pode_ampliar is False and so_arquivo.correcoes == ()
    assert rota({"nivel": "N0", "passado": "nenhuma"}, chat_vazio=True) is None


def test_atual_jamais_sai_da_conversa_ainda_que_o_pedido_diga_anterior():
    decisao = rota(
        {"nivel": "N2", "passado": "atual", "consulta": "Tabela das fotos", "fontes": ["arquivos"]},
        original="Completa a tabela que comecei na conversa anterior",
    )
    assert decisao.anel_inicial == "atual"
    assert proximo_anel(decisao, tem_evidencia=False, faltam_termos=True) is None
    assert decisao.fontes == ("arquivos",)


def test_referencia_a_outra_so_amplia_apos_procurar_na_atual():
    decisao = rota({
        "nivel": "N1", "passado": "outra", "consulta": "Não usar reescrita no N1",
        "termos_exatos": ["BX-91", "BX-91"], "fontes": ["conversas"],
    })
    assert decisao.anel_inicial == "atual"
    assert decisao.consultas == ("Qual era o código BX-91 da válvula?",)
    assert decisao.termos_exatos == ("BX-91",)
    assert proximo_anel(decisao, tem_evidencia=True, faltam_termos=False) is None
    assert proximo_anel(decisao, tem_evidencia=True, faltam_termos=True) == "outras"
    assert proximo_anel(decisao, tem_evidencia=False, faltam_termos=False) == "outras"


def test_recorte_de_dia_local_inclui_o_dia_todo_e_ignora_variantes_no_n2():
    decisao = rota({
        "nivel": "N2", "passado": "outra", "consulta": "Reunião da válvula BX-91",
        "variantes": ["variante"], "fontes": ["conversas"], "recorte": "periodo",
        "inicio": "2026-12-03", "fim": "2026-12-04",
    })
    assert decisao.inicio_utc == datetime(2026, 12, 3, 3)
    assert decisao.fim_utc == datetime(2026, 12, 5, 3)
    assert decisao.consultas == ("Qual era o código BX-91 da válvula?", "Reunião da válvula BX-91")


def test_n3_preserva_original_e_ativa_variantes_apenas_quando_aprovadas():
    dados = {
        "nivel": "N3", "passado": "outra", "consulta": "Reescrita",
        "variantes": ["Primeira", "Primeira", "Segunda", "Terceira"],
        "fontes": ["conversas", "PKS"], "recorte": "ultimo",
    }
    assert rota(dados).consultas == ("Qual era o código BX-91 da válvula?", "Reescrita")
    habilitada = rota(dados, n3=True)
    assert habilitada.consultas[-2:] == ("Primeira", "Segunda")
    assert habilitada.mais_recente is True


def test_rrf_nao_premia_repeticao_dentro_da_mesma_lista():
    a = {"mensagem_id": "a", "trecho": "Melhor de a"}
    a_repetido = {"mensagem_id": "a", "trecho": "Trecho repetido de a"}
    b = {"mensagem_id": "b", "trecho": "Melhor de b"}
    c = {"mensagem_id": "c", "trecho": "Melhor de c"}
    resultado = fundir_por_mensagem([[a, a_repetido, b], [b, c]], k=60)
    assert resultado == [b, a, c]
