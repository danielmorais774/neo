"""Conferência de resposta contra as fontes (core/pesquisa/conferencia.py) e da
entrega (F5). Os relatórios inteiros vêm das rodadas gravadas na F3.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from core.pesquisa.conferencia import (
    afirmacoes_numericas,
    conferir_entrega,
    conferir_links,
    conferir_numeros,
    links_citados,
    remover_links_fora,
    sem_secao_de_fontes,
    url_canonica,
)
from core.pesquisa.diario import Diario
from core.pesquisa.source_tiers import tier_for

def test_url_canonica_junta_o_mesmo_endereco():
    a = "https://www.valor.globo.com/brasil/noticia/x.ghtml/?utm_source=bing#topo"
    b = "http://valor.globo.com/brasil/noticia/x.ghtml"
    assert url_canonica(a) == url_canonica(b)
    assert url_canonica("https://a.com/p?b=2&a=1") == url_canonica("https://a.com/p?a=1&b=2")


def test_links_citados_pega_markdown_e_solto_sem_repetir():
    texto = (
        "- PIB sobe [Valor](https://valor.globo.com/x.ghtml).\n"
        "Veja também https://g1.globo.com/y e [de novo](https://www.valor.globo.com/x.ghtml/)."
    )
    assert links_citados(texto) == ["https://valor.globo.com/x.ghtml", "https://g1.globo.com/y"]


def test_conferir_links_separa_o_que_o_motor_nao_viu():
    r = conferir_links(
        ["https://a.com/1", "https://b.com/2"],
        ["https://www.a.com/1/", "https://c.com/3"],
    )
    assert (r.citados, r.no_diario, r.fora) == (2, 1, ["https://b.com/2"])


def test_afirmacoes_ignoram_marcador_digito_unico_e_numero_de_url():
    texto = (
        "1. **Incerteza sobe 10,6 pontos**, para 119,6 [FGV](https://fgv.br/ibre/2026/11/30)\n"
        "- 5 itens sem fonte nenhuma: 42\n"
    )
    [a] = afirmacoes_numericas(texto)
    assert a.numeros == ["10,6", "119,6"]
    assert a.urls == ["https://fgv.br/ibre/2026/11/30"]


def test_item_com_fonte_na_linha_de_baixo_e_um_bloco_so():
    """Formato da edição de notícias: afirmação numa linha, 'Fontes:' na seguinte."""
    texto = (
        "## Inteligência artificial — 30/11, 06:00\n"
        "1. **Opportunity investe R$ 2 milhões em tradução com IA** — plataforma Braivix.\n"
        "   Fontes: [IA Brasil](https://iabrasilnoticias.com.br/opportunity)\n"
        "2. **Carnaval dos Robôs** — sem número relevante.\n"
        "   Fontes: [CNN](https://cnnbrasil.com.br/robos)\n"
        "\n"
        "Parágrafo solto com 44,5 milhões e sem link.\n"
    )
    # Item 1: o único número é "2" (um algarismo, fica de fora). Item 2: sem número.
    # Parágrafo: tem número, mas não cita fonte. Título não é bloco.
    assert afirmacoes_numericas(texto) == []
    texto_com_numero = texto.replace("R$ 2 milhões", "R$ 2,3 milhões")
    [a] = afirmacoes_numericas(texto_com_numero)
    assert a.numeros == ["2,3"]
    assert a.urls == ["https://iabrasilnoticias.com.br/opportunity"]


def test_bloco_junta_numero_e_link_de_linhas_diferentes():
    texto = (
        "- Sites recebem 44,5 milhões de visitas vindas de IA.\n"
        "  Fontes: [IA Brasil](https://iabrasilnoticias.com.br/visitas)\n"
    )
    [a] = afirmacoes_numericas(texto)
    assert a.numeros == ["44,5"]
    r = conferir_numeros([a], {"https://iabrasilnoticias.com.br/visitas": "44,5 milhões de visitas"})
    assert (r.conferidos, r.nao_conferidos) == (1, [])


def test_citacao_numerada_resolve_pela_secao_de_fontes():
    """Formato do Deep Research v2: [n] no corpo, '[n] Título — URL' em ## Fontes."""
    texto = (
        "## Transformações\n\n"
        "A população de Manchester passou de 25 mil para 303 mil habitantes [6]. "
        "O Estado regulou crises [5].\n\n"
        "## Fontes\n\n"
        "[5] Toda Matéria — https://www.todamateria.com.br/revolucao-industrial/\n"
        "[6] Politize — https://www.politize.com.br/cidades-e-industria/\n"
    )
    [a] = afirmacoes_numericas(texto)
    assert a.numeros == ["25", "303"]
    assert a.urls == [
        "https://www.politize.com.br/cidades-e-industria/",
        "https://www.todamateria.com.br/revolucao-industrial/",
    ]
    r = conferir_numeros([a], {"https://www.politize.com.br/cidades-e-industria/": "de 25 mil para 303 mil"})
    assert (r.conferidos, r.nao_conferidos) == (2, [])


