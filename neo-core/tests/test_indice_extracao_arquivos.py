from io import BytesIO
from zipfile import ZipFile

import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from core.documents.index_text import ArquivoIgnorado, secoes
from core.memory.indice import _trechos_do_arquivo
from shared.ajustes import IndiceDeContexto


def _pares(secoes_):
    return [(secao.localizador, secao.texto) for secao in secoes_]


def pdf_de_teste(*paginas: str) -> bytes:
    writer = PdfWriter()
    for texto in paginas:
        pagina = writer.add_blank_page(width=300, height=300)
        pagina[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({
                NameObject("/F1"): DictionaryObject({
                    NameObject("/Type"): NameObject("/Font"),
                    NameObject("/Subtype"): NameObject("/Type1"),
                    NameObject("/BaseFont"): NameObject("/Helvetica"),
                }),
            }),
        })
        fluxo = DecodedStreamObject()
        fluxo.set_data(f"BT /F1 12 Tf 10 50 Td ({texto}) Tj ET".encode("ascii"))
        pagina.replace_contents(fluxo)
    saida = BytesIO()
    writer.write(saida)
    return saida.getvalue()


def pacote(partes: dict[str, str]) -> bytes:
    saida = BytesIO()
    with ZipFile(saida, "w") as zip_:
        for nome, conteudo in partes.items():
            zip_.writestr(nome, conteudo)
    return saida.getvalue()


def xlsx_de_teste() -> bytes:
    s = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    r = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    return pacote({
        "xl/workbook.xml": f'<workbook xmlns="{s}" xmlns:r="{r}"><sheets>'
        '<sheet name="Revisões" r:id="rId2"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": f'<Relationships><Relationship Id="rId2" '
        f'Type="{r}/worksheet" Target="worksheets/sheet2.xml"/></Relationships>',
        "xl/sharedStrings.xml": f'<sst xmlns="{s}"><si><r><t>Válvula </t></r><r><t>BX-42</t></r></si></sst>',
        "xl/worksheets/sheet2.xml": f'<worksheet xmlns="{s}"><sheetData><row r="8">'
        '<c t="s"><v>0</v></c><c t="inlineStr"><is><t>inspeção</t></is></c>'
        '<c><f>1+2</f><v>3</v></c></row></sheetData></worksheet>',
    })


def test_pdf_preserva_pagina_e_pula_pagina_sem_texto(tmp_path):
    caminho = tmp_path / "blob"
    caminho.write_bytes(pdf_de_teste("", "Inspecao da valvula BX-42"))
    assert _pares(secoes(caminho, "anexo.pdf", "application/octet-stream", 100_000)) == [
        ("página 1", ""), ("página 2", "Inspecao da valvula BX-42"),
    ]


def test_docx_le_fluxos_e_tabelas(tmp_path):
    caminho = tmp_path / "blob"
    caminho.write_bytes(pacote({"word/document.xml": """
        <w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
          <w:body><w:p><w:r><w:t>Relatório </w:t></w:r><w:r><w:t>anual</w:t></w:r></w:p>
            <w:tbl><w:tr><w:tc><w:p><w:r><w:t>Revisão</w:t></w:r></w:p></w:tc></w:tr></w:tbl>
          </w:body>
        </w:document>"""}))
    # A célula da tabela sai como linha da tabela, não como parágrafo solto.
    assert _pares(secoes(caminho, "anexo.docx", "", 10_000)) == [
        ("parágrafo 1", "Relatório anual"), ("tabela 1, linha 1", "Revisão"),
    ]


def test_xlsx_resolve_aba_strings_compartilhadas_e_valor_de_formula(tmp_path):
    caminho = tmp_path / "blob"
    caminho.write_bytes(xlsx_de_teste())
    assert _pares(secoes(caminho, "inventario.xlsx", "", 10_000)) == [
        ("aba Revisões, linha 8", "Válvula BX-42 | inspeção | 3"),
    ]


