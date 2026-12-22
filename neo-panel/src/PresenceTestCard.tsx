import { useCallback, useEffect, useState } from 'react';
import { currentUserId } from './lib/auth';

/*
 * Teste rápido do presence + atenção (tela Presença). Backend:
 * neo-core/core/presence/simulate.py — POST /api/v1/presence/simulate e
 * POST /api/v1/attention/test. Mesmo caminho de produção: o popup e a bolha
 * aparecem no Mac de verdade. Sinais simulados ficam marcados (synthetic) e
 * fora do relatório de calibração; uma entrada real depois de uma pausa
 * desfaz uma saída simulada esquecida.
 */

type NotifClass = 'result' | 'message' | 'awaits_owner' | 'realtime';

const CLASS_LABEL: Record<NotifClass, string> = {
  result: 'Resultado (job terminou)',
  message: 'Mensagem de alguém',
  awaits_owner: 'Espera você (card)',
  realtime: 'Tempo real (nunca segura)',
};

interface Item {
  id: string;
  source: string;
  class: string | null;
  title: string;
  line: string;
  hold_reason: string | null;
  created_at: string;
}

interface Contact {
  id: string;
  trigger: string;
  text: string;
  items: number;
  created_at: string;
}

async function call<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    ...init,
    headers: { 'Content-Type': 'application/json', ...(init?.headers ?? {}) },
  });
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

const hora = () => new Date().toLocaleTimeString('pt-BR');

const STATE_PT: Record<string, string> = {
  away: 'ausente', active: 'ativo', busy: 'ocupado', unknown: 'desconhecido',
};

interface Props {
  /** Recarrega a linha do tempo da tela depois de cada ação. */
  onChanged: () => void;
}

