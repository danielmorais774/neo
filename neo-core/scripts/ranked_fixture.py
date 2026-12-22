"""Cenas determinísticas da busca ranqueada. Gabaritos ficam em tests/replay/ranked.

Não importa o livro, o validador nem um modelo: a entrada é independente deles.
"""
from html import escape
from urllib.parse import parse_qs


ITEMS = {
    'a': ('SSD Alpha NVMe 1 TB', '<p>R$ \u200b1.118\u200b,89\u200b à vista no PIX</p>'),
    'b': ('SSD Beta NVMe 1 TB', '<p>R$ 1.299,00 em 10x</p><p><span>por R$ 1.169,10</span> <span>no Pix (10% de desconto)</span></p>'),
    'c': ('SSD Gamma NVMe 1 TB', '<p>R$ 949,90</p><p>5% off à vista no Pix</p>'),
    'd': ('SSD Delta NVMe 1 TB', '<p>R$ 1.179,00 no Pix</p><p>Esgotado</p><button>Avise-me</button>'),
    'e': ('SSD Epsilon NVMe 1 TB', '<p><del>R$ 1.500,00 no Pix</del></p><p>R$ 1.199,00 no Pix</p>'),
    'f': ('SSD Zeta NVMe 1 TB', '<p>R$ 1.209,00 no Pix</p>'),
    'siblings': ('SSD Irmãos NVMe 1 TB', '<p><span>R$ 90,00</span><span>, com 10% de desconto já aplicado,</span><span> no Pix</span></p>'),
    'digits': ('SSD Dígitos NVMe 1 TB', '<p>R$ <span>1</span> . <span>1 1 8</span> , <span>8 9</span> no Pix</p>'),
    'percent': ('SSD Percentual NVMe 1 TB', '<p>R$ 949,90 5% off no Pix</p>'),
    'announced': ('SSD Anúncio NVMe 1 TB', '<p>R$ 949,90 com 5% de desconto no Pix</p>'),
    'boleto': ('SSD Boleto NVMe 1 TB', '<p>R$ 900,00 no boleto</p><p>5% off no Pix</p>'),
    'offers': ('SSD Ofertas NVMe 1 TB', '<section data-offer="selected"><h2>Vendedor A</h2><p>R$ 949,90 no cartão</p><p>5% off no Pix</p></section><section data-offer="other"><h2>Vendedor B</h2><p>R$ 899,00 no Pix</p></section>'),
    'ambiguous': ('SSD Ambíguo NVMe 1 TB', '<p>R$ 1.000,00 no Pix</p><p>R$ 1.100,00 no Pix</p>'),
}


def card(key, title, price, *, sponsored=False):
    label = '<span>Patrocinado</span>' if sponsored else ''
    return (f'<article>{label}<a href="/ranked/item/{key}">{escape(title)} · '
            f'R$ {price} no PIX</a></article>')


def scene(path, query=''):
    """Retorna HTML ou None para deixar as rotas antigas intactas."""
    args = parse_qs(query)
    if path == '/ranked/list':
        ordered = args.get('sort') == ['price']
        paged = args.get('variant') == ['paged']
        page = args.get('page', ['1'])[0]
        suffix = '&variant=paged' if paged else ''
        controls = ('<label>Ordenar <select aria-label="Ordenação" onchange="location.href=this.value">'
                    f'<option value="/ranked/list?sort=relevance{suffix}" {"" if ordered else "selected"}>Relevância</option>'
                    f'<option value="/ranked/list?sort=price{suffix}" {"selected" if ordered else ""}>Preço crescente</option>'
                    '</select></label><a href="/ranked/empty">Categoria vazia</a>')
        ads = ''.join(card(k, f'SSD {k} NVMe 1 TB', p, sponsored=True)
                      for k, p in [('f', '1.209,00'), ('a', '1.118,89'), ('c', '949,90')])
        accessories = ''.join(card(f'accessory-{n}', f'Adaptador SATA acessório {n}', f'{10+n},00') for n in range(6))
        values = [('a', '1.118,89'), ('b', '1.169,10'), ('d', '1.179,00'), ('e', '1.199,00'), ('f', '1.209,00')]
        if not ordered:
            values.reverse()
        if paged:
            values = values[:2] if page == '1' else values[2:]
        cards = ''.join(card(k, ITEMS[k][0], p) for k, p in values)
        next_link = '<a rel="next" href="/ranked/list?sort=price&variant=paged&page=2">Próxima página</a>' if paged and page == '1' else ''
        return (f'<main><h1>SSDs NVMe 1 TB</h1>{controls}<p>Página {escape(page)}</p>'
                f'<section aria-label="Resultados">{ads}{accessories if page == "1" else ""}{cards}</section>{next_link}</main>')
    if path == '/ranked/empty':
        return '<main><h1>Categoria</h1><p>Nenhum produto encontrado</p><a href="/ranked/list?sort=price">Voltar</a></main>'
    heavy = path == '/ranked/heavy'
    key = 'a' if heavy else path.removeprefix('/ranked/item/')
    if not heavy and (not path.startswith('/ranked/item/') or key not in ITEMS):
        return None
    title, payment = ITEMS[key]
    image = f'<img src="/image/ranked-{key}.png" alt="{title}">'
    related = '<section aria-label="Relacionados"><h2>Relacionados</h2>' + card('related', 'Outro SSD', '1,00') + '</section>'
    if heavy:
        menu = '<nav>' + ''.join(f'<a href="/menu/{n}?q={"x" * 300}">Menu {n}</a>' for n in range(32)) + '</nav>'
        # Oferta lateral legítima, fora do main; a query da navegação identifica a oferta.
        return (menu + f'<main><h1>{title}</h1>{related}</main>'
                f'<aside aria-label="Oferta selecionada" data-offer="selected">{image}{payment}</aside>')
    return f'<main><h1>{title}</h1><section aria-label="Oferta selecionada">{image}{payment}</section>{related}</main>'
