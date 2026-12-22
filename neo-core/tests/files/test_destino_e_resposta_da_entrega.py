"""Destino da gravação e resposta final da entrega (fai_20261206_s4ui, E2E da F1).

1. "salva ... na pasta neo-teste-f1 da minha area de trabalho" saiu do classificador
   com ``destination="/Users/<eu>/neo-teste-f1"``: o modelo montou o caminho e largou a
   área de trabalho. Agora o destino aceita ``atalho/subpasta`` e a guarda confere o
   destino contra as pastas que o pedido cita pelo nome.
2. Dois anexos gravados no Mac e a resposta final citou só o último. Agora o código
   acrescenta, com o recibo, o que a resposta não citou.
"""

from __future__ import annotations

import pytest

import modules.desktop.ai_service as ai
from modules.desktop.ai_service import (
    _destino_com_atalho,
    _destino_fora_da_pasta_citada,
    _entregas_nao_citadas,
    _fecho_da_entrega_valido,
    _linha_das_entregas,
    _recusa_de_destino,
)

MD = {
    "home_dir": "/Users/d",
    "desktop_dir": "/Users/d/Desktop",
    "downloads_dir": "/Users/d/Downloads",
    "documents_dir": "/Users/d/Documents",
}
PEDIDO_E2E = "salva a fatura do banco bv que veio no anexo do email na pasta neo-teste-f1 da minha area de trabalho"


def _desligar(monkeypatch, chave: str) -> None:
    real = ai.ajustes()
    falso = real.model_copy(update={"cerebro": real.cerebro.model_copy(update={chave: False})})
    monkeypatch.setattr(ai, "ajustes", lambda: falso)


# ── atalho/subpasta ─────────────────────────────────────────────────────────


@pytest.mark.parametrize("escrito, esperado", [
    ("desktop/neo-teste-f1", "/Users/d/Desktop/neo-teste-f1"),
    ("Área de trabalho/a/b/", "/Users/d/Desktop/a/b"),
    ("downloads/notas", "/Users/d/Downloads/notas"),
    ("documentos/x/rel.md", "/Users/d/Documents/x/rel.md"),
    ("desktop", "desktop"),             # atalho puro: o cliente resolve
    ("~/Projetos/x", "~/Projetos/x"),   # o cliente expande o ~
    ("/Users/d/Desktop/x", "/Users/d/Desktop/x"),
    ("projetos/x", "projetos/x"),       # não é atalho: fica como veio
])
def test_atalho_com_subpasta_vira_caminho_absoluto(escrito, esperado):
    assert _destino_com_atalho(escrito, MD) == esperado


def test_atalho_sem_a_pasta_no_metadata_fica_como_veio():
    assert _destino_com_atalho("desktop/x", {}) == "desktop/x"


# ── guarda: destino fora da pasta citada ────────────────────────────────────


def test_caso_do_e2e_pasta_da_area_de_trabalho_virou_pasta_do_home():
    fora = _destino_fora_da_pasta_citada(PEDIDO_E2E, "/Users/d/neo-teste-f1", MD)
    assert fora == {
        "rotulo": "área de trabalho", "pasta": "/Users/d/Desktop",
        "destino": "/Users/d/neo-teste-f1", "sugestao": "desktop/neo-teste-f1",
    }


def test_destino_em_outra_pasta_conhecida_sugere_o_mesmo_relativo_na_citada():
    fora = _destino_fora_da_pasta_citada("põe na pasta notas do desktop", "/Users/d/Downloads/notas", MD)
    assert fora and fora["sugestao"] == "desktop/notas"


