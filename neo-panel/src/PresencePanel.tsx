import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import Screen from './ui/Screen';
import Icon from './ui/Icon';
import { currentUserId } from './lib/auth';
import PresenceTestCard from './PresenceTestCard';
import PresenceActivityCard from './PresenceActivityCard';
import PresenceObservedCard from './PresenceObservedCard';
import PresenceTimeline, { type Pin } from './PresenceTimeline';
import {
  STATE_LABEL,
  TRIGGER_LABEL,
  busyLabel,
  duration,
  reasonLabel,
  type DeviceDay,
  type PState,
  type SignalRow,
} from './presenceShared';
import './PresencePanel.css';

/*
 * Tela Presença (/presenca) — o Neo sabe se o Daniel está na frente do Mac.
 * Backend: neo-core/api/routes/presence.py. Ver docs/presence-attention-plan.md §4 (F1).
 *
 * É a tela de CONFERÊNCIA da F1: a linha do tempo do dia, refeita do log de
 * sinais pela mesma máquina de estados que roda ao vivo, tem que bater com o
 * dia dele. Onde não bate é limiar a calibrar (os limiares em vigor aparecem
 * no fim, e moram em [presence] no neo.toml).
 */

const API = '/api/v1/presence';
const REFRESH_MS = 60_000;

interface Snapshot {
  state: PState;
  since: string | null;
  busy: string[];
  locked: boolean | null;
  last_signal: string | null;
  last_trigger: { kind: string; ts: string; away_for_s: number | null; late: boolean } | null;
  devices: Record<string, PState>;
  line: string;
}

interface Timeline {
  day: string;
  day_start: string;
  day_end: string;
  until: string;
  tz: string;
  devices: DeviceDay[];
  signals: SignalRow[];
  current: Snapshot;
  rules: {
    away_idle_s: number;
    arrival_min: number;
    signal_valid_min: number;
    day_starts_h: number;
    meeting_apps: string[];
    mic_ignore: string[];
  };
}

async function api<T>(url: string): Promise<T> {
  const res = await fetch(url, { headers: { 'Content-Type': 'application/json' } });
  const text = await res.text();
  const data = text ? JSON.parse(text) : {};
  if (!res.ok) throw new Error((data as { detail?: string })?.detail ?? `HTTP ${res.status}`);
  return data as T;
}

const withUser = (path: string) => {
  const dono = currentUserId();
  if (!dono) return path;
  return `${path}${path.includes('?') ? '&' : '?'}user_id=${dono}`;
};