def test_rotulo_da_citacao_apa_nao_e_afirmacao():
    """GPT Researcher cita "([DataCamp, 2025](url))": o ano é do rótulo, não do fato."""
    texto = "O Kafka processa milhões de eventos por segundo ([DataCamp, 2025](https://www.datacamp.com/pt/blog/kafka))."
    assert afirmacoes_numericas(texto) == []
    com_numero = "O Kafka chegou a 7 milhões e 250 mil eventos ([DataCamp, 2025](https://www.datacamp.com/pt/blog/kafka))."
    [a] = afirmacoes_numericas(com_numero)
    assert a.numeros == ["250"]


def test_data_e_hora_de_publicacao_nao_sao_afirmacao():
    """Régua da F3: todos os números "não conferidos" das notícias eram data/hora."""
    texto = (
        "- **OpenAI propõe limites** — **30/11/2026 18:36**, atualizado às 22h54 de 1º de dezembro de 2026 "
        "(2026-11-30T21:36). Altman citou 3,5 bilhões de usuários. [Olhar](https://olhardigital.com.br/x)"
    )
    [a] = afirmacoes_numericas(texto)
    assert a.numeros == ["3,5"]


def test_numero_em_formato_pt_ou_en_confere():
    texto = "- Importações recuam 33,3% para US$ 1.200 milhões [X](https://x.com/a)"
    fonte = {"https://x.com/a": "imports fell 33.3% to US$ 1,200 million"}
    r = conferir_numeros(afirmacoes_numericas(texto), fonte)
    assert (r.total, r.conferidos, r.nao_conferidos) == (2, 2, [])
    assert r.taxa == 1.0


def test_numero_ausente_da_fonte_nao_confere_e_fonte_sem_texto_nao_julga():
    texto = (
        "- Kafka retém por 7 dias e 99,9% [Docs](https://kafka.apache.org/doc)\n"
        "- RabbitMQ 4.0 saiu em 2024 [Site](https://rabbitmq.com/news)\n"
    )
    fontes = {"https://kafka.apache.org/doc": "retention defaults to 168 hours"}
    r = conferir_numeros(afirmacoes_numericas(texto), fontes)
    assert r.total == 3
    assert r.conferidos == 0
    assert [n for n, _ in r.nao_conferidos] == ["99,9"]
    assert r.sem_texto == 2
    assert r.taxa == 0.0


# ── a entrega (F5) ──────────────────────────────────────────────────────────
RODADAS = sorted((Path(__file__).parent / "replay" / "pesquisa" / "f3_2026-12-01").glob("gptr-*.json"))
RUIM = "https://site-inventado.example.com/artigo"


def _rodada(caminho: Path) -> dict:
    return json.loads(caminho.read_text())


@pytest.mark.parametrize("caminho", RODADAS, ids=lambda p: p.stem)
def test_relatorio_gravado_passa_sem_perder_link_bom_e_perde_o_inventado(caminho):
    r = _rodada(caminho)
    original = r["resposta"]
    limpo = conferir_entrega(original, vistos=r["vistos"], textos={})
    assert limpo.links_removidos == []
    com_invencao = original + f"\n\nTambém dá 40% a mais ([Inventado]({RUIM}))."
    sujo = conferir_entrega(com_invencao, vistos=r["vistos"], textos={})
    assert sujo.links_removidos == [RUIM]
    assert RUIM not in sujo.relatorio and "Inventado" in sujo.relatorio
    assert any("Tirei 1 link" in f for f in sujo.fatos())


def test_url_com_parenteses_e_acento_nao_e_link_fora():
    url = "https://pt.wikipedia.org/wiki/Kafka_(escritor)"
    texto = f"Nasceu em Praga ([Wikipédia]({url})) e {url}."
    assert links_citados(texto) == [url]
    assert remover_links_fora(texto, [url]) == (texto, [])
    acentuada = "https://pt.wikipedia.org/wiki/Revolu%C3%A7%C3%A3o"
    assert remover_links_fora(f"[a]({acentuada})", ["https://pt.wikipedia.org/wiki/Revolução"])[1] == []


