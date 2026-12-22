"""Compositor PNG. O recibo é produzido a partir dos pixels efetivamente visíveis."""
from __future__ import annotations

import functools
import io
import math
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps, UnidentifiedImageError

from .contract import Contract, ContractModel

Box = tuple[int, int, int, int]


class CompositionError(ValueError):
    def __init__(self, code: str, *, retry_after: float | None = None):
        self.code = code
        #: Segundos que a origem pediu para esperar (Retry-After acima do teto).
        self.retry_after = retry_after
        super().__init__(code)


@dataclass(frozen=True)
class Asset:
    image: Image.Image
    size: tuple[int, int]
    sha256: str
    pixel_sha256: str
    source: str
    url: str
    mime: str


class Placement(ContractModel):
    item_id: str
    asset_sha256: str
    pixel_sha256: str
    source: str
    url: str
    mime: str
    asset_width: int
    asset_height: int
    box: Box
    coverage_sha256: str
    visible_pixels: int


class Receipt(ContractModel):
    operation_id: str
    version: int
    sha256: str
    width: int
    height: int
    placements: tuple[Placement, ...]


def _decode(
    data: bytes, *, formats: tuple[str, ...], max_bytes: int, max_pixels: int, working_dimension: int | None = None,
):
    if len(data) > max_bytes:
        raise CompositionError("media_too_large")
    try:
        with Image.open(io.BytesIO(data), formats=formats) as opened:
            if opened.width * opened.height > max_pixels:
                raise CompositionError("media_too_large")
            if getattr(opened, "is_animated", False):
                raise CompositionError("animated_image")
            media_type = Image.MIME[opened.format]
            if working_dimension is not None and opened.format == "JPEG":
                # Foto de câmera: o próprio JPEG decodifica já reduzido, sem 100 MB de pixels.
                opened.draft("RGB", (working_dimension, working_dimension))
            image = ImageOps.exif_transpose(opened).convert("RGBA")
    except (UnidentifiedImageError, OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise CompositionError("invalid_image") from exc
    if not image.getchannel("A").getbbox():
        raise CompositionError("empty_image")
    return image, media_type


def decode_png(data: bytes, *, max_bytes: int, max_pixels: int) -> Image.Image:
    image, _ = _decode(data, formats=("PNG",), max_bytes=max_bytes, max_pixels=max_pixels)
    return image


def decode_asset(
    data: bytes, *, source: str, url: str, max_bytes: int, max_pixels: int,
    working_dimension: int | None = None,
) -> Asset:
    image, mime = _decode(
        data, formats=("PNG", "JPEG", "WEBP", "GIF"), max_bytes=max_bytes, max_pixels=max_pixels,
        working_dimension=working_dimension,
    )
    # Desconsidera apenas os canais de cor dos pixels totalmente transparentes.
    alpha = image.getchannel("A")
    normalized = image
    if alpha.getextrema()[0] == 0:
        normalized = image.copy()
        transparent = alpha.point([255] + [0] * 255)
        normalized.paste((0, 0, 0, 0), mask=transparent)
    digest = sha256(f"{image.width}x{image.height}\0".encode())
    digest.update(normalized.tobytes())
    original_size = image.size
    if working_dimension is not None:
        image.thumbnail((working_dimension, working_dimension), Image.Resampling.LANCZOS)
    return Asset(image, original_size, sha256(data).hexdigest(), digest.hexdigest(), source, url, mime)


# ── Texto: título e rótulos ──────────────────────────────────────────────────
#
# A fonte embutida do Pillow só tem ASCII: "Brasão — Bandeira" saía com "ã" e "—"
# em quadradinho, a ~11 px numa imagem de 1500 (caso 89ff536d, 02/12), e o neo-core
# não tem fonte de sistema. A DejaVu Sans vem no repo (fontes/LICENSE-DejaVu.txt).
# A geometria abaixo é do RENDERIZADOR, não ajuste: a validação redesenha o PNG e
# compara byte a byte, então desenho e conferência têm de sair da mesma conta.
_FONTE = Path(__file__).with_name("fontes") / "DejaVuSans.ttf"
#: Altura da faixa do título. Antes era ``altura / (linhas + 1)``: com 2 itens
#: empilhados, 1030 px de branco no topo.
TITULO_PX = 90
_TITULO_FONTE_MAX = 48
#: Rótulo abaixo: fração da altura da célula (com teto e piso em px).
_ROTULO_ABAIXO = (0.16, 36, 96)
#: Rótulo à direita: fração da largura da célula.
_ROTULO_DIREITA = 0.38
_FONTE_MIN = 12


@functools.lru_cache(maxsize=64)
def _fonte(tamanho: int):
    try:
        return ImageFont.truetype(str(_FONTE), tamanho)
    except OSError:  # sem o arquivo: a vetorial do Pillow (sem acento, mas legível)
        return ImageFont.load_default(size=tamanho)


def _texto_que_cabe(draw, texto: str, largura: int, altura: int, maximo: int):
    """A maior fonte (até ``maximo``) em que ``texto`` cabe em largura × altura."""
    tamanho = max(_FONTE_MIN, min(maximo, int(altura * 0.7)))
    while tamanho >= _FONTE_MIN:
        fonte = _fonte(tamanho)
        x0, y0, x1, y1 = draw.textbbox((0, 0), texto, font=fonte)
        if x1 - x0 <= largura and y1 - y0 <= altura:
            return fonte
        tamanho -= 2
    raise CompositionError("caption_too_long")


def com_rotulos(contract: Contract) -> bool:
    return any(item.caption for item in contract.items)


def altura_automatica(width: int, columns: int, rows: int, *, title: bool, captions: str | None) -> int:
    """Altura quando o usuário não disse: a ÁREA DA IMAGEM de cada célula é quadrada.

    ``captions``: None, ``"below"`` ou ``"right"``. Com rótulo à direita, a célula
    fica mais baixa (a imagem ocupa só a parte esquerda); abaixo, ganha a faixa.
    """
    cell_w = width // max(1, columns)
    if captions == "right":
        cell_h = cell_w - round(cell_w * _ROTULO_DIREITA)
    elif captions == "below":
        cell_h = cell_w + _faixa_abaixo(cell_w)
    else:
        cell_h = cell_w
    return rows * cell_h + (TITULO_PX if title else 0)


def _faixa_abaixo(cell_h: int) -> int:
    frac, piso, teto = _ROTULO_ABAIXO
    return max(piso, min(teto, round(cell_h * frac)))


# ── Mosaico: linhas de altura variável ───────────────────────────────────────
#: Faixa do rótulo no mosaico: fixa, para os nomes saírem do mesmo tamanho na imagem toda.
_FAIXA_MOSAICO = 44
#: Altura da imagem ÷ largura que a divisão em linhas procura.
_PROPORCAO_MOSAICO = 0.8
#: Foto muito comprida não manda na linha: além disso ela sobra inteira na célula.
_ASPECTO_MIN, _ASPECTO_MAX = 0.4, 3.0


def _linhas_do_mosaico(aspects: list[float], width: int, padding: int) -> list[tuple[int, int]]:
    """[(quantas fotos, altura da foto)] por linha, na ordem dada e sem sobra na última.

    Cada linha ocupa a largura toda. Entre as divisões possíveis vale a que deixa as alturas
    mais parecidas entre si (programação dinâmica; são no máximo algumas dezenas de itens).
    """
    n = len(aspects)
    soma = [0.0]
    for aspect in aspects:
        soma.append(soma[-1] + aspect)
    alvo = math.sqrt(width * width * _PROPORCAO_MOSAICO / soma[-1])

    def altura(i: int, j: int) -> float:
        return (width - 2 * padding * (j - i)) / (soma[j] - soma[i])

    custo = [0.0] + [math.inf] * n
    corte = [0] * (n + 1)
    for j in range(1, n + 1):
        for i in range(j):
            h = altura(i, j)
            if h <= 0:
                continue
            total = custo[i] + math.log(h / alvo) ** 2
            if total < custo[j]:
                custo[j], corte[j] = total, i
    if not math.isfinite(custo[n]):
        raise CompositionError("invalid_slot")
    linhas, j = [], n
    while j:
        linhas.append((j - corte[j], max(1, round(min(altura(corte[j], j), width * _PROPORCAO_MOSAICO)))))
        j = corte[j]
    return linhas[::-1]


def _aspectos(items) -> list[float]:
    return [min(_ASPECTO_MAX, max(_ASPECTO_MIN, item.aspect or 1.0)) for item in items]


def altura_do_mosaico(width: int, items, *, padding: int, title: bool) -> int:
    """Altura natural do mosaico: a soma das linhas, com a faixa dos rótulos se houver."""
    faixa = _FAIXA_MOSAICO if any(item.caption for item in items) else 0
    linhas = _linhas_do_mosaico(_aspectos(items), width, padding)
    return sum(h + 2 * padding + faixa for _, h in linhas) + (TITULO_PX if title else 0)


def _celulas_do_mosaico(contract: Contract) -> dict[str, tuple[Box, Box | None]]:
    layout, p = contract.layout, contract.layout.padding
    faixa = _FAIXA_MOSAICO if com_rotulos(contract) else 0
    top = TITULO_PX if layout.title else 0
    aspects = _aspectos(contract.items)
    linhas = _linhas_do_mosaico(aspects, layout.width, p)
    # Altura diferente da natural (ele pediu um número): as linhas encolhem ou crescem juntas.
    natural = sum(h + 2 * p + faixa for _, h in linhas)
    result: dict[str, tuple[Box, Box | None]] = {}
    inicio = andado = 0
    for quantas, h in linhas:
        y1 = top + andado * (layout.height - top) // natural
        andado += h + 2 * p + faixa
        y2 = top + andado * (layout.height - top) // natural
        larguras = [aspect * h + 2 * p for aspect in aspects[inicio:inicio + quantas]]
        total, x = sum(larguras), 0.0
        for item, largura in zip(contract.items[inicio:inicio + quantas], larguras):
            x1, x2 = round(layout.width * x / total), round(layout.width * (x + largura) / total)
            x += largura
            imagem: Box = (x1 + p, y1 + p, x2 - p, y2 - p - faixa)
            rotulo: Box = (x1 + p, y2 - p - faixa, x2 - p, y2 - p)
            if imagem[0] >= imagem[2] or imagem[1] >= imagem[3]:
                raise CompositionError("invalid_slot")
            result[item.id] = (imagem, rotulo if item.caption else None)
        inicio += quantas
    return result


def _celulas(contract: Contract) -> dict[str, tuple[Box, Box | None]]:
    """item → (caixa da imagem, caixa do rótulo ou None)."""
    if contract.layout.mode == "mosaic":
        return _celulas_do_mosaico(contract)
    layout = contract.layout
    rows = math.ceil(len(contract.items) / layout.columns)
    top = TITULO_PX if layout.title else 0
    rotulos = com_rotulos(contract)
    result: dict[str, tuple[Box, Box | None]] = {}
    for index, item in enumerate(contract.items):
        row, col = divmod(index, layout.columns)
        x1 = col * layout.width // layout.columns
        x2 = (col + 1) * layout.width // layout.columns
        y1 = top + row * (layout.height - top) // rows
        y2 = top + (row + 1) * (layout.height - top) // rows
        imagem: Box = (x1, y1, x2, y2)
        rotulo: Box | None = None
        if rotulos and layout.caption_side == "right":
            corte = x2 - round((x2 - x1) * _ROTULO_DIREITA)
            imagem, rotulo = (x1, y1, corte, y2), (corte, y1, x2, y2)
        elif rotulos:
            corte = y2 - _faixa_abaixo(y2 - y1)
            imagem, rotulo = (x1, y1, x2, corte), (x1, corte, x2, y2)
        p = layout.padding
        imagem = (imagem[0] + p, imagem[1] + p, imagem[2] - p, imagem[3] - p)
        if rotulo is not None:
            rotulo = (rotulo[0] + p, rotulo[1], rotulo[2] - p, rotulo[3] - p // 2)
        if imagem[0] >= imagem[2] or imagem[1] >= imagem[3] or (
            rotulo is not None and (rotulo[0] >= rotulo[2] or rotulo[1] >= rotulo[3])
        ):
            raise CompositionError("invalid_slot")
        result[item.id] = (imagem, rotulo if item.caption else None)
    return result


def slots(contract: Contract, *, max_pixels: int) -> dict[str, Box]:
    layout = contract.layout
    if layout.width * layout.height > max_pixels:
        raise CompositionError("invalid_canvas")
    if layout.title and layout.height <= TITULO_PX:
        raise CompositionError("invalid_slot")
    return {item_id: caixas[0] for item_id, caixas in _celulas(contract).items()}


def _background(contract: Contract) -> Image.Image:
    layout = contract.layout
    canvas = Image.new("RGBA", (layout.width, layout.height), layout.background)
    color = "black" if sum(canvas.getpixel((0, 0))[:3]) >= 384 else "white"
    draw = ImageDraw.Draw(canvas)
    if layout.title:
        margem = layout.padding * 2
        fonte = _texto_que_cabe(draw, layout.title, layout.width - 2 * margem, TITULO_PX - margem, _TITULO_FONTE_MAX)
        draw.text((layout.width // 2, TITULO_PX // 2), layout.title, fill=color, anchor="mm", font=fonte)
    if com_rotulos(contract):
        captions = {item.id: item.caption for item in contract.items}
        for item_id, (_, caixa) in _celulas(contract).items():
            texto = captions.get(item_id)
            if not texto or caixa is None:
                continue
            x1, y1, x2, y2 = caixa
            if layout.caption_side == "right" and layout.mode == "grid":
                fonte = _texto_que_cabe(draw, texto, x2 - x1, min(y2 - y1, 72), 56)
                draw.text((x1, (y1 + y2) // 2), texto, fill=color, anchor="lm", font=fonte)
            else:
                fonte = _texto_que_cabe(draw, texto, x2 - x1, y2 - y1, 56)
                draw.text(((x1 + x2) // 2, (y1 + y2) // 2), texto, fill=color, anchor="mm", font=fonte)
    return canvas


def _apply(canvas: Image.Image, asset: Asset, slot: Box, item_id: str, *, na_base: bool = False) -> Placement:
    """``na_base``: encosta a imagem no fim da área (o rótulo abaixo fica colado nela)."""
    left, top, right, bottom = slot
    scale = min((right - left) / asset.image.width, (bottom - top) / asset.image.height)
    size = (
        min(right - left, max(1, round(asset.image.width * scale))),
        min(bottom - top, max(1, round(asset.image.height * scale))),
    )
    image = asset.image.resize(size, Image.Resampling.LANCZOS)
    x = left + (right - left - image.width) // 2
    y = bottom - image.height if na_base else top + (bottom - top - image.height) // 2
    box = (x, y, x + image.width, y + image.height)
    original = canvas.crop(box)
    visible = Image.alpha_composite(original, image)
    diff = ImageChops.difference(original.convert("RGB"), visible.convert("RGB"))
    red, green, blue = diff.split()
    mask = ImageChops.lighter(ImageChops.lighter(red, green), blue).point([0] + [255] * 255)
    count = mask.histogram()[255]
    if not count:
        raise CompositionError("invisible_item")
    canvas.paste(visible, (x, y))
    return Placement(
        item_id=item_id, asset_sha256=asset.sha256, pixel_sha256=asset.pixel_sha256,
        source=asset.source, url=asset.url, mime=asset.mime,
        asset_width=asset.size[0], asset_height=asset.size[1],
        box=box, coverage_sha256=sha256(mask.tobytes()).hexdigest(), visible_pixels=count,
    )


def render(contract: Contract, assets: dict[str, Asset], *, max_pixels: int):
    positions = slots(contract, max_pixels=max_pixels)
    if assets.keys() - positions.keys():
        raise CompositionError("unexpected_items")
    canvas = _background(contract)
    placements = []
    duplicates = set()
    for item_id, slot in positions.items():
        asset = assets.get(item_id)
        if asset is None:
            continue
        if asset.pixel_sha256 in duplicates and not contract.allow_duplicate_images:
            raise CompositionError("duplicate_image")
        placements.append(_apply(
            canvas, asset, slot, item_id,
            na_base=com_rotulos(contract) and (
                contract.layout.caption_side == "below" or contract.layout.mode == "mosaic"
            ),
        ))
        duplicates.add(asset.pixel_sha256)
    return canvas, tuple(placements)


def encode(canvas: Image.Image) -> bytes:
    stream = io.BytesIO()
    canvas.save(stream, format="PNG")
    return stream.getvalue()


def validate(
    data: bytes, receipt: Receipt, contract: Contract, assets: dict[str, Asset],
    *, operation_id: str, version: int, max_bytes: int, max_pixels: int,
) -> None:
    if (receipt.operation_id, receipt.version, receipt.sha256) != (
        operation_id, version, sha256(data).hexdigest()
    ):
        raise CompositionError("receipt_mismatch")
    final = decode_png(data, max_bytes=max_bytes, max_pixels=max_pixels)
    if final.size != (receipt.width, receipt.height):
        raise CompositionError("receipt_mismatch")
    expected, placements = render(contract, assets, max_pixels=max_pixels)
    if (
        not placements or placements != receipt.placements
        or final.size != expected.size or final.tobytes() != expected.tobytes()
    ):
        raise CompositionError("coverage_mismatch")
