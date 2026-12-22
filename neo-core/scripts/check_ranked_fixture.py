#!/usr/bin/env python3
"""S1–S3 com leitor real e gabarito manual. --baseline registra falhas sem ocultá-las.

Não mede tempo E2E e não usa modelo. Contexto Chromium descartável.
"""
import argparse
import asyncio
import json
import sys
from pathlib import Path
from urllib.parse import urljoin

import websockets


async def check_ranked(cdp_url, base_url, *, baseline=False, output=None):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from core.entrega.evidencia import Reading, normalize, prove

    root = Path(__file__).resolve().parents[1]
    reader = (root / 'core/entrega/reader.js').read_text()
    expected = json.loads((root / 'tests/replay/ranked/expected.json').read_text())
    results = []
    snapshots = {}

    def record(scene, field, wanted, actual):
        row = {'scene': scene, 'check': field, 'expected': wanted, 'actual': actual, 'pass': wanted == actual}
        results.append(row)
        print(('OK' if row['pass'] else 'FAIL') + f': {scene} {field}')

    async with websockets.connect(cdp_url, max_size=2**22) as ws:
        sequence = 0

        async def call(method, params, session=None):
            nonlocal sequence
            sequence += 1
            request = {'id': sequence, 'method': method, 'params': params}
            if session:
                request['sessionId'] = session
            await ws.send(json.dumps(request))
            while True:
                response = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))
                if response.get('id') == sequence:
                    if 'error' in response:
                        raise RuntimeError(response['error'])
                    return response.get('result', {})

        context = (await call('Target.createBrowserContext', {'disposeOnDetach': True}))['browserContextId']
        try:
            target = (await call('Target.createTarget', {'browserContextId': context, 'url': 'about:blank'}))['targetId']
            session = (await call('Target.attachToTarget', {'targetId': target, 'flatten': True}))['sessionId']

            async def evaluate(script):
                result = await call('Runtime.evaluate', {'expression': script, 'returnByValue': True}, session)
                if result.get('exceptionDetails'):
                    raise RuntimeError(result['exceptionDetails'])
                return result['result'].get('value')

            for scene in expected['dom'] + expected['items']:
                url = urljoin(base_url, scene['path'])
                navigation = await call('Page.navigate', {'url': url}, session)
                if navigation.get('errorText'):
                    raise RuntimeError(navigation['errorText'])
                for attempt in range(100):
                    try:
                        if await evaluate('location.href===' + json.dumps(url) + ' && document.readyState==="complete"'):
                            break
                    except RuntimeError:
                        pass  # Contexto destruído durante a navegação.
                    await asyncio.sleep(.05)
                else:
                    raise RuntimeError('Página sintética não carregou: ' + scene['id'])
                payload = await evaluate(reader + '''\nJSON.stringify({
                    url:location.href, ...__neoEvidencePayload(document.body,6000),
                    catalog:__neoReadCatalog(document.body,12000),
                    title:document.querySelector('h1')?.textContent,
                    offer:document.querySelector('[aria-label="Oferta selecionada"]')?.innerText || '',
                    selected:document.querySelector('select')?.selectedOptions[0]?.textContent,
                    next:document.querySelector('[rel="next"]')?.getAttribute('href')
                })''')
                data = json.loads(payload)
                data["text"] = data["evidence_text"]
                data["images"] = data["evidence_images"]
                if 'organic_count' in scene:
                    record(scene['id'], 'organic_count', scene['organic_count'], data['catalog'].get('count', 0))
                    record(scene['id'], 'certain', True, data['catalog']['certain'])
                    import re
                    keys = [url.rsplit('/', 1)[-1] for url in re.findall(r'⟦→([^⟧]+)⟧', data['catalog']['text'])]
                    record(scene['id'], 'organic_order', scene['organic_keys'], keys)
                    record(scene['id'], 'selected_sort', 'Preço crescente', data.get('selected'))
                    if scene.get('next'):
                        record(scene['id'], 'next', scene['next'], data.get('next'))
                    continue
                reading = Reading(data['url'], data['text'], 1, linked=True, images=tuple(data['images']))
                if scene['id'] != 'S3':
                    snapshots[scene['key']] = {'url':data['url'], 'evidence_text':data['text'],
                        'evidence_links':True, 'evidence_images':data['images'],
                        'fixture_title':data['title'], 'fixture_image':urljoin(base_url,scene['image'])}
                if scene.get('title'):
                    record(scene['id'], 'title_in_evidence', True, scene['title'] in data['text'])
                    record(scene['id'], 'evidence_title', scene['title'], data['evidence_title'])
                if scene['id'] in {'S3', 'S2-c'}:
                    search = json.loads(await evaluate(reader +
                        '\nJSON.stringify(__neoEvidencePayload(document.body,3500,{term:"Pix"}))'))
                    record(scene['id'], 'search_region', 'busca:pix', search['evidence_region'])
                    record(scene['id'], 'search_has_item_payment', True,
                           ('1.118' if scene['id'] == 'S3' else '949,90') in search['evidence_text']
                           and 'pix' in search['evidence_text'].lower()
                           and 'Menu ' not in search['evidence_text'])
                    if scene['id'] == 'S2-c':
                        from core.entrega.evidencia import pix_discount_only
                        search_reading = Reading(data['url'], search['evidence_text'], 2, linked=True)
                        record(scene['id'], 'search_pix_gap', scene['gap_or_discard'],
                               pix_discount_only(search_reading, data['url']))
                image_url = urljoin(base_url, scene['image'])
                try:
                    image = prove(reading, data['url'], 'imagem', {'valor': image_url}).value
                except ValueError:
                    image = None
                record(scene['id'], 'owned_image', image_url, image)
                # Descarte por esgotado será automático na F5; aqui prova só a entrada.
                if scene.get('gap_or_discard') == 'esgotado':
                    record(scene['id'], 'sold_out_in_evidence', True, 'Esgotado' in data['text'])
                    continue
                # Valor a tentar está declarado no gabarito, inclusive os negativos.
                attempts = scene.get('attempts') or ([scene['pix']] if scene.get('pix') else {
                    'c':['949,90'], 'percent':['949,90'], 'announced':['949,90'], 'boleto':['900,00'],
                    'offers':['949,90','899,00'], 'ambiguous':['1.000,00','1.100,00'],
                }.get(scene['key'], []))
                accepted = []
                errors = []
                for amount in attempts:
                    try:
                        excerpt = scene.get('excerpt') or ('R$ ' + amount + ' no Pix' if scene['key'] == 'ambiguous' else data['offer'])
                        prove(reading, data['url'], 'preco', {'valor':'R$ ' + amount, 'rotulo':'no Pix', 'trecho':excerpt})
                        accepted.append(amount)
                    except ValueError as exc:
                        errors.append(str(exc))
                record(scene['id'], 'pix_candidates', [scene['pix']] if scene.get('pix') else [], accepted)
                results[-1]['rejections'] = errors
                results[-1]['normalized_offer'] = normalize(data['offer'])
                if scene['key'] in {'c','percent'}:
                    import re
                    record(scene['id'], 'centavos_not_glued_to_percent', True,
                           bool(re.search(r'949,90(?!\d)', normalize(data['offer']))))
            split = json.loads(await evaluate(reader + """
                document.body.innerHTML = '<h1>Outra oferta</h1><h1><span id="productTitle">SSD</span></h1><div id="apex_desktop">' +
                    '<span class="a-price"><span class="a-price-symbol">R$</span>' +
                    '<span class="a-price-whole">1.082</span><span class="a-price-fraction">90</span>' +
                    '</span><span> no Pix</span><div>R$97375</div></div>';
                JSON.stringify(__neoEvidencePayload(document.body,6000))
            """))
            split_reading = Reading('https://store.test/ssd?offer=one', split['evidence_text'], 1, linked=True)
            split_price = {'valor': 'R$ 1.082,90', 'trecho': 'R$ 1.082,90 no Pix'}
            try:
                proven = prove(split_reading, split_reading.url, 'preco', split_price, price_type='pix').value
            except ValueError:
                proven = None
            record('S2-structured-cents', 'pix', split_price['valor'], proven)
            record('S2-structured-cents', 'unstructured_digits_preserved', True, 'R$97375' in split['evidence_text'])
            record('S2-structured-cents', 'item_page', True, split['evidence_item_page'])
            record('S2-structured-cents', 'nested_product_title', 'SSD', split['evidence_title'])
            accessible_price = await evaluate(reader + """
                document.body.innerHTML = '<span class="priceToPay"><span class="a-offscreen">R$ 949,90</span>' +
                    '<span class="a-price-whole">949<span class="a-price-decimal">,</span></span>' +
                    '<span class="a-price-fraction">90</span></span> 5% off à vista no Pix';
                __neoReadEvidence(document.body,6000)
            """)
            record('S2-structured-cents', 'accessible_price_confirmed_by_parts', 'R$ 949,90 5% off à vista no Pix', accessible_price)
            clipped = json.loads(await evaluate(reader + """
                document.body.innerHTML = '<a href="/ranked/item/related"><del>' +
                    '€'.repeat(50) + ' R$ 99,00 no Pix</del></a>';
                JSON.stringify(__neoReadEvidence(document.body,1500,{bytes:140,details:true}))
            """))
            record('S3-budget', 'byte_limit', True, len(clipped['text'].encode()) <= 140)
            record('S3-budget', 'truncated', True, clipped['cut'])
            record('S3-budget', 'balanced_markers', True,
                   '⟦/anterior⟧' in clipped['text'] and '⟦/→⟧' in clipped['text'])
        finally:
            await call('Target.disposeBrowserContext', {'browserContextId': context})
    from check_ranked_adapter import check_adapter
    check_adapter(expected, snapshots, record)
    report = {'mode':'baseline' if baseline else 'acceptance', 'results':results,
              'passed':sum(r['pass'] for r in results), 'failed':sum(not r['pass'] for r in results),
              'request_to_visible_s':None, 'model_used':False}
    if output:
        Path(output).write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({k:v for k,v in report.items() if k != 'results'}, ensure_ascii=False))
    if report['failed'] and not baseline:
        raise SystemExit(1)
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cdp-url', required=True)
    parser.add_argument('--base-url', default='http://127.0.0.1:8765')
    parser.add_argument('--baseline', action='store_true')
    parser.add_argument('--output')
    args = parser.parse_args()
    asyncio.run(check_ranked(args.cdp_url, args.base_url, baseline=args.baseline, output=args.output))
