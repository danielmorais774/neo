#!/usr/bin/env python3
"""Régua offline de diários: nunca chama modelo, navegador ou serviço externo.

python scripts/regua_ranqueada.py tests/replay/ranked/*.replay.json
python scripts/regua_ranqueada.py trace.md --export /tmp/recorte.replay.json
O export contém só eventos estruturais com identificadores substituídos.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import statistics
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


def canonical(url):
    p = urlsplit(url)
    return urlunsplit((p.scheme, p.netloc, p.path, urlencode(sorted(parse_qsl(p.query, keep_blank_values=True))), ''))


def seconds(clock):
    h, m, s = map(float, clock.split(':'))
    return h * 3600 + m * 60 + s


def read_trace(text):
    """Whitelist de dados exportáveis; nenhum pensamento, trecho, URL ou nota livre."""
    ids = {}

    def token(kind, value):
        key = kind, str(value)
        if key not in ids:
            ids[key] = f'{kind}-{sum(k[0] == kind for k in ids) + 1}'
        return ids[key]

    duration = re.search(r'^- duração: ([\d.]+)s', text, re.M)
    state = re.search(r'^- estado: \*\*(\w+)\*\*', text, re.M)
    finished_steps = re.search(r'^- passos: (\d+)', text, re.M)
    chunks = list(re.finditer(r'^## Passo (\d+)/(\d+) · ([\d:.]+)\s*$', text, re.M))
    first = seconds(chunks[0][3]) if chunks else None
    events = []
    accepted = set()
    gains_by_round = {
        int(match[1]): match[2] == 'sim'
        for match in re.finditer(r'^\*\*[\d:.]+ · ganho do livro na rodada (\d+)\*\*\n(sim|não)$', text, re.M)
    }
    for index, header in enumerate(chunks):
        body = text[header.end():chunks[index + 1].start() if index + 1 < len(chunks) else len(text)]
        # Recorta o Fim para não contar o resumo como prova da rodada.
        body = body.split('\n## Fim')[0]
        choice = re.search(r'^- escolheu: `(\w+)`\s*(.*)$', body, re.M)
        executed = re.search(r'^- ▶ `(\w+)` (.*?) → (.*)$', body, re.M)
        refusal = bool(re.search(r'^- ❌ \*\*recusado antes de tocar na página\*\*', body, re.M))
        args = {}
        if choice:
            try:
                args = json.loads(choice[2])
            except (ValueError, TypeError):
                pass
        action = choice[1] if choice else None
        receipt = executed[3] if executed else ''
        ok = receipt.startswith('ok') if executed else None
        url = args.get('url') if action == 'navigate' else None
        item = args.get('item') or {}
        gains = []
        if action == 'note' and ok and item.get('chave'):
            # Recibo positivo autoriza só os campos efetivamente aceitos.
            missing = receipt.split('Ainda falta conferir na página do item:', 1)
            if 'Item conferido' in receipt or len(missing) == 2:
                absent = set(re.findall(r'\b(nome|preco|imagem|link|estoque|vendedor)\b', missing[-1])) if len(missing) == 2 else set()
                for field, value in (item.get('campos') or {}).items():
                    if field not in absent:
                        gain = (token('item', canonical(item['chave'])), field, token('value', value.get('valor') if isinstance(value, dict) else value))
                        if gain not in accepted:
                            accepted.add(gain)
                            gains.append(list(gain))
        readings = list(dict.fromkeys(token('reading', rid) for rid in re.findall(r'reading_id=([\w-]+)', receipt + '\n' + body.split('- escolheu:')[-1])))
        elapsed = (seconds(header[3]) - first) % 86400
        events.append({
            'round': int(header[1]), 'elapsed_s': round(elapsed, 3), 'budget': int(header[2]),
            'action': action, 'executed': bool(executed), 'ok': ok, 'refused': refusal,
            'destination': token('url', canonical(url)) if url else None,
            'reading_ids': readings, 'accepted_field_gains': gains,
            # Leitura automática e cobertura não eram registradas integralmente.
            'ledger_gain': gains_by_round.get(index + 1),
            'confirmed_item': token('item', canonical(item['chave'])) if 'Item conferido' in receipt and item.get('chave') else None,
            'contract_ready': True if 'contrato cumprido' in receipt.lower() else None,
            'action_ms': int(re.search(r'· (\d+)ms', receipt)[1]) if re.search(r'· (\d+)ms', receipt) else None,
            'model_ms': int(m[1]) if (m := re.search(r'^- modelo: .*? · (\d+)ms', body, re.M)) else None,
        })
    return {'schema': 1, 'source': 'normalized_trace', 'duration_s': float(duration[1]) if duration else None,
            'state': state[1] if state else None, 'finished_steps': int(finished_steps[1]) if finished_steps else None,
            'request_to_visible_s': None, 'events': events}


def measure(data, *, no_gain_max=6, revisit_max=2):
    """Primeira intervenção apenas no prefixo comprovável, sem extrapolar o modelo."""
    events = data['events']
    destinations = {}
    seen_readings = set()
    repeated_readings = revisits = chosen_revisits = 0
    chosen_destinations = set()
    no_gain = 0
    progress_epoch = 0
    first_intervention = None
    unknown_gain = 0
    first_item = None
    for event in events:
        destination = event.get('destination')
        if destination:
            chosen_revisits += destination in chosen_destinations
            chosen_destinations.add(destination)
            visits = destinations.setdefault(destination, [])
            # Um ganho desconhecido invalida a certeza sobre visitas anteriores.
            if revisit_max and len(visits) >= revisit_max and visits[-1] == progress_epoch and first_intervention is None:
                first_intervention = {'round': event['round'], 'reason': 'revisita_sem_avanco'}
            if event.get('executed') and event.get('ok') is True:
                revisits += bool(visits)
                visits.append(progress_epoch)
        readings = set(event.get('reading_ids', []))
        repeated_readings += len(readings & seen_readings)
        seen_readings.update(readings)
        gain = event.get('ledger_gain')
        if gain is None:
            unknown_gain += 1
            no_gain = 0
            progress_epoch += 1
        elif gain:
            no_gain = 0
            progress_epoch += 1
        else:
            no_gain += 1
        if event.get('confirmed_item') and first_item is None:
            # Não há timestamp do recibo: a abertura da rodada é só limite inferior.
            first_item = {'round': event['round'], 'lower_bound_s': event.get('elapsed_s'), 'exact_s': None}
        reason = 'contrato_cumprido' if event.get('contract_ready') else 'sem_avanco' if no_gain_max and no_gain >= no_gain_max else None
        if reason and first_intervention is None:
            first_intervention = {'round': event['round'], 'reason': reason}
    decisions = [e for e in events if e.get('action')]
    return {
        'case': data.get('case'), 'state': data.get('state'), 'duration_s': data.get('duration_s'),
        'request_to_visible_s': data.get('request_to_visible_s'), 'rounds_opened': len(events),
        'decisions': len(decisions), 'executed_actions': sum(e['executed'] for e in events),
        'refusals_before_action': sum(e['refused'] for e in events),
        'failed_executed_actions': sum(e.get('ok') is False for e in events),
        'finished_steps': data.get('finished_steps'), 'navigation_revisits': revisits,
        'chosen_navigation_revisits': chosen_revisits,
        'decisions_without_action_or_refusal': sum(bool(e.get('action')) and not e['executed'] and not e['refused'] for e in events),
        'repeated_reading_ids': repeated_readings,
        'accepted_field_gains_lower_bound': sum(len(e.get('accepted_field_gains', [])) for e in events),
        'rounds_with_unknown_ledger_gain': unknown_gain, 'first_confirmed_item': first_item,
        'first_guard_intervention': first_intervention,
        'counterfactual_after_intervention': 'unknown',
    }


def summarize_e2e(records):
    """Amostra observada por cena/versão/modelo/superfície/cache, inclusive falhas.

    p90 usa nearest rank; desconhecidos não viram zero nem saem do denominador.
    Uma duração do job não substitui request_to_visible_s.
    """
    groups = {}
    labels = ('scene', 'version', 'model', 'surface', 'cache')
    for run in records:
        key = tuple(run.get(label) for label in labels)
        groups.setdefault(key, []).append(run)
    reports = []
    for key, runs in groups.items():
        result = dict(zip(labels, key))
        result.update(sample_size=len(runs), complete=0, partial=0, failed=0, outcome_unknown=0)
        for run in runs:
            outcome = run.get('outcome')
            result[outcome if outcome in {'complete','partial','failed'} else 'outcome_unknown'] += 1
        for metric in ('queue_s','execution_s','composition_s','request_to_visible_s','rounds'):
            values = sorted(run[metric] for run in runs if isinstance(run.get(metric), (int,float))
                            and not isinstance(run[metric],bool) and math.isfinite(run[metric]) and run[metric] >= 0)
            result[metric] = {'known':len(values),'unknown':len(runs)-len(values),
                              'p50':statistics.median(values) if values else None,
                              'p90':values[math.ceil(.9*len(values))-1] if values else None}
        correctness = [run['ranking_correct'] for run in runs if type(run.get('ranking_correct')) is bool]
        result['ranking'] = {'correct':sum(correctness),'incorrect':len(correctness)-sum(correctness),
                             'unknown':len(runs)-len(correctness)}
        reports.append(result)
    return reports


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('paths', type=Path, nargs='+')
    parser.add_argument('--export', type=Path)
    parser.add_argument('--no-gain-max', type=int, default=6)
    parser.add_argument('--revisit-max', type=int, default=2)
    parser.add_argument('--e2e', action='store_true', help='Agrega arrays de medições reais, sem inferir latência de replay')
    args = parser.parse_args()
    if args.export and len(args.paths) != 1:
        parser.error('--export exige exatamente um diário')
    if args.export and args.e2e:
        parser.error('--export não se aplica a medições E2E')
    if args.e2e:
        records = []
        for path in args.paths:
            records.extend(json.loads(path.read_text()))
        print(json.dumps(summarize_e2e(records), ensure_ascii=False, indent=2))
        return
    reports = []
    for path in args.paths:
        raw = path.read_text()
        data = json.loads(raw) if path.suffix == '.json' else read_trace(raw)
        if args.export:
            args.export.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n')
        reports.append(measure(data, no_gain_max=args.no_gain_max, revisit_max=args.revisit_max))
    print(json.dumps(reports, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
