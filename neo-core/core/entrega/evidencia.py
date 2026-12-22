"""E1: trechos vinculados ao item; nenhum fato nasce da narrativa do agente."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from decimal import Decimal
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit


_AMAZON_BR = {"amazon.com.br", "www.amazon.com.br"}
_AMAZON_DETAIL = re.compile(r"(/(?:[^/]+/)?dp/[A-Z0-9]{10})(?:/ref=sr_\d+_\d+)?/?$")


def amazon_detail_path(url: str) -> str | None:
    parts = urlsplit(url)
    match = _AMAZON_DETAIL.fullmatch(parts.path) if parts.hostname in _AMAZON_BR else None
    return match[1] if match else None


def canonical(url: str, base: str = "") -> str:
    p = urlsplit(urljoin(base, url))
    if p.scheme not in {"http", "https"} or not p.hostname or p.username:
        raise ValueError("link deve ser HTTP(S), sem credencial")
    # Só rastreadores conhecidos: query pode identificar outra oferta.
    query = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True)
             if not k.lower().startswith("utm_") and k.lower() not in {"gclid", "fbclid"}]
    path = amazon_detail_path(p.geturl()) or p.path.rstrip("/") or "/"
    return urlunsplit((p.scheme.lower(), p.netloc.lower(), path, urlencode(sorted(query)), ""))


_DIGIT_LETTER = re.compile(r"(?<=\d)(?=[^\W\d_])|(?<=[^\W\d_])(?=\d)")


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", str(text)).casefold()
    # Componentes animados inserem separadores de largura zero entre dígitos.
    text = "".join(c for c in text if unicodedata.category(c) != "Cf")
    text = "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c))
    # Cada preço termina em dois centavos, mesmo quando o DOM separa os dígitos.
    # Um número seguinte (por exemplo um percentual) fica separado.
    text = re.sub(r"(?<![\d.,])(?:\d(?:[ .]*\d)*)[ \t]*,[ \t]*\d[ \t]*\d",
                  lambda m: m[0].replace(" ", "").replace("\t", ""), text)
    # O mesmo separador invisível também era a ÚNICA fronteira entre o preço e
    # o rótulo: "R$ 1.118,89​​à vista" virava "89a vista", uma palavra
    # só, e nenhum trecho escrito com espaço casava (cd34a86c). Número e letra
    # nunca formam um token: os dois lados da comparação ganham o mesmo espaço.
    text = _DIGIT_LETTER.sub(" ", text)
    text = re.sub(r"r\$\s*(?=\d)", "r$", text)
    text = re.sub(r"\s*%\s*", "%", text)
    text = re.sub(r"(?<=\d)\s*[-−]\s*(?=\d)", "-", text)
    return " ".join(text.split())


def _skeleton(text: str) -> tuple[str, list[int]]:
    """O texto sem espaço e, para cada caractere, a posição dele no original."""
    chars, positions = [], []
    for i, c in enumerate(text):
        if not c.isspace():
            chars.append(c)
            positions.append(i)
    return "".join(chars), positions


def contains(text: str, needle: str) -> bool:
    """`needle` dentro de `text` (ambos normalizados), sem depender de espaço."""
    n = _skeleton(needle)[0]
    return bool(n) and n in _skeleton(text)[0]


def locate(needle: str, text: str, *, bounded: bool = True) -> list[tuple[int, int]]:
    """Ocorrências de `needle` em `text` (ambos normalizados) como (início, fim) em `text`.

    Espaço não é prova. A mesma linha chega ao modelo colada pelo texto da
    evidência ("89à vista"), espaçada pela tela e pelo `extract`
    ("R$ 1 . 1 1 8 , 8 9 à vista") ou do jeito que ele a reescreve; exigir uma
    grafia que nenhuma ferramenta mostra recusou o mesmo preço seis vezes
    (cd34a86c). A borda continua exigindo fronteira de palavra NO TEXTO DA
    PÁGINA, para "100,00" não casar dentro de "1.100,00" nem "pix" em "pixel".
    """
    n = _skeleton(needle)[0]
    if not n:
        return []
    s, positions = _skeleton(text)
    found = []
    start = s.find(n)
    while start != -1:
        a, b = positions[start], positions[start + len(n) - 1] + 1
        if not bounded or ((a == 0 or not (n[0].isalnum() and text[a - 1].isalnum()))
                           and (b == len(text) or not (n[-1].isalnum() and text[b].isalnum()))):
            found.append((a, b))
        start = s.find(n, start + 1)
    return found


MONEY = re.compile(r"(?:r\$\s*)?(\d{1,3}(?:\.\d{3})+|\d+),(\d{2})(?!\d)", re.I)
CASH = re.compile(r"\b(?:pix|a vista|boleto)\b")
INSTALLMENT = re.compile(r"\b\d+\s*[x×]\s*(?:de\s*)?")


_PIX = r"(?:(?:a vista\s+)?(?:no|via|por|com|pelo)\s+pix|pix\b)"
_PIX_SUFFIX = re.compile(
    r"^\s*[,:(]?\s*(?:(?:com\s+)?\d+(?:[.,]\d+)?%\s*de desconto ja aplicad[oa]\s*[,)]?\s*"
    r"|-\s*\d+(?:[.,]\d+)?%\s*)?" + _PIX + r"\b"
)
_PIX_PREFIX = re.compile(r"\b" + _PIX + r"\s*[:=-]\s*$")
_PIX_DISCOUNT = re.compile(
    r"(?<![\d,.])(\d{1,2}(?:[,.]\d+)?|100)%\s*(?:off|de desconto)\b"
    r"(?!\s+ja aplicad[oa])[^.!?;]{0,70}\b(?:no|pelo|via)\s+pix\b"
)
_SELLER_LINE = re.compile(r"^\s*(?:vendido\s+por|vendedor\b)", re.I | re.M)


def _pix_context(text: str, match: re.Match) -> bool:
    before, after = text[:match.start()], text[match.end():]
    if re.search(r"\b\d+\s*[x×]\s*(?:de\s*)?$", before) or re.match(r"\s+em\s+\d+\s*[x×]\b", after):
        return False
    return bool(_PIX_SUFFIX.match(after) or _PIX_PREFIX.search(before))


def multiple_sellers(text: str) -> bool:
    # O leitor atual não associa variantes de vendedor a blocos independentes.
    # Na dúvida, só uma leitura da oferta isolada pode confirmar o preço Pix.
    sellers = {normalize(line) for line in text.splitlines() if _SELLER_LINE.match(line)}
    return len(sellers) > 1


def pix_discount_only(reading: Reading, key: str) -> str:
    """Percentual observado, sem valor Pix explícito do próprio item."""
    texts = [normalize(t) for owner, t in segments(reading, exclude_previous=True) if owner == key]
    if any(_pix_context(text, m) for text in texts for m in MONEY.finditer(text)):
        return ""
    discounts = {m[1] for text in texts for m in _PIX_DISCOUNT.finditer(text)}
    if len(discounts) == 1:
        return f"a página anuncia {discounts.pop()}% off no Pix sem mostrar o valor"
    return ""


def price(text: str) -> Decimal:
    matches = list(MONEY.finditer(normalize(text)))
    if len(matches) != 1:
        raise ValueError("preço exige um valor com centavos")
    m = matches[0]
    return Decimal(m[1].replace(".", "") + "." + m[2])


@dataclass(frozen=True)
class Reading:
    url: str
    text: str
    step: int
    tab: str = ""
    at: str = ""
    # Só o leitor pode declarar que marcou todos os links. Texto antigo falha fechado.
    linked: bool = False
    from_start: bool = False
    images: tuple = ()
    reading_id: str = ""
    region: str = "document"
    catalog: dict | None = None
    title: str = ""
    truncated: bool = False
    item_page: bool = False

    def __post_init__(self):
        if not self.at:
            object.__setattr__(self, "at", datetime.now(timezone.utc).isoformat())


@dataclass(frozen=True)
class Evidence:
    value: str
    excerpt: str
    label: str
    url: str
    key: str
    step: int
    tab: str
    at: str
    source: str

    def dict(self):
        return asdict(self)


def segments(reading: Reading, *, exclude_previous: bool = False):
    """Cada caractere tem dono. Marcador truncado nunca vira texto da página."""
    owner = canonical(reading.url)
    pos = 0
    stack = [owner]
    previous = 0
    for marker in re.finditer(r"⟦→([^⟧]+)⟧|⟦/→⟧|⟦anterior⟧|⟦/anterior⟧|⟦regiao⟧", reading.text):
        if not (exclude_previous and previous):
            yield stack[-1], reading.text[pos:marker.start()]
        if marker[1]:
            try:
                stack.append(canonical(marker[1], reading.url))
            except ValueError:
                stack.append("")
        elif marker[0] == "⟦anterior⟧":
            previous += 1
        elif marker[0] == "⟦/anterior⟧":
            previous = max(0, previous - 1)
        elif marker[0] == "⟦regiao⟧":
            pass
        elif len(stack) > 1:
            stack.pop()
        else:
            raise ValueError("fronteira de link inválida")
        pos = marker.end()
    tail = reading.text[pos:]
    if "⟦" not in tail and not (exclude_previous and previous):
        yield stack[-1], tail


def prove(reading: Reading, key: str, field: str, raw: dict, *, price_type="a_vista") -> Evidence:
    if not isinstance(raw, dict):
        raise ValueError(f"{field}: campo exige valor e trecho")
    if not reading.linked:
        raise ValueError("o leitor não marcou as fronteiras de link; releia com o leitor atualizado")
    key = canonical(key, reading.url)
    if field == "imagem":
        value = canonical(str(raw.get("valor") or ""), reading.url)
        for img in reading.images:
            if canonical(img.get("url", ""), reading.url) == value and canonical(img.get("owner", ""), reading.url) == key:
                return Evidence(value, str(img.get("label") or "imagem") + ": " + value, "imagem", canonical(reading.url),
                                key, reading.step, reading.tab, reading.at,
                                "pagina_do_item" if key == canonical(reading.url) else "lista")
        raise ValueError("imagem não consta nos atributos do item lidos pelo código")
    excerpt = str(raw.get("trecho") or "").strip()
    value = str(raw.get("valor") or "").strip()
    label = str(raw.get("rotulo") or "").strip()
    if not excerpt or not value:
        raise ValueError(f"{field}: valor e trecho são obrigatórios")
    current_only = field in {"preco", "parcelado"}
    own_segments = [t for owner, t in segments(reading, exclude_previous=current_only) if owner == key]
    strict_pix = field == "preco" and price_type != "parcelado" and (
        price_type == "pix" or bool(re.search(r"\bpix\b", normalize(label or excerpt)))
    )
    if strict_pix and multiple_sellers("\n".join(own_segments)):
        raise ValueError("preço Pix ambíguo entre vendedores; leia a oferta selecionada")
    owned = [normalize(t) for t in own_segments]
    if strict_pix and len({price(m.group()) for text in owned for m in MONEY.finditer(text)
                           if _pix_context(text, m)}) > 1:
        raise ValueError("mais de um valor Pix na leitura; leia a oferta selecionada")
    needle = normalize(excerpt)
    occurrences = [(text, a, b) for text in owned for a, b in locate(needle, text)]
    if not occurrences:
        # O motivo certo é o que diz ao modelo o que fazer: "dentro de outro
        # link" mandava procurar outro item quando o trecho nem estava na leitura.
        if any(locate(needle, normalize(t)) for owner, t in segments(reading) if owner != key):
            raise ValueError(f"{field}: trecho dentro de link para outro item")
        if current_only and any(locate(needle, normalize(t)) for owner, t in segments(reading) if owner == key):
            raise ValueError(f"{field}: trecho é o valor riscado (anterior), não o vigente")
        raise ValueError(f"{field}: trecho ausente da leitura {reading.reading_id or 'atual'}".rstrip())
    if current_only:
        # Dinheiro se compara pelo VALOR: "R$ 1.118,89" e "1.118,89" são o mesmo
        # número, e o símbolo não muda o que a página prova.
        amount_in_value = price(value)
        if not any(price(m.group()) == amount_in_value for m in MONEY.finditer(needle)):
            raise ValueError(f"{field}: valor não aparece no trecho vinculado")
    elif not contains(needle, normalize(value)):
        raise ValueError(f"{field}: valor não aparece no trecho vinculado")
    if field in {"preco", "parcelado"} and label and not contains(needle, normalize(label)):
        raise ValueError(f"{field}: rótulo não aparece no trecho")
    if field in {"preco", "parcelado"}:
        amount = price(value)
        # O contexto do PRÓPRIO valor, sem aceitar um PIX do outro lado do parágrafo.
        prices = list(MONEY.finditer(needle))
        target = [m for m in prices if price(m.group()) == amount]
        if len(target) != 1:
            raise ValueError(f"{field}: trecho de preço ambíguo")
        m = target[0]
        before, after = needle[:m.start()], needle[m.end():]
        if re.search(r"\bde\s*(?:r\$\s*)?$", before) and not INSTALLMENT.search(before):
            raise ValueError("preço riscado (de) não é o preço vigente")
        if field == "parcelado" or price_type == "parcelado":
            if not INSTALLMENT.search(before):
                raise ValueError("preço parcelado exige número de parcelas")
        elif strict_pix:
            if not _pix_context(needle, m):
                raise ValueError(pix_discount_only(reading, key) or "preço Pix exige valor explicitamente vinculado ao Pix")
        elif not CASH.search(needle) or INSTALLMENT.search(before):
            raise ValueError("preço à vista exige rótulo PIX, à vista ou boleto junto ao valor")
        # Mais de um valor exige um trecho menor: não associar o rótulo errado.
        if len(prices) != 1:
            raise ValueError("use um trecho com um único preço e seu rótulo")
        # O agente não pode remover o "de" do trecho, nem recortar 100 de 1.100.
        def valid_context(text, a, b) -> int | None:
            # A posição do valor é a do PRÓPRIO texto da página: o trecho pode ter
            # espaços que a página não tem, e vice-versa.
            hits = [h for h in MONEY.finditer(text[a:b]) if price(h.group()) == amount]
            if len(hits) != 1:
                return None
            offset = a + hits[0].start()
            prefix = text[:offset]
            if re.search(r"\bde\s*(?:r\$\s*)?$", prefix) and not INSTALLMENT.search(prefix[-30:]):
                return None
            if offset and text[offset-1] in "0123456789.,":
                return None
            return offset
        offsets = [(text, offset) for text, a, b in occurrences
                   if (offset := valid_context(text, a, b)) is not None]
        if not offsets:
            raise ValueError("o contexto da página mostra preço riscado ou número recortado")
        if strict_pix and not any((page_amount := MONEY.match(text, offset)) and _pix_context(text, page_amount)
                                  for text, offset in offsets):
            raise ValueError("o contexto da página não confirma preço Pix vigente")
    return Evidence(value, excerpt, label, canonical(reading.url), key, reading.step,
                    reading.tab, reading.at, "pagina_do_item" if key == canonical(reading.url) else "lista")
