"""Rótulos por item e título legível na composição (caso 89ff536d, 02/12).

"Coloca os nomes de cada imagem, brasão e bandeira, ao lado direito" não tinha como
ser feito: o Neo pôs um título "Brasão — Bandeira" que saiu a ~11 px, com "ã" e "—"
em quadradinho e 1030 px de branco no topo.
"""
import io
from hashlib import sha256

import numpy as np
import pytest
from PIL import Image, ImageFont

from core.composition import png
from core.composition.contract import Contract, Item, Layout
from core.composition.png import Receipt, altura_automatica, decode_asset, encode, render, slots, validate
from core.composition.tools import _layout, _rotulo_no_titulo, _rotulos_pedidos
from shared.ajustes import Composicao


def _asset(cor, tamanho=(300, 200)):
    buf = io.BytesIO()
    Image.new("RGBA", tamanho, cor).save(buf, format="PNG")
    return decode_asset(buf.getvalue(), source="https://www.wikidata.org/wiki/Special:EntityData/Q1.json",
                        url="u", max_bytes=10**7, max_pixels=10**8)


def _contrato(side="right", title=None, captions=("Brasão", "Bandeira"), columns=1):
    items = tuple(Item(id=f"Q{i + 1}", name=f"item {i}", caption=c) for i, c in enumerate(captions))
    rows = -(-len(items) // columns)
    h = altura_automatica(1500, columns, rows, title=bool(title), captions=side if any(captions) else None)
    return Contract(items=items, layout=Layout(width=1500, height=h, columns=columns, title=title, caption_side=side))


def _renderiza(contrato):
    assets = {"Q1": _asset("#e4002b"), "Q2": _asset("#046a38")}
    canvas, placements = render(contrato, assets, max_pixels=10**8)
    data = encode(canvas)
    validate(data, Receipt(operation_id="x", version=1, sha256=sha256(data).hexdigest(), width=canvas.width,
                           height=canvas.height, placements=placements),
             contrato, assets, operation_id="x", version=1, max_bytes=10**8, max_pixels=10**8)
    return canvas, placements


def _tinta(canvas, caixa):
    a = np.array(canvas.convert("RGB").crop(caixa)).sum(axis=2)
    return int((a < 300).sum())


def test_rotulo_a_direita_fica_ao_lado_da_imagem_e_valida():
    contrato = _contrato("right")
    canvas, placements = _renderiza(contrato)
    caixas = png._celulas(contrato)
    for p in placements:
        imagem, rotulo = caixas[p.item_id]
        assert rotulo is not None and rotulo[0] >= p.box[2]  # à direita da imagem
        assert _tinta(canvas, rotulo) > 200  # o texto foi desenhado


def test_rotulo_abaixo_cola_na_imagem():
    contrato = _contrato("below")
    canvas, placements = _renderiza(contrato)
    caixas = png._celulas(contrato)
    for p in placements:
        _, rotulo = caixas[p.item_id]
        assert p.box[3] == caixas[p.item_id][0][3]  # imagem encostada no fim da área
        assert rotulo[1] >= p.box[3] and _tinta(canvas, rotulo) > 200


def test_titulo_fica_na_faixa_fixa_com_fonte_de_verdade():
    contrato = _contrato("below", title="Símbolos de Portugal — Brasão e Bandeira", captions=(None, None))
    canvas, placements = _renderiza(contrato)
    assert all(p.box[1] >= png.TITULO_PX for p in placements)
    assert _tinta(canvas, (0, 0, 1500, png.TITULO_PX)) > 500
    assert isinstance(png._fonte(40), ImageFont.FreeTypeFont) and png._FONTE.is_file()
    # A fonte embutida tem os glifos que a do Pillow não tem.
    fonte = png._fonte(40)
    assert fonte.getbbox("ã")[2] > 0 and fonte.getmask("—").getbbox() is not None


def test_titulo_de_duas_linhas_de_itens_nao_come_um_terco_da_imagem():
    contrato = _contrato("below", title="Brasão — Bandeira", captions=(None, None))
    primeiro = min(b[1] for b in slots(contrato, max_pixels=10**8).values())
    assert primeiro <= png.TITULO_PX + contrato.layout.padding


def test_rotulo_que_nao_cabe_e_falha_clara():
    texto = "x" * 60
    items = (Item(id="Q1", name="a", caption=texto),)
    contrato = Contract(items=items, layout=Layout(width=200, height=120, columns=1, caption_side="right"))
    with pytest.raises(png.CompositionError, match="caption_too_long"):
        render(contrato, {"Q1": _asset("#000000", (50, 50))}, max_pixels=10**8)


def test_sem_rotulo_o_desenho_continua_o_de_antes():
    """Composição sem rótulo e sem título: mesma geometria de sempre (células inteiras)."""
    items = (Item(id="Q1", name="a"), Item(id="Q2", name="b"))
    contrato = Contract(items=items, layout=Layout(width=1500, height=750, columns=2))
    assert slots(contrato, max_pixels=10**8) == {"Q1": (16, 16, 734, 734), "Q2": (766, 16, 1484, 734)}


def test_rotulos_pedidos_acham_o_item_pelo_nome():
    items = [Item(id="Q200195", name="brasão de armas de Portugal"), Item(id="Q128812", name="bandeira de Portugal")]
    info = {"Q200195": {"nome": "Brasão de armas de Portugal"}, "Q128812": {"nome": "Bandeira de Portugal"}}
    rot, falha = _rotulos_pedidos({"rotulos": [{"item": "Brasao de armas de Portugal", "texto": "Brasão"},
                                               {"item": "bandeira de portugal", "texto": " Bandeira "}]}, items, info)
    assert falha is None and rot == {"Q200195": "Brasão", "Q128812": "Bandeira"}
    _, falha = _rotulos_pedidos({"rotulos": [{"item": "Espanha", "texto": "x"}]}, items, info)
    assert falha["motivo"] == "rotulo_item_desconhecido"


def test_layout_com_rotulo_a_direita_e_mais_baixo_que_sem():
    cfg = Composicao()
    sem = _layout(cfg, {"colunas": 1}, 2)
    direita = _layout(cfg, {"colunas": 1, "rotulos_posicao": "direita"}, 2, rotulos=True)
    abaixo = _layout(cfg, {"colunas": 1}, 2, rotulos=True)
    assert direita.caption_side == "right" and direita.height < sem.height < abaixo.height


def test_titulo_no_lugar_de_rotulo_e_recusado():
    cfg = Composicao()
    pedido = "show, agora coloca os nomes de cada imagem, brasao e bandeira, pode ser ao lado direito"
    r = _rotulo_no_titulo({"titulo": "Brasão — Bandeira"}, pedido, cfg)
    assert r is not None and r["motivo"] == "rotulo_no_titulo" and "rotulos" in r["mensagem"]
    assert _rotulo_no_titulo({"titulo": "x", "rotulos": [{"item": "a", "texto": "b"}]}, pedido, cfg) is None
    assert _rotulo_no_titulo({"titulo": "Símbolos de Portugal"}, "põe um título: Símbolos de Portugal", cfg) is None
