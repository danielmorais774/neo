#!/usr/bin/env python3
"""Verifica o leitor em Chromium real, num contexto descartável.

Uso: .venv/bin/python scripts/check_delivery_reader.py --cdp-url ws://127.0.0.1:PORT/devtools/browser/ID
Não usa modelo nem altera as abas existentes.
"""
import argparse
import asyncio
import json
from pathlib import Path

import websockets


def card(key, amount, *, wrapper=''):
    content = f'<a href="https://store.test/{key}">{key} R${amount},00 no PIX</a>'
    return f'<{wrapper}>{content}</{wrapper}>' if wrapper else content


async def check(cdp_url):
    reader = (Path(__file__).resolve().parents[1] / 'core/entrega/reader.js').read_text()
    ordinary = card('alpha', 100) + card('beta', 200) + card('gamma', 300)
    scenes = [
        ('links irmãos', '<main>' + ordinary + '</main>', True, 3),
        ('cartões em div', '<div>' + ''.join(card(k, n, wrapper='div') for k, n in [('alpha', 100), ('beta', 200)]) + '</div>', True, 2),
        ('lista semântica', '<ul>' + ''.join(card(k, n, wrapper='li') for k, n in [('alpha', 100), ('beta', 200)]) + '</ul>', True, 2),
        ('publicidade e menu', '<nav>' + card('menu', 1) + '</nav><main>' + ordinary +
         '<div><h2>Patrocinado</h2>' + card('advert', 2) + card('advert2', 3) + '</div></main><aside>' + card('sidebar', 4) + '</aside>', True, 3),
        ('rótulo fora do link', '<main>' + ordinary + '<div><span>Patrocinado</span>' + card('advert', 2) + '</div></main>', True, 3),
        ('grades concorrentes', '<main><section>' + ordinary + '</section><section>' + card('delta', 400) + card('epsilon', 500) + '</section></main>', False, 3),
        ('bloco não individualizado', '<main>' + ordinary + '<div>' + card('delta', 400) + card('epsilon', 500) + '</div></main>', False, 3),
        ('sem censo', '<main><h1>Alpha</h1><p>R$100,00 no PIX</p></main>', False, 0),
        ('corte de orçamento', '<main>' + ordinary + '</main>', False, 3),
    ]
    async with websockets.connect(cdp_url) as ws:
        sequence = 0

        async def call(method, params, session=None):
            nonlocal sequence
            sequence += 1
            request = {'id': sequence, 'method': method, 'params': params}
            if session:
                request['sessionId'] = session
            await ws.send(json.dumps(request))
            while True:
                result = json.loads(await ws.recv())
                if result.get('id') == sequence:
                    if 'error' in result:
                        raise RuntimeError(result['error'])
                    return result.get('result', {})

        context = (await call('Target.createBrowserContext', {'disposeOnDetach': True}))['browserContextId']
        try:
            target = (await call('Target.createTarget', {'browserContextId': context, 'url': 'about:blank'}))['targetId']
            session = (await call('Target.attachToTarget', {'targetId': target, 'flatten': True}))['sessionId']
            for name, html, certain, count in scenes:
                limit = 120 if name == 'corte de orçamento' else 12000
                script = 'document.body.innerHTML=' + json.dumps(html) + ';\n' + reader
                script += f'\nJSON.stringify(__neoReadCatalog(document.body,{limit}))'
                response = await call('Runtime.evaluate', {'expression': script, 'returnByValue': True}, session)
                assert not response.get('exceptionDetails'), response.get('exceptionDetails')
                actual = json.loads(response['result']['value'])
                assert actual['certain'] is certain and actual.get('count', 0) == count, (name, actual)
                assert all('/' + key + '⟧' not in actual['text'] for key in ['advert', 'advert2', 'menu', 'sidebar']), name
                print('OK: ' + name)
        finally:
            await call('Target.disposeBrowserContext', {'browserContextId': context})


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cdp-url', required=True)
    parser.add_argument('--ranked', action='store_true', help='Também executa S1–S3 da busca ranqueada')
    parser.add_argument('--base-url', default='http://127.0.0.1:8765')
    parser.add_argument('--baseline', action='store_true', help='Registra falhas conhecidas de S1–S3 sem sair com erro')
    parser.add_argument('--output', help='JSON com medidas de S1–S3')
    args = parser.parse_args()
    asyncio.run(check(args.cdp_url))
    if args.ranked:
        from check_ranked_fixture import check_ranked
        asyncio.run(check_ranked(args.cdp_url, args.base_url, baseline=args.baseline, output=args.output))
