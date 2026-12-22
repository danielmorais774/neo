import { useCallback, useEffect, useState } from 'react';
import Icon from './ui/Icon';
import { minutes as fmtMin, reasonLabel } from './presenceShared';

/*
 * Cartão "Rotina observada" da tela Presença (V4, docs/presence-attention-plan.md §20.7).
 * Backend: GET /api/v1/presence/observed (neo-core/core/presence/observed_store.py).
 *
 * EM SOMBRA: o Neo não pergunta nada ainda. A tela mostra as saídas ≥ 20 min que
 * o rollup diário tirou do log, e os padrões que o detector acha nelas. A pergunta
 * ("é alguma rotina?") só liga com ≥ ask_after_days dias observados.
 */

interface Pattern {
  id: string;
  day_class: string;
  label: string;
  kind: 'away' | 'sleep';
  start: string;
  end: string;
  minutes: number;
  occurrences: number;
  class_days: number;
  ratio: number;
  status: 'candidate' | 'forming' | 'covered' | 'dismissed';
  covered_by: string | null;
  days: string[];
}

interface Observed {
  today: string;
  tz: string;
  day_starts_h: number;
  data_days: number;
  first_day: string | null;
  ask_after_days: number;
  ask_ready: boolean;
  last_rollup: string | null;
  rollup: { absences: number; days: number; error?: string } | null;
  settings: {
    absence_min_min: number;
    absence_merge_gap_min: number;
    cluster_min: number;
    min_occurrences: number;
    min_ratio: number;
    lookback_weeks: number;
    day_min_known_min: number;
  };
  patterns: Pattern[];
  days: { day: string; known_min: number; away_min: number; observed: boolean }[];
  absences: { start: string; end: string; minutes: number; reason: string; day: string; sleep: boolean }[];
}

const STATUS_LABEL: Record<Pattern['status'], string> = {
  candidate: 'candidato',
  forming: 'se formando',
  covered: 'já é rotina',
  dismissed: 'recusado',
};

interface Props {
  api: <T>(url: string) => Promise<T>;
  withUser: (path: string) => string;
  stamp: number;
}

const PresenceObservedCard = ({ api, withUser, stamp }: Props) => {
  const [data, setData] = useState<Observed | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async (refresh = false) => {
    setBusy(true);
    try {
      const q = refresh ? '?refresh=true' : '';
      setData(await api<Observed>(withUser(`/api/v1/presence/observed${q}`)));
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }, [api, withUser]);

  useEffect(() => {
    void load();
  }, [load, stamp]);

  const tz = data?.tz;
  const hm = (iso: string) =>
    new Intl.DateTimeFormat('pt-BR', { hour: '2-digit', minute: '2-digit', timeZone: tz }).format(new Date(iso));
  const dayLabel = (d: string) =>
    new Intl.DateTimeFormat('pt-BR', { weekday: 'short', day: '2-digit', month: '2-digit', timeZone: 'UTC' })
      .format(new Date(`${d}T12:00:00Z`));
  const s = data?.settings;

  return (
    <section className="neo-card">
      <div className="neo-activity-head">
        <h3 className="neo-h3">
          Rotina observada <span className="neo-presence-tag is-cause">sombra</span>
        </h3>
        <button type="button" className="neo-btn-ghost" onClick={() => void load(true)} disabled={busy}
          title="Refaz o rollup das saídas agora (normalmente roda 1× por dia)">
          <Icon name="refresh" /> Refazer agora
        </button>
      </div>
      {error && <div className="neo-warn">{error}</div>}
      {data?.rollup?.error && <div className="neo-warn">{data.rollup.error}</div>}

      {data && s && (
        <>
          <div className="neo-meta">
            <span className="neo-meta-value">{data.data_days}</span> dia(s) observado(s)
            {data.first_day && <> desde {dayLabel(data.first_day)}</>} · a pergunta "é alguma rotina?" liga com{' '}
            <span className="neo-meta-value">{data.ask_after_days}</span> dias
            {data.ask_ready ? ' (pronto)' : ` (faltam ${Math.max(0, data.ask_after_days - data.data_days)})`}
            {data.last_rollup && <> · rollup às {hm(data.last_rollup)}</>}
          </div>

          {data.patterns.length === 0 ? (
            <p className="neo-muted">
              Nenhum padrão ainda: aparece quando a mesma saída se repete em 2 dias. Vira candidato com ≥{' '}
              {s.min_occurrences} dias e em ≥ {Math.round(s.min_ratio * 100)}% dos dias da classe (últimas{' '}
              {s.lookback_weeks} semanas).
            </p>
          ) : (
            <table className="neo-presence-table">
              <thead>
                <tr><th>Quando</th><th>Janela</th><th>Tipo</th><th>Dias</th><th>Situação</th></tr>
              </thead>
              <tbody>
                {data.patterns.map((p) => (
                  <tr key={p.id} title={`${p.id} · ${p.days.join(', ')}`}>
                    <td>{p.label}</td>
                    <td>{p.start}–{p.end} <span className="neo-muted">({fmtMin(p.minutes * 60000)})</span></td>
                    <td>{p.kind === 'sleep' ? 'sono' : 'saída'}</td>
                    <td>{p.occurrences}/{p.class_days} ({Math.round(p.ratio * 100)}%)</td>
                    <td>
                      <span className={`neo-observed-status is-${p.status}`}>{STATUS_LABEL[p.status]}</span>
                      {p.covered_by && <span className="neo-muted"> · {p.covered_by}</span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}

          <details>
            <summary className="neo-h3 neo-presence-summary">Saídas dos últimos 7 dias ({data.absences.length})</summary>
            <div className="neo-meta">
              Só saídas ≥ {s.absence_min_min} min; voltas de menos de {s.absence_merge_gap_min} min não partem a
              saída em duas. O dia vira às {data.day_starts_h}h (a madrugada é da noite anterior).
            </div>
            <table className="neo-presence-table">
              <thead>
                <tr><th>Dia</th><th>Saiu</th><th>Voltou</th><th>Duração</th><th>Motivo</th></tr>
              </thead>
              <tbody>
                {data.absences.map((a) => (
                  <tr key={a.start}>
                    <td>{dayLabel(a.day)}</td>
                    <td>{hm(a.start)}</td>
                    <td>{hm(a.end)}</td>
                    <td>{fmtMin(a.minutes * 60000)}{a.sleep && <span className="neo-presence-tag is-cause">noite</span>}</td>
                    <td>{reasonLabel(a.reason)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </details>

          <details>
            <summary className="neo-h3 neo-presence-summary">Dias no rollup ({data.days.length})</summary>
            <div className="neo-meta">
              Dia com menos de {fmtMin(s.day_min_known_min * 60000)} de estado conhecido não conta (Mac desligado).
            </div>
            <table className="neo-presence-table">
              <thead>
                <tr><th>Dia</th><th>Conhecido</th><th>Fora</th><th>Conta?</th></tr>
              </thead>
              <tbody>
                {data.days.map((d) => (
                  <tr key={d.day}>
                    <td>{dayLabel(d.day)}</td>
                    <td>{fmtMin(d.known_min * 60000)}</td>
                    <td>{fmtMin(d.away_min * 60000)}</td>
                    <td>{d.observed ? 'sim' : 'não'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </details>
        </>
      )}
    </section>
  );
};

export default PresenceObservedCard;
