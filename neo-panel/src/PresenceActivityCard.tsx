import { useEffect, useState } from 'react';
import { minutes as fmtMin } from './presenceShared';

/*
 * Cartão "Uso de apps" da tela Presença (V2, docs/presence-attention-plan.md §20.8).
 * Backend: GET /api/v1/presence/activity?day= (neo-core/api/routes/presence.py).
 *
 * Tempo com o app em frente E alguém mexendo (o Mac soma e manda a cada 5 min).
 * Nunca título de janela nem URL. Serve para conferir com o Tempo de Uso do macOS
 * (Ajustes › Tempo de Uso): erro ≤ 10% nos 3 apps principais.
 */

interface AppRow {
  app: string;
  name: string;
  category: string;
  minutes: number;
}

interface Activity {
  day: string;
  minutes: number;
  categories: { category: string; label: string; minutes: number }[];
  apps: AppRow[];
  hours: { hour: number; minutes: number; top: string | null; category: string | null }[];
  neutral: string[];
}

const APPS_SHOWN = 10;

interface Props {
  day: string;
  api: <T>(url: string) => Promise<T>;
  withUser: (path: string) => string;
  /** Muda quando a tela atualiza (o cartão relê junto). */
  stamp: number;
}

const PresenceActivityCard = ({ day, api, withUser, stamp }: Props) => {
  const [data, setData] = useState<Activity | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [hover, setHover] = useState<number | null>(null);

  useEffect(() => {
    let alive = true;
    api<Activity>(withUser(`/api/v1/presence/activity?day=${day}`))
      .then((d) => alive && (setData(d), setError(null)))
      .catch((e) => alive && setError(e instanceof Error ? e.message : String(e)));
    return () => {
      alive = false;
    };
  }, [day, api, withUser, stamp]);

  if (error) return <section className="neo-card"><h3 className="neo-h3">Uso de apps</h3><div className="neo-warn">{error}</div></section>;
  if (!data) return null;

  const labels = Object.fromEntries(data.categories.map((c) => [c.category, c.label]));
  const top = data.apps.slice(0, APPS_SHOWN);
  const max = Math.max(1, ...top.map((a) => a.minutes));
  const hourMax = Math.max(1, ...data.hours.map((h) => h.minutes));
  const h = hover != null ? data.hours[hover] : null;
  const ms = (m: number) => m * 60000;

  return (
    <section className="neo-card neo-activity">
      <div className="neo-activity-head">
        <h3 className="neo-h3">Uso de apps</h3>
        <span className="neo-activity-total">{data.minutes ? fmtMin(ms(data.minutes)) : '—'}</span>
      </div>
      <div className="neo-meta">
        Tempo com o app em frente e alguém mexendo (sem título de janela nem URL). Confira com Ajustes › Tempo de Uso.
      </div>

      {data.minutes === 0 ? (
        <p className="neo-muted">Sem uso registrado neste dia (o Mac só mede com o app do Neo aberto).</p>
      ) : (
        <>
          <div className="neo-activity-hours" onMouseLeave={() => setHover(null)}>
            {data.hours.map((x) => (
              <div
                key={x.hour}
                className={`neo-activity-hour${hover === x.hour ? ' is-hover' : ''}`}
                onMouseEnter={() => setHover(x.hour)}
                aria-label={`${x.hour}h: ${x.minutes} min${x.top ? `, mais em ${x.top}` : ''}`}
              >
                <i style={{ height: `${(x.minutes / hourMax) * 100}%` }} />
              </div>
            ))}
          </div>
          <div className="neo-activity-hours-axis">
            {[0, 6, 12, 18].map((x) => (
              <span key={x} style={{ left: `${(x / 24) * 100}%` }}>{x}h</span>
            ))}
          </div>
          <div className="neo-activity-tip">
            {h
              ? h.minutes
                ? <>{h.hour}h–{h.hour + 1}h: <b>{h.minutes} min</b>{h.top && <> · mais em {h.top}</>}</>
                : <>{h.hour}h–{h.hour + 1}h: sem uso</>
              : <span className="neo-muted">Passe o mouse numa hora.</span>}
          </div>

          <table className="neo-activity-apps">
            <tbody>
              {top.map((a) => {
                const neutral = data.neutral.includes(a.category);
                return (
                  <tr key={a.app} title={a.app}>
                    <td className="neo-activity-name">{a.name}</td>
                    <td className="neo-activity-cat">
                      {labels[a.category] ?? a.category}
                      {neutral && <span className="neo-presence-tag is-cause" title="Navegador, conversa e reunião não dizem o que você fazia: não viram lembrete na volta">não vira lembrete</span>}
                    </td>
                    <td className="neo-activity-bar">
                      <i className={neutral ? 'is-neutral' : ''} style={{ width: `${Math.max(2, (a.minutes / max) * 100)}%` }} />
                    </td>
                    <td className="neo-activity-min">{fmtMin(ms(a.minutes))}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          {data.apps.length > APPS_SHOWN && (
            <div className="neo-meta">+{data.apps.length - APPS_SHOWN} app(s) com menos tempo.</div>
          )}
          <div className="neo-meta">
            Por categoria:{' '}
            {data.categories.filter((c) => c.minutes > 0).map((c, i) => (
              <span key={c.category}>
                {i > 0 && ' · '}
                {c.label} <span className="neo-meta-value">{fmtMin(ms(c.minutes))}</span>
              </span>
            ))}
          </div>
        </>
      )}
    </section>
  );
};

export default PresenceActivityCard;