def test_texto_em_utf16_e_posicao_dos_trechos(tmp_path):
    caminho = tmp_path / "blob"
    texto = "   início " + ("leitura " * 12) + "chave-X9"
    caminho.write_bytes(texto.encode("utf-16"))
    partes = _trechos_do_arquivo(
        caminho, {"size_bytes": caminho.stat().st_size, "name": "dados.txt", "mime": "text/plain"},
        IndiceDeContexto(trecho_chars=40, sobreposicao_chars=10, max_trechos=1),
    )
    assert partes[0][1].inicio == 3
    assert "chave-X9" in partes[-1][1].texto
    for local, parte in partes:
        assert local == "texto"
        assert texto[parte.inicio:].startswith(parte.texto)


@pytest.mark.parametrize(("nome", "mime", "dados", "motivo"), [
    ("imagem.png", "image/png", b"", "formato"),
    ("binario.txt", "text/plain", b"\0\0", "binario"),
    ("avariado.xlsx", "", b"nao e um zip", "estrutura_invalida"),
])
def test_extracao_ignora_imagem_binario_e_dados_corrompidos(tmp_path, nome, mime, dados, motivo):
    caminho = tmp_path / "blob"
    caminho.write_bytes(dados)
    with pytest.raises(ArquivoIgnorado, match=motivo):
        list(secoes(caminho, nome, mime, 10_000))


def test_limite_da_extracao_rejeita_texto_incompleto(tmp_path):
    caminho = tmp_path / "blob"
    caminho.write_bytes(b"conteudo maior que o limite")
    arquivo = {"size_bytes": caminho.stat().st_size, "name": "dados.txt", "mime": "text/plain"}
    with pytest.raises(ArquivoIgnorado, match="texto_extenso"):
        _trechos_do_arquivo(caminho, arquivo, IndiceDeContexto(arquivo_max_chars=10))


def xlsx_com_linhas(aba: str, linhas: list[list[str | int | None]]) -> bytes:
    s = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    r = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    xml_linhas = []
    for n, valores in enumerate(linhas, 1):
        celulas = []
        for i, valor in enumerate(valores):
            if valor is None:
                continue
            ref = f"{'ABCDEFGH'[i]}{n}"
            if isinstance(valor, int):
                celulas.append(f'<c r="{ref}"><v>{valor}</v></c>')
            else:
                celulas.append(f'<c r="{ref}" t="inlineStr"><is><t>{valor}</t></is></c>')
        xml_linhas.append(f'<row r="{n}">{"".join(celulas)}</row>')
    return pacote({
        "xl/workbook.xml": f'<workbook xmlns="{s}" xmlns:r="{r}"><sheets>'
        f'<sheet name="{aba}" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": f'<Relationships><Relationship Id="rId1" '
        f'Type="{r}/worksheet" Target="worksheets/sheet1.xml"/></Relationships>',
        "xl/worksheets/sheet1.xml": f'<worksheet xmlns="{s}"><sheetData>{"".join(xml_linhas)}</sheetData></worksheet>',
    })


def _arquivo(caminho, nome, mime=""):
    return {"size_bytes": caminho.stat().st_size, "name": nome, "mime": mime}


def test_planilha_junta_linhas_e_cada_trecho_repete_as_colunas(tmp_path):
    """fai_20261207_xz6n: cada linha virava um trecho ("12 | 3,50 | 42"), sem dizer o que
    cada número era. A busca por vetor quase não achava, e cada linha pagava a folga da reserva."""
    linhas = [["Inventário 2026"], [], ["Item", "Qtd", "Preço"]]
    linhas += [[f"Válvula BX-{n}", n, None if n == 7 else f"{n},50"] for n in range(1, 31)]
    caminho = tmp_path / "blob"
    caminho.write_bytes(xlsx_com_linhas("Estoque", linhas))
    partes = _trechos_do_arquivo(caminho, _arquivo(caminho, "estoque.xlsx"), IndiceDeContexto(trecho_chars=200, sobreposicao_chars=50))

    assert len(partes) < 10
    primeiro_local, primeiro = partes[0]
    assert primeiro_local.startswith("aba Estoque, linhas 1–")
    assert primeiro.texto.startswith("Inventário 2026\nItem | Qtd | Preço\nVálvula BX-1 | 1 | 1,50")
    for local, parte in partes[1:]:
        assert local.startswith("aba Estoque, linhas ")
        assert parte.texto.startswith("Colunas: Item | Qtd | Preço\n")
    texto = "\n".join(parte.texto for _, parte in partes)
    assert "Válvula BX-7 | 7\n" in texto  # célula vazia no fim não vira separador solto
    assert "Válvula BX-30 | 30 | 30,50" in texto


