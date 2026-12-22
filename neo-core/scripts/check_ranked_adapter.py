"""Casos R1/R4 do gabarito contra o adaptador real, sem modelo."""
from dataclasses import replace
from datetime import datetime, timedelta, timezone


def check_adapter(expected, snapshots, record):
    from core.entrega.adapter import DeliverySession
    from core.entrega.contrato import parse_contract

    for index, case in enumerate(expected['contracts']):
        contract = parse_contract({'tipo':'coleta', 'campos':['nome'], 'onde':['loja.test'], 'restricoes':case['input']})
        record(f'R1-{index}', 'restrictions', case['expected'], contract.restricoes)

    cases = {row['key']:row for row in expected['items'] if row['id'] != 'S3'}
    for case in expected['lifecycle']:
        session = DeliverySession({'tipo':'coleta', 'quantidade':2, 'campos':['nome','preco','link','imagem']})
        ids = {}
        errors = []
        seen_notes = set()
        duplicate_unchanged = []
        expired_rejected = False
        def fingerprint():
            return sorted((candidate.key, field, proof.value, proof.source)
                          for candidate in session.ledger.candidates.values()
                          for field in ['nome','preco','link','imagem']
                          if (proof := candidate.current(field)) is not None)
        for step, operation in enumerate(case['operations'], 1):
            op = operation['op']
            if op == 'read':
                data = snapshots[operation['key']]
                ids[operation['reading']] = session.read(data, tab=operation['tab'], step=step)
            elif op == 'close':
                # O driver marca a aba morta; não remove provas do DeliverySession.
                continue
            elif op == 'expire':
                rid = ids[operation['reading']]
                if rid in session.history:
                    session.history[rid] = replace(session.history[rid], at=(datetime.now(timezone.utc)-timedelta(days=1)).isoformat())
            elif op == 'note':
                key = operation['key']
                data = snapshots[key]
                fields = {'nome':{'valor':data['fixture_title'],'trecho':data['fixture_title']},
                          'imagem':{'valor':data['fixture_image']}}
                if cases[key].get('pix'):
                    fields['preco']={'valor':'R$ '+cases[key]['pix'],'rotulo':'no Pix','trecho':cases[key]['excerpt']}
                item = {'chave':data['url'],'reading_id':ids[operation['reading']],'campos':fields}
                try:
                    note_key = (key,item['reading_id'])
                    before = fingerprint()
                    error = session.observe(item,tab='A')
                    if note_key in seen_notes:
                        duplicate_unchanged.append(not error and fingerprint() == before)
                    seen_notes.add(note_key)
                    errors.extend(error)
                except ValueError as exc:
                    errors.append(str(exc))
                    if 'expired' in case['id']:
                        expired_rejected = True
            elif op == 'reopen':
                data = {**snapshots[operation['key']], 'evidence_region':operation['region']}
                session.read(data,tab='recovery',step=step)
        by_key = {candidate.key:candidate for candidate in session.ledger.candidates.values()}
        a = by_key.get(snapshots['a']['url'])
        accepted_a = bool(a and all(a.current(field) for field in ['nome','preco','link','imagem']))
        record(case['id'], 'other_item_preserved', True, accepted_a)
        if 'expired' in case['id']:
            record(case['id'], 'expired_requires_reread', True, expired_rejected)
        else:
            ambiguous = by_key.get(snapshots['ambiguous']['url'])
            accepted_ambiguous = bool(ambiguous and all(ambiguous.current(field) for field in ['nome','link','imagem']))
            record(case['id'], 'closed_reading_retained', True, accepted_ambiguous)
            record(case['id'], 'duplicate_note_idempotent', True, bool(duplicate_unchanged) and all(duplicate_unchanged))
        if errors:
            # Apenas dados sintéticos; nenhuma página de usuário participa desta execução.
            print(case['id'] + ': ' + '; '.join(errors))