const PresenceTestCard = ({ onChanged }: Props) => {
  const [awayMin, setAwayMin] = useState(16);
  const [cls, setCls] = useState<NotifClass>('result');
  const [busy, setBusy] = useState(false);
  const [log, setLog] = useState<{ at: string; ok: boolean; text: string }[]>([]);
  const [items, setItems] = useState<Item[]>([]);
  const [contacts, setContacts] = useState<Contact[]>([]);

  const refresh = useCallback(async () => {
    try {
      const [i, c] = await Promise.all([
        call<{ items: Item[] }>(withUser('/api/v1/attention/items')),
        call<{ contacts: Contact[] }>(withUser('/api/v1/attention/contacts?limit=5')),
      ]);
      setItems(i.items);
      setContacts(c.contacts);
    } catch {
      /* a fila é opcional na tela */
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const run = async (fn: () => Promise<string>) => {
    setBusy(true);
    try {
      const text = await fn();
      setLog((prev) => [{ at: hora(), ok: true, text }, ...prev].slice(0, 12));
    } catch (err) {
      const text = err instanceof Error ? err.message : String(err);
      setLog((prev) => [{ at: hora(), ok: false, text }, ...prev].slice(0, 12));
    } finally {
      setBusy(false);
      onChanged();
      void refresh();
    }
  };

  const leave = () =>
    run(async () => {
      const r = await call<{ state: string; line: string }>(withUser('/api/v1/presence/simulate'), {
        method: 'POST',
        body: JSON.stringify({ event: 'leave' }),
      });
      return `Saída simulada → ${STATE_PT[r.state] ?? r.state} (${r.line})`;
    });

  const back = () =>
    run(async () => {
      const r = await call<{ state: string; triggers: { kind: string }[]; contact_id: string | null }>(
        withUser('/api/v1/presence/simulate'),
        { method: 'POST', body: JSON.stringify({ event: 'return', away_min: awayMin }) },
      );
      const gatilhos = r.triggers.map((t) => t.kind).join(', ') || 'nenhum';
      const contato = r.contact_id ? 'contato enviado ao Mac' : 'nada guardado para entregar';
      return `Volta simulada (${awayMin} min fora) → ${STATE_PT[r.state] ?? r.state}; gatilho: ${gatilhos}; ${contato}`;
    });

  // F3: a volta vira um bom dia SIMULADO (saudação + notícias + rotina + o que
  // estiver guardado). Não consome o bom dia de verdade de amanhã.
  const greet = () =>
    run(async () => {
      const r = await call<{ state: string; contact_id: string | null }>(withUser('/api/v1/presence/simulate'), {
        method: 'POST',
        body: JSON.stringify({ event: 'return', away_min: Math.max(awayMin, 16), greeting: true }),
      });
      return r.contact_id
        ? 'Bom dia simulado → contato enviado ao Mac (em modo voz, o Live abre falando)'
        : 'Bom dia simulado → o porteiro segurou (silêncio, janela ou ocupado?)';
    });

  // Teste do reenvio ao desktop (27/11): o servidor espera 15 s antes do bom dia.
  // Dá tempo de desligar o Wi-Fi; religado, a saudação chega pelo reenvio, uma vez só.
  const greetLater = () =>
    run(async () => {
      await call<{ scheduled_in_s: number }>(withUser('/api/v1/presence/simulate'), {
        method: 'POST',
        body: JSON.stringify({ event: 'return', away_min: Math.max(awayMin, 16), greeting: true, delay_s: 15 }),
      });
      return 'Bom dia simulado agendado: sai em 15 s. Desligue o Wi-Fi agora e religue depois de uns 30 s.';
    });

  const notify = () =>
    run(async () => {
      const r = await call<{ pushed: boolean; reason: string; devices: number; mode: string }>(
        withUser('/api/v1/attention/test'),
        { method: 'POST', body: JSON.stringify({ notification_class: cls }) },
      );
      const what = r.pushed ? `enviada (${r.devices} aparelho(s))` : 'SEGURADA na fila';
      return `Notificação "${CLASS_LABEL[cls]}" → ${what} — ${r.reason} [portão ${r.mode}]`;
    });

  return (
    <section className="neo-card">
      <h3 className="neo-h3">Testar sem esperar</h3>
      <p className="neo-desc">
        Simula a saída e a volta e manda notificações de teste pelo mesmo caminho de produção: o popup e
        a bolha aparecem no Mac de verdade. Roteiro em 10 segundos: <strong>Simular saída</strong> →{' '}
        <strong>Enviar</strong> (deve ser segurada) → <strong>Simular volta</strong> (chega um resumo).
        Uma entrada real sua depois de uma pausa encerra a saída simulada.
      </p>

      <div className="neo-presence-test-row">
        <button type="button" className="neo-btn-ghost" onClick={leave} disabled={busy}>
          Simular saída
        </button>
        <button type="button" className="neo-btn-ghost" onClick={back} disabled={busy}>
          Simular volta
        </button>
        <button type="button" className="neo-btn-ghost" onClick={greet} disabled={busy}>
          Simular bom dia
        </button>
        <button type="button" className="neo-btn-ghost" onClick={greetLater} disabled={busy}>
          Simular bom dia em 15 s
        </button>
        <label className="neo-presence-test-inline">
          depois de
          <input
            type="number"
            min={0}
            max={600}
            className="neo-input"
            value={awayMin}
            onChange={(e) => setAwayMin(Math.max(0, Number(e.target.value) || 0))}
          />
          min fora
        </label>
      </div>

      <div className="neo-presence-test-row">
        <select className="neo-select" value={cls} onChange={(e) => setCls(e.target.value as NotifClass)}>
          {(Object.keys(CLASS_LABEL) as NotifClass[]).map((k) => (
            <option key={k} value={k}>{CLASS_LABEL[k]}</option>
          ))}
        </select>
        <button type="button" className="neo-btn-primary" onClick={notify} disabled={busy}>
          Enviar notificação de teste
        </button>
      </div>

      {log.length > 0 && (
        <ul className="neo-presence-test-log">
          {log.map((l, i) => (
            <li key={`${l.at}-${i}`} className={l.ok ? '' : 'is-error'}>
              <span className="neo-meta-faint">{l.at}</span> {l.text}
            </li>
          ))}
        </ul>
      )}

      <h3 className="neo-h3 neo-presence-test-sub">Guardado agora ({items.length})</h3>
      {items.length === 0 ? (
        <p className="neo-muted">Nada na fila.</p>
      ) : (
        <ul className="neo-presence-test-log">
          {items.map((i) => (
            <li key={i.id}>
              <strong>{i.title}</strong> — {i.line || '—'}{' '}
              <span className="neo-meta-faint">({i.hold_reason ?? i.source})</span>
            </li>
          ))}
        </ul>
      )}

      <h3 className="neo-h3 neo-presence-test-sub">Últimos contatos</h3>
      {contacts.length === 0 ? (
        <p className="neo-muted">O Neo ainda não procurou você.</p>
      ) : (
        <ul className="neo-presence-test-log">
          {contacts.map((c) => (
            <li key={c.id}>
              <span className="neo-meta-faint">
                {new Date(c.created_at).toLocaleString('pt-BR')} · {c.trigger} · {c.items} item(ns)
              </span>
              <pre className="neo-presence-test-pre">{c.text}</pre>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
};

export default PresenceTestCard;
