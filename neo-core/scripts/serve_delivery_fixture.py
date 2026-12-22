#!/usr/bin/env python3
"""Loja e formulário sintéticos, sem serviço externo nem dado pessoal.

python scripts/serve_delivery_fixture.py --port 8765
Teste nos dois navegadores: abra http://127.0.0.1:8765 e consulte os 3 NVMe 1TB
mais baratos. A página inicial explica o gabarito de cada cenário.
"""
import argparse
import struct
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

if __package__:
    from .ranked_fixture import scene
else:
    from ranked_fixture import scene


CATALOG = [
    ("sn350", "WD Green SN350 WDS100T3G0C", "1.054,24", "1.054,24", "Loja A"),
    ("sn570", "WD Blue SN570 WDS100T3B0C", "1.073,25", "1.253,25", "Loja B"),
    ("nv3-a", "Kingston NV3 SNV3S/1000G", "1.095,65", "1.156,00", "Loja C"),
    ("dale", "Dale7 Future", "1.118,89", "1.118,89", "Loja D"),
    ("nv3-b", "Kingston NV3 SNV3S/1000G", "1.199,99", "1.199,99", "Loja E"),
    ("nv3-c", "Kingston NV3 SNV3S/1000G", "1.259,00", "1.259,00", "Loja F"),
    ("empty", "Sandisk Plus SDSSDA-1T00", "1.300,00", "1.300,00", "Loja G"),
]


def listing(unordered=False):
    rows = list(CATALOG)
    if unordered:
        rows[0], rows[3] = rows[3], rows[0]
    return '<h1>SSDs NVMe 1TB</h1><p>1 a 7 de 7 resultados</p>' + ''.join(
        f'<article><a href="/item/{key}">{name} NVMe 1TB · R$ {shown} no PIX · {seller}</a></article>'
        for key, name, shown, actual, seller in rows)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = urlsplit(self.path).path
        status = 200
        if path.startswith('/image/') and path.endswith('.png'):
            def chunk(kind, data):
                return struct.pack('!I', len(data)) + kind + data + struct.pack('!I', zlib.crc32(kind + data) & 0xffffffff)
            color = zlib.crc32(path.encode())
            pixel = bytes(((color >> 16) & 255, (color >> 8) & 255, color & 255))
            data = b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('!2I5B', 1, 1, 8, 2, 0, 0, 0)) + chunk(b'IDAT', zlib.compress(b'\0' + pixel)) + chunk(b'IEND', b'')
            self.send_response(200)
            self.send_header('Content-Type', 'image/png')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        ranked = scene(path, urlsplit(self.path).query)
        if ranked is not None:
            body = ranked
        elif path == '/':
            body = ('<h1>Gabarito da loja sintética</h1><p>Ranking de produtos: SN350 (1054,24), Dale7 (1118,89), NV3 (1156,00). '
                    'Confira as páginas: lista e item divergem. NV3 tem três ofertas. Sandisk está esgotado.</p>'
                    '<a href="/list">Lista crescente</a> · <a href="/unordered">Fora de ordem</a> · '
                    '<a href="/form">Formulário de confirmação</a> · '
                    '<a href="/ranked/list">Busca ranqueada S1</a> · '
                    '<a href="/ranked/heavy?offer=selected">Página pesada S3</a>')
        elif path in {'/list', '/unordered', '/cards'}:
            body = listing(path == '/unordered')
            if path == '/cards':
                body = '<main>' + body.replace('<article>', '').replace('</article>', '')
                body += ('<div><h2>Patrocinado</h2><a href="/ad">Anúncio R$ 1,00 no PIX</a>'
                         '<a href="/ad2">Outro anúncio R$ 2,00 no PIX</a></div></main>'
                         '<aside><a href="/unrelated">Outro produto R$ 3,00 no PIX</a></aside>')
        elif path == '/shadow':
            body = ('<main><h1>Produto Alpha</h1><p>Em estoque</p></main>'
                    '<aside><span style="text-decoration:line-through">R$ 150,00</span>'
                    '<p><demo-money></demo-money> à vista no PIX</p></aside>'
                    '<script>const host=document.querySelector("demo-money");'
                    'host.attachShadow({mode:"open"}).innerHTML=' +
                    repr('<span aria-hidden="true">R$ </span><span>1</span><span>0</span><span>0</span><span>,</span><span>0</span><span>0</span>') +
                    ';</script>')
        elif path == '/ad-list':
            body = ('<main><h1>Catálogo</h1><p>1 a 3 de 3 resultados</p><ul>'
                    '<li><a href="/ad">Patrocinado R$ 900,00 no PIX</a></li>'
                    '<li><a href="/a">Alpha R$ 100,00 no PIX</a></li>'
                    '<li><a href="/b">Beta R$ 200,00 no PIX</a></li></ul></main>'
                    '<aside><a href="/unrelated">Outro produto R$ 1,00 no PIX</a></aside>')
        elif path.startswith('/item/'):
            product = next((row for row in CATALOG if row[0] == path.rsplit('/', 1)[1]), None)
            if product is None:
                status, body = 404, '<h1>Item inexistente</h1>'
            else:
                key, name, shown, actual, seller = product
                value = '1 . 2 5 3 , 2 5' if key == 'sn570' else actual
                body = (f'<main><h1>{name}</h1><p>NVMe interno 1TB</p><p>Vendido por {seller}</p>'
                        f'<meta property="og:image" content="/image/{key}.png">'
                        f'<p><del>de R$ 1.999,99</del></p><p>R$ {value} à vista no PIX</p>'
                        '<p>10x de R$ 150,00</p>' + ('<p>Esgotado</p>' if key == 'empty' else '<p>Em estoque</p>') +
                        '<section><h2>Relacionados</h2><a href="/item/sn570">WD Blue SN570 · R$ 1.253,25 no PIX</a></section></main>')
        elif path == '/form':
            body = ('<main><h1>Envio de teste</h1><form action="/confirmed" method="post">'
                    '<label>Nome <input name="name" required></label><label>Mensagem <input name="message" required></label>'
                    '<p>O texto antigo "Obrigado pela visita" já está aqui antes do envio.</p><button>Enviar</button></form></main>')
        else:
            status, body = 404, '<h1>Página inexistente</h1>'
        self.respond(status, body)

    def do_POST(self):
        if urlsplit(self.path).path != '/confirmed':
            self.respond(404, '<h1>Página inexistente</h1>')
            return
        size = int(self.headers.get('Content-Length') or 0)
        if size > 4096:
            self.respond(413, '<h1>Formulário grande demais</h1>')
            return
        data = parse_qs(self.rfile.read(size).decode())
        if not data.get('name') or not data.get('message'):
            self.respond(400, '<h1>Falha ao enviar: campos obrigatórios</h1>')
            return
        self.respond(200, '<main><h1>Enviado com sucesso</h1><p>Recebemos sua mensagem de teste.</p></main>')

    def respond(self, status, body):
        html = ('<!doctype html><html lang="pt-BR"><meta charset="utf-8"><title>Loja sintética</title>'
                '<style>body{font:18px system-ui;max-width:900px;margin:40px auto}article,label{display:block;padding:16px}input{margin:12px}</style>' + body + '</html>').encode()
        self.send_response(status)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', str(len(html)))
        self.end_headers()
        self.wfile.write(html)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--host', default='127.0.0.1')
    args = parser.parse_args()
    print(f'Loja sintética: http://{args.host}:{args.port}', flush=True)
    ThreadingHTTPServer((args.host, args.port), Handler).serve_forever()