const PresencePanel = () => {
  const [day, setDay] = useState<string>('');
  const [data, setData] = useState<Timeline | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  // Sobe a cada leitura: os cartões de uso de apps e de rotina observada releem junto.
  const [stamp, setStamp] = useState(0);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const q = day ? `?day=${day}` : '';
      const next = await api<Timeline>(withUser(`${API}/timeline${q}`));
      setData(next);
      setStamp((n) => n + 1);
      setError(null);
      if (!day) setDay(next.day);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, [day]);

  useEffect(() => {
    void load();
  }, [load]);

  // Hoje: a linha do tempo anda sozinha.
  const isToday = data ? data.until < data.day_end : false;
  useEffect(() => {
    if (!isToday) return;
    const timer = window.setInterval(() => !document.hidden && void load(), REFRESH_MS);
    return () => window.clearInterval(timer);
  }, [isToday, load]);

  const fmt = useMemo(() => {
    const tz = data?.tz;
    const hm = new Intl.DateTimeFormat('pt-BR', { hour: '2-digit', minute: '2-digit', timeZone: tz });
    const hms = new Intl.DateTimeFormat('pt-BR', {
      hour: '2-digit', minute: '2-digit', second: '2-digit', timeZone: tz,
    });
    return {
      hm: (iso: string | null) => (iso ? hm.format(new Date(iso)) : '—'),
      hms: (iso: string | null) => (iso ? hms.format(new Date(iso)) : '—'),
      at: (ms: number) => hms.format(new Date(ms)),
    };
  }, [data?.tz]);

  // Instante fixado na linha do tempo (clique nela, ou numa linha das tabelas).
  const [pin, setPin] = useState<Pin | null>(null);
  const timelineRef = useRef<HTMLElement>(null);
  const pinAt = (device: string, iso: string) => {
    setPin({ device, t: Date.parse(iso) });
    timelineRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  };

  const actions = (
    <div className="neo-presence-actions">
      <input
        type="date"
        className="neo-input"
        value={day}
        onChange={(e) => {
          setPin(null);
          setDay(e.target.value);
        }}
        aria-label="Dia"
      />
      <button type="button" className="neo-btn-ghost" onClick={() => void load()} disabled={loading}>
        <Icon name="refresh" /> Atualizar
      </button>
    </div>
  );

  const current = data?.current;

  return (
    <Screen icon="device" title="Presença" actions={actions}>
      <div className="neo-content neo-presence">
        {error && <div className="neo-warn">{error}</div>}

        {current && (
          <section className="neo-card neo-presence-now">
            <div className="neo-presence-now-row">
              <span className={`neo-presence-badge is-${current.state}`}>{STATE_LABEL[current.state]}</span>
              <span className="neo-presence-line">{current.line}</span>
            </div>
            <div className="neo-meta">
              Último sinal: <span className="neo-meta-value">{fmt.hms(current.last_signal)}</span>
              {current.locked && <> · <span className="neo-meta-value">Mac bloqueado</span></>}
              {' · '}Aparelhos: {Object.keys(current.devices).length || 'nenhum'}
            </div>
          </section>
        )}

        {data && <PresenceTestCard onChanged={() => void load()} />}

        {data && (
          <section className="neo-card" ref={timelineRef}>
            <PresenceTimeline
              key={data.day}
              day={data.day}
              dayStart={data.day_start}
              until={data.until}
              isToday={isToday}
              devices={data.devices}
              signals={data.signals}
              rules={data.rules}
              fmt={fmt}
              pin={pin}
              onPin={setPin}
            />
          </section>
        )}

        {data && <PresenceActivityCard day={data.day} api={api} withUser={withUser} stamp={stamp} />}

        {data && <PresenceObservedCard api={api} withUser={withUser} stamp={stamp} />}

        {data && (
          <section className="neo-card">
            <h3 className="neo-h3">Gatilhos</h3>
            {data.devices.every((d) => d.triggers.length === 0) ? (
              <p className="neo-muted">Nenhuma chegada neste dia.</p>
            ) : (
              <table className="neo-presence-table">
                <thead>
                  <tr><th>Hora</th><th>Gatilho</th><th>Fora</th><th>Evento</th><th /></tr>
                </thead>
                <tbody>
                  {data.devices.flatMap((d) => d.triggers.map((t) => ({ dev: d.device_id, t }))).map(({ dev, t }) => (
                    <tr
                      key={`${dev}-${t.ts}`}
                      className={`is-clickable${pin?.device === dev && pin.t === Date.parse(t.ts) ? ' is-pinned' : ''}`}
                      onClick={() => pinAt(dev, t.ts)}
                      title="Ver na linha do tempo"
                    >
                      <td>{fmt.hms(t.ts)}</td>
                      <td>{TRIGGER_LABEL[t.kind] ?? t.kind}</td>
                      <td>{t.away_for_s != null ? duration(t.away_for_s * 1000) : '—'}</td>
                      <td>{t.event}</td>
                      <td>{t.late && <span className="neo-presence-tag">atrasado</span>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </section>
        )}

        {data && (
          <section className="neo-card">
            <h3 className="neo-h3">Transições</h3>
            <table className="neo-presence-table">
              <thead>
                <tr><th>Início</th><th>Fim</th><th>Estado</th><th>Motivo</th><th>Duração</th></tr>
              </thead>
              <tbody>
                {data.devices.flatMap((d) => d.segments.map((s) => ({ dev: d.device_id, s }))).map(({ dev, s }) => {
                  const a = Date.parse(s.start);
                  const b = Date.parse(s.end);
                  const on = pin?.device === dev && pin.t >= a && pin.t < b;
                  return (
                    <tr
                      key={`${dev}-${s.start}-${s.state}`}
                      className={`is-clickable${on ? ' is-pinned' : ''}`}
                      onClick={() => pinAt(dev, s.start)}
                      title="Ver esta mudança na linha do tempo"
                    >
                      <td>{fmt.hms(s.start)}</td>
                      <td>{fmt.hms(s.end)}</td>
                      <td><i className={`neo-presence-swatch is-${s.state}`} /> {STATE_LABEL[s.state]}</td>
                      <td>{reasonLabel(s.reason)}{s.busy.length ? ` · ${s.busy.map(busyLabel).join(', ')}` : ''}</td>
                      <td>{duration(b - a)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </section>
        )}

        {data && (
          <section className="neo-card">
            <details>
              <summary className="neo-h3 neo-presence-summary">Sinais do dia ({data.signals.length})</summary>
              <table className="neo-presence-table">
                <thead>
                  <tr><th>Hora</th><th>Evento</th><th>Ocioso</th><th>App em frente</th><th>Mic</th></tr>
                </thead>
                <tbody>
                  {data.signals.map((s, i) => (
                    <tr key={`${s.ts}-${i}`}>
                      <td>{fmt.hms(s.ts)}</td>
                      <td>{s.event}{s.late && <span className="neo-presence-tag">atrasado</span>}</td>
                      <td>{s.idle_s != null ? `${Math.round(s.idle_s)} s` : '—'}</td>
                      <td>{s.app ?? '—'}</td>
                      <td>{s.mic_users.join(', ') || '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </details>
          </section>
        )}

        {data && (
          <section className="neo-card">
            <h3 className="neo-h3">Limiares em vigor</h3>
            <div className="neo-warn is-amber">
              Provisórios até o relatório da F0 (scripts/presence_report.py). Mudam em [presence] no neo.toml,
              sem reiniciar.
            </div>
            <div className="neo-meta">
              Ausente depois de <span className="neo-meta-value">{Math.round(data.rules.away_idle_s / 60)} min</span> sem
              input · chegada a partir de <span className="neo-meta-value">{data.rules.arrival_min} min</span> fora ·
              desconhecido após <span className="neo-meta-value">{data.rules.signal_valid_min} min</span> sem sinal ·
              dia começa às <span className="neo-meta-value">{data.rules.day_starts_h}h</span> ({data.tz})
            </div>
            <div className="neo-meta">
              Reunião: <span className="neo-meta-value">{data.rules.meeting_apps.join(', ') || '—'}</span>
              <br />
              Mic ignorado: <span className="neo-meta-value">{data.rules.mic_ignore.join(', ') || '—'}</span>
            </div>
          </section>
        )}
      </div>
    </Screen>
  );
};

export default PresencePanel;