def test_link_fora_deixa_o_rotulo_e_limpa_os_restos():
    texto, removidos = remover_links_fora(f"Rende mais ({RUIM}). Veja [o guia]({RUIM}) .", [])
    assert removidos == [RUIM]
    assert texto == "Rende mais. Veja o guia."


def test_lista_de_fontes_do_modelo_sai_sem_levar_a_secao_seguinte():
    texto = "## Resposta\nA.\n\n## Fontes\n- https://a.org\n\n## O que não encontrei\nNada."
    assert sem_secao_de_fontes(texto) == "## Resposta\nA.\n\n## O que não encontrei\nNada."


def test_numero_ausente_na_fonte_e_contado_em_sombra():
    url = "https://a.org/x"
    relatorio = f"O volume subiu 40% e a latência caiu 12 ms ([A]({url}))."
    e = conferir_entrega(relatorio, vistos=[url], textos={url: "o volume subiu 40 por cento"})
    assert (e.numeros.total, e.numeros.conferidos) == (2, 1)
    assert e.numeros.nao_conferidos[0][0] == "12"
    assert "12 ms" in e.relatorio  # sombra: mede, não corta (D9)
    assert e.para_registro()["numeros"]["taxa"] == 0.5
    assert not e.parcial


def test_min_fontes_conta_o_que_o_relatorio_cita():
    urls = ["https://a.org", "https://b.org", "https://c.org"]
    e = conferir_entrega("Um ([A](https://a.org)).", vistos=urls, textos={}, min_fontes=3)
    assert e.parcial and any("pelo menos 3 fontes e o relatório cita 1" in f for f in e.fatos())


def test_relatorio_sem_corpo_e_parcial():
    titulos = "# Título grande\n## Resposta\n\n## O que não encontrei\nMuita coisa faltou nesta pesquisa toda."
    e = conferir_entrega(titulos, vistos=[], textos={}, corpo_min_palavras=5)
    assert e.sem_corpo and e.parcial


@pytest.mark.parametrize("relatorio", [
    "## Resposta\nA.",
    "## Resposta\nA.\n\n## O que não encontrei\n\n- Preços.\n\n## Contexto\nB.",
])
def test_subconsulta_sem_fonte_entra_no_que_nao_encontrei(relatorio):
    e = conferir_entrega(relatorio, vistos=[], textos={}, lacunas=["preço do Kafka gerenciado"])
    assert e.relatorio.count("## O que não encontrei") == 1
    secao = e.relatorio.split("## O que não encontrei")[1].split("\n## ")[0]
    assert "preço do Kafka gerenciado" in secao


def test_diario_guarda_o_texto_e_as_consultas_sem_fonte(tmp_path):
    d = Diario("job", raiz=tmp_path)
    d.guardar_texto("abc", "texto da página 42")
    d.registrar_fonte({"url": "https://a.org/final", "url_busca": "https://a.org/x", "sha256": "abc"})
    assert d.textos() == {"https://a.org/final": "texto da página 42", "https://a.org/x": "texto da página 42"}
    d.registrar_consulta("preço", 0)
    d.registrar_consulta("Retenção", 0)
    d.registrar_consulta("retenção", 2)
    assert d.consultas_sem_fonte() == ["preço"]


def test_tier_por_dominio():
    assert tier_for("https://arxiv.org/abs/2401.001") == 1
    assert tier_for("https://repositorio.ufpi.br/xmlui/handle/1") == 1
    assert tier_for("https://pt.wikipedia.org/wiki/X") == 2
    assert tier_for("https://g1.globo.com/economia") == 2  # imprensa não vira acadêmica
    assert tier_for("https://blog-do-fulano.com/post") == 3


def test_busca_fora_do_ar_e_dita_como_tal():
    e = conferir_entrega("## Resposta\nA.", vistos=[], textos={}, lacunas=["preço"], buscas_falhas=["retenção"])
    secao = e.relatorio.split("## O que não encontrei")[1]
    assert "Nenhuma fonte aproveitável para a busca “preço”" in secao
    assert "A busca “retenção” não respondeu" in secao
    assert any("não responderam" in f for f in e.fatos())
    assert e.para_registro()["buscas_falhas"] == ["retenção"]


def test_data_com_barras_e_ano_na_frente_nao_e_afirmacao():
    """Régua F5 (01/12): "`2026/12/01` (na URL)" contava 2026 como número não conferido."""
    texto = "- **Data:** `2026/12/01` (na URL) — [O Globo](https://oglobo.globo.com/x). Subiu 12,5%."
    [a] = afirmacoes_numericas(texto)
    assert a.numeros == ["12,5"]