@pytest.mark.parametrize("pedido, destino", [
    (PEDIDO_E2E, "/Users/d/Desktop/neo-teste-f1"),                     # dentro da citada
    (PEDIDO_E2E, "/Users/d/desktop/neo-teste-f1/fatura.pdf"),          # caixa não importa (APFS)
    ("salva em /Users/d/neo-teste-f1, não na área de trabalho", "/Users/d/neo-teste-f1"),  # caminho escrito
    ("salva em ~/neo-teste-f1 e não na área de trabalho", "/Users/d/neo-teste-f1"),        # escrito com ~
    ("salva na pasta neo-teste-f1", "/Users/d/neo-teste-f1"),          # não cita pasta nenhuma
    ("copia do Downloads para a área de trabalho", "/Users/d/Downloads"),  # cita as duas
    ("salva no projeto neo-desktop", "/Users/d/Projetos/neo-desktop"),     # "desktop" dentro de um nome
    ("salva esses documentos na pasta projetos", "/Users/d/projetos"),     # "documentos" é substantivo
    ("faz o download e salva na pasta projetos", "/Users/d/projetos"),     # "download" é o ato
    (PEDIDO_E2E, "desktop/x"),                                         # relativo não é julgado
    # Diário f33632b4: o caminho era a ORIGEM dos planos; o destino, a área de trabalho padrão.
    ("nessa pasta /Users/d/Documents/analise tem varios planos, monta uma conclusao em .md",
     "/Users/d/Desktop"),
])
def test_guarda_nao_julga_o_que_nao_contradiz_o_pedido(pedido, destino):
    assert _destino_fora_da_pasta_citada(pedido, destino, MD) is None


@pytest.mark.parametrize("pedido", [
    "salva na pasta Downloads", "coloca na minha pasta de download", "salva na pasta documentos",
    "joga em meus documentos", "salva no desktop",
])
def test_formas_que_nomeiam_a_pasta(pedido):
    assert _destino_fora_da_pasta_citada(pedido, "/Users/d/outra", MD) is not None


def test_guarda_desligada(monkeypatch):
    _desligar(monkeypatch, "destino_na_pasta_citada")
    assert _destino_fora_da_pasta_citada(PEDIDO_E2E, "/Users/d/neo-teste-f1", MD) is None


def test_recusa_uma_vez_e_aceita_quando_o_cerebro_insiste():
    recusa = _recusa_de_destino(PEDIDO_E2E, "/Users/d/neo-teste-f1", "save_generated_file", "fatura.pdf", [], MD)
    assert recusa is not None
    passos, nota = recusa
    assert passos[-1]["ok"] is False and passos[-1]["destino_recusado"] == "/users/d/neo-teste-f1"
    assert "destination=`desktop/neo-teste-f1`" in nota and "Nada foi gravado" in nota
    # Mesmo destino depois da nota: o pedido podia mesmo querer essa pasta.
    assert _recusa_de_destino(PEDIDO_E2E, "/Users/d/neo-teste-f1", "save_generated_file", "fatura.pdf",
                              passos, MD) is None


def test_recusa_do_write_file_sugere_o_caminho_do_arquivo():
    _, nota = _recusa_de_destino("cria notas.md na pasta x da área de trabalho", "/Users/d/x/notas.md",
                                 "write_file", None, [], MD)
    assert "path=`desktop/x/notas.md`" in nota


# ── resposta final cita cada arquivo gravado ────────────────────────────────


def _gravado(nome: str, pasta: str = "/Users/d/Desktop/neo-teste-f1", status: str = "saved", **kw) -> dict:
    return {"tool": "save_generated_file", "ok": True, "status": status, "name": nome,
            "path": f"{pasta}/{nome}", **kw}


PASSOS_E2E = [
    {"tool": "email_anexo", "ok": True},
    _gravado("Invoice-UZQ4VTWW-0003.pdf"),
    _gravado("Receipt-2796-6011.pdf"),
    _gravado("Receipt-2796-6011.pdf", status="identical", nao_despachado=True),
    _gravado("Receipt-2796-6011.pdf", status="identical", nao_despachado=True),
]


def test_caso_do_e2e_resposta_cita_so_o_ultimo_anexo():
    faltam = _entregas_nao_citadas(
        "O anexo **Receipt-2796-6011.pdf** já foi salvo em `/Users/d/Desktop/neo-teste-f1`.", PASSOS_E2E,
    )
    assert [e["name"] for e in faltam] == ["Invoice-UZQ4VTWW-0003.pdf"]
    assert _linha_das_entregas(faltam, nenhuma_citada=False) == (
        "Também ficou salvo: Invoice-UZQ4VTWW-0003.pdf em `/Users/d/Desktop/neo-teste-f1`."
    )