def test_csv_com_ponto_e_virgula_vira_tabela_com_cabecalho(tmp_path):
    caminho = tmp_path / "blob"
    linhas = ["Data;Descrição;Valor"] + [f"0{d % 9 + 1}/12/2026;Compra {d};{d},90" for d in range(1, 41)]
    caminho.write_text("\n".join(linhas), encoding="utf-8")
    partes = _trechos_do_arquivo(caminho, _arquivo(caminho, "extrato.csv", "text/csv"), IndiceDeContexto(trecho_chars=200, sobreposicao_chars=50))

    assert partes[0][0].startswith("linhas 1–")
    assert all(parte.texto.startswith("Colunas: Data | Descrição | Valor\n") for _, parte in partes[1:])
    assert any("| Compra 40 | 40,90" in parte.texto for _, parte in partes)


def test_paragrafos_curtos_do_docx_se_juntam_com_o_intervalo(tmp_path):
    paragrafos = "".join(f"<w:p><w:r><w:t>Item {n} da ata.</w:t></w:r></w:p>" for n in range(1, 6))
    caminho = tmp_path / "blob"
    caminho.write_bytes(pacote({"word/document.xml": (
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{paragrafos}</w:body></w:document>"
    )}))
    partes = _trechos_do_arquivo(caminho, _arquivo(caminho, "ata.docx"), IndiceDeContexto())
    assert [(local, parte.texto) for local, parte in partes] == [
        ("parágrafos 1–5", "\n".join(f"Item {n} da ata." for n in range(1, 6))),
    ]


def test_linha_so_de_numeros_ou_de_uma_celula_nao_vira_cabecalho(tmp_path):
    caminho = tmp_path / "blob"
    caminho.write_text("2025;2026\n10;20\nTotal;30\n", encoding="utf-8")
    partes = _trechos_do_arquivo(caminho, _arquivo(caminho, "anos.csv"), IndiceDeContexto())
    assert [parte.texto for _, parte in partes] == ["2025 | 2026\n10 | 20\nTotal | 30"]


def test_grupo_respeita_o_teto_de_tokens_e_nenhuma_linha_se_parte(tmp_path):
    """Linha de números rende muito token por caractere: o grupo cabia em trecho_chars, mas
    passava de trecho_tokens, e o corte por token partia a linha e tirava o cabeçalho."""
    import tiktoken

    linhas = [["Item", "Qtd", "Preço"]] + [[f"Válvula BX-{n}", n, f"{n},50"] for n in range(1, 61)]
    caminho = tmp_path / "blob"
    caminho.write_bytes(xlsx_com_linhas("Estoque", linhas))
    config = IndiceDeContexto()
    partes = _trechos_do_arquivo(caminho, _arquivo(caminho, "estoque.xlsx"), config)
    encoding = tiktoken.get_encoding("cl100k_base")
    assert all(len(encoding.encode_ordinary(parte.texto)) <= config.trecho_tokens for _, parte in partes)
    texto = "\n".join(parte.texto for _, parte in partes)
    for n in range(1, 61):
        assert texto.count(f"Válvula BX-{n} | {n} | {n},50\n") + texto.endswith(f"BX-{n} | {n} | {n},50") == 1
    assert [local for local, _ in partes][-1].endswith("–61")