@pytest.mark.parametrize("texto", [
    "Salvei Invoice-UZQ4VTWW-0003.pdf e Receipt-2796-6011.pdf na pasta.",
    "Salvei os 2 anexos na pasta neo-teste-f1.",   # o número de arquivos basta para um lote
])
def test_resposta_que_cita_todos_nao_ganha_linha(texto):
    assert _entregas_nao_citadas(texto, PASSOS_E2E) == []


def test_conflito_e_falha_nao_contam_como_entrega():
    passos = [_gravado("a.pdf", status="conflict"), {**_gravado("b.pdf"), "ok": False}, _gravado("c.pdf")]
    assert [e["name"] for e in _entregas_nao_citadas("Pronto.", passos)] == ["c.pdf"]


def test_linha_agrupa_por_pasta_e_sem_nada_citado_diz_ficou_salvo():
    faltam = [_gravado("a.pdf"), _gravado("b.pdf"), _gravado("c.txt", pasta="/Users/d/Downloads")]
    assert _linha_das_entregas(faltam, nenhuma_citada=True) == (
        "Ficou salvo: a.pdf, b.pdf em `/Users/d/Desktop/neo-teste-f1`; c.txt em `/Users/d/Downloads`."
    )


def test_ultima_rodada_que_cita_so_um_de_dois_cai_na_reserva():
    assert not _fecho_da_entrega_valido("Salvei o Receipt-2796-6011.pdf na pasta.", PASSOS_E2E)
    assert _fecho_da_entrega_valido(
        "Salvei Invoice-UZQ4VTWW-0003.pdf e Receipt-2796-6011.pdf na pasta neo-teste-f1.", PASSOS_E2E,
    )


def test_resposta_final_ganha_a_linha_do_que_faltou():
    from modules.desktop.ai_service import _resposta_com_as_entregas

    texto, linha = _resposta_com_as_entregas("O anexo **Receipt-2796-6011.pdf** já foi salvo.", PASSOS_E2E)
    assert linha and texto.endswith(linha) and texto.startswith("O anexo **Receipt")
    assert _resposta_com_as_entregas("Salvei os dois: Invoice-UZQ4VTWW-0003 e Receipt-2796-6011.", PASSOS_E2E)[1] is None
    assert _resposta_com_as_entregas("Oi!", None) == ("Oi!", None)


def test_resposta_final_desligada_volta_igual(monkeypatch):
    from modules.desktop.ai_service import _resposta_com_as_entregas

    _desligar(monkeypatch, "resposta_cita_as_entregas")
    assert _resposta_com_as_entregas("Salvei o Receipt.", PASSOS_E2E) == ("Salvei o Receipt.", None)


@pytest.mark.parametrize("texto, linha", [
    # E2E 388b548f: a pasta nomeada identifica o único arquivo; a linha seria eco.
    ("A fatura do Banco BV foi salva na pasta `neo-teste-f1` da sua Área de Trabalho.", False),
    ("Salvei a fatura na sua área de trabalho.", False),
    # Diário 5efdf38d: a resposta fala de outra coisa e não diz onde o PDF ficou.
    ("Pronto: PDF de 3 páginas com 6 imagens embutidas. O botão de download já apareceu aí.", True),
])
def test_com_um_arquivo_so_nomear_a_pasta_basta(texto, linha):
    from modules.desktop.ai_service import _resposta_com_as_entregas

    um = [_gravado("SuaFaturaCartaoBV_dezembro_2026.pdf")]
    raiz = [_gravado("SuaFaturaCartaoBV_dezembro_2026.pdf", pasta="/Users/d/Desktop")]
    passos = raiz if "área de trabalho." in texto else um
    assert (_resposta_com_as_entregas(texto, passos)[1] is not None) is linha


def test_com_dois_arquivos_a_pasta_nao_basta():
    assert len(_entregas_nao_citadas("Salvei os anexos na pasta neo-teste-f1.", PASSOS_E2E)) == 2
