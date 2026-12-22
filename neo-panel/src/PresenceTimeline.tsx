import { useEffect, useMemo, useState, type PointerEvent as RPointerEvent, type ReactNode } from 'react';
import {
  DAY_MS,
  HOUR_MS,
  STATE_LABEL,
  TRIGGER_LABEL,
  busyLabel,
  duration,
  minutes,
  reasonLabel,
  type DeviceDay,
  type Fmt,
  type PState,
  type Segment,
  type SignalRow,
  type Trigger,
} from './presenceShared';

/*
 * Linha do tempo da tela Presença.
 *
 * Passar o mouse mostra a hora exata (segundos) e o estado sob o cursor; perto
 * de uma mudança de estado o cursor GRUDA nela e o cartão vira "o que mudou,
 * quando e por quê" (com o sinal que causou). Arrastar amplia o trecho; clicar
 * fixa os detalhes embaixo, com os sinais em volta e ← / → entre as mudanças.
 *
 * A semântica das faixas é a de core/presence/state.py: ``reason`` é o que
 * causou a ENTRADA no estado, e a saída (``away``) é datada no último input —
 * o Neo só decide depois (pausa de ``away_idle_s`` ou o evento de bloqueio).
 */

export interface Pin {
  device: string;
  t: number;
}

interface Props {
  day: string;
  dayStart: string;
  until: string;
  isToday: boolean;
  devices: DeviceDay[];
  signals: SignalRow[];
  rules: { away_idle_s: number; signal_valid_min: number };
  fmt: Fmt;
  pin: Pin | null;
  onPin: (p: Pin | null) => void;
}

interface Seg extends Segment {
  a: number;
  b: number;
}
interface Sig extends SignalRow {
  t: number;
}
interface Trig extends Trigger {
  t: number;
}
interface Lane {
  id: string;
  segs: Seg[];
  /** Início de cada faixa depois da primeira: as mudanças de estado. */
  cuts: number[];
  sigs: Sig[];
  trigs: Trig[];
}
interface View {
  start: number;
  end: number;
}
interface Hover {
  lane: string;
  t: number;
  snapped: boolean;
  msPerPx: number;
  clientX: number;
  top: number;
  bottom: number;
}
interface Drag {
  lane: string;
  x0: number;
  x1: number;
  t0: number;
  t1: number;
}

/** Distância (px) em que o cursor gruda numa mudança. */
const SNAP_PX = 8;
/** Abaixo disso, soltar o mouse é clique (fixa), não arraste (amplia). */
const DRAG_PX = 6;
const MIN_ZOOM_MS = 2 * 60_000;
const PIN_ZOOM_MS = 15 * 60_000;
const TICK_STEPS_MIN = [1, 2, 5, 10, 15, 30, 60, 120, 180];
const MAX_TICKS = 12;
const NEAR_SIGNALS = 5;
const TIP_W = 360;
/** Sinais de rotina (risquinho apagado); o resto é evento (aceso). */
const ROUTINE = new Set(['heartbeat', 'idle', 'context']);

/** Primeiro índice com ``t`` maior que o alvo (``arr`` em ordem). */
function after<T extends { t: number }>(arr: T[], t: number): number {
  let lo = 0;
  let hi = arr.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (arr[mid].t <= t) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}

/** O sinal que causou a entrada na faixa (``null`` para pausa/silêncio/sem dados). */
function causeOf(lane: Lane, seg: Seg): Sig | null {
  if (seg.reason === 'idle' || seg.reason === 'silence' || seg.reason === 'no_data') return null;
  if (seg.reason !== 'context') {
    // Saída datada no último input: o evento (bloqueou, tela apagou…) vem depois.
    for (let k = after(lane.sigs, seg.a - 1500); k < lane.sigs.length && lane.sigs[k].t <= seg.b + 1500; k++) {
      if (lane.sigs[k].event === seg.reason) return lane.sigs[k];
    }
  }
  // "contexto mudou" (ou sem o evento no log): o sinal colado no início.
  let best: Sig | null = null;
  for (let k = after(lane.sigs, seg.a - 1500); k < lane.sigs.length && lane.sigs[k].t <= seg.a + 1500; k++) {
    if (!best || Math.abs(lane.sigs[k].t - seg.a) < Math.abs(best.t - seg.a)) best = lane.sigs[k];
  }
  return best;
}

interface Detail {
  t: number;
  lane: Lane;
  /** Índice da faixa sob o instante (ou da que COMEÇA nele, quando é mudança). */
  i: number;
  atCut: boolean;
  seg: Seg | null;
  prevSeg: Seg | null;
  nextSeg: Seg | null;
  cause: Sig | null;
  sigBefore: Sig | null;
  sigAfter: Sig | null;
  trigs: Trig[];
}

function describe(lane: Lane, t: number, tolMs: number): Detail {
  let i = lane.segs.findIndex((s) => s.a <= t && t < s.b);
  if (i < 0 && lane.segs.length && t >= lane.segs[lane.segs.length - 1].b) i = lane.segs.length - 1;
  const seg = i >= 0 ? lane.segs[i] : null;
  const k = after(lane.sigs, t);
  return {
    t,
    lane,
    i,
    atCut: i > 0 && seg !== null && seg.a === t,
    seg,
    prevSeg: i > 0 ? lane.segs[i - 1] : null,
    nextSeg: i >= 0 && i + 1 < lane.segs.length ? lane.segs[i + 1] : null,
    cause: seg ? causeOf(lane, seg) : null,
    sigBefore: k > 0 ? lane.sigs[k - 1] : null,
    sigAfter: k < lane.sigs.length ? lane.sigs[k] : null,
    trigs: lane.trigs.filter((tr) => Math.abs(tr.t - t) <= tolMs),
  };
}

const StateName = ({ s }: { s: PState }) => (
  <span className="neo-presence-state">
    <i className={`neo-presence-swatch is-${s}`} />
    {STATE_LABEL[s]}
  </span>
);

interface Ctx {
  fmt: Fmt;
  rules: Props['rules'];
  now: number;
  isToday: boolean;
}

const idleText = (idle_s: number | null) => (idle_s != null ? duration(idle_s * 1000) : '—');

function sigText(s: Sig, fmt: Fmt): string {
  return [
    fmt.at(s.t),
    s.event,
    s.idle_s != null ? `ocioso ${idleText(s.idle_s)}` : null,
    s.app,
    s.mic_users.length ? `mic: ${s.mic_users.join(', ')}` : null,
    s.late ? 'atrasado' : null,
  ]
    .filter(Boolean)
    .join(' · ');
}

/** Por que a faixa começou, em uma frase com horas exatas. */
function whyText(seg: Seg, cause: Sig | null, { fmt, rules }: Ctx): string {
  if (seg.reason === 'idle') {
    const lim = rules.away_idle_s * 1000;
    return `sem input desde ${fmt.at(seg.a)}; contou como ausente ao fechar ${duration(lim)} parado (às ${fmt.at(seg.a + lim)})`;
  }
  if (seg.reason === 'silence') {
    const lim = rules.signal_valid_min * 60_000;
    return `último sinal às ${fmt.at(seg.a)}; virou desconhecido após ${duration(lim)} sem sinal (às ${fmt.at(seg.a + lim)})`;
  }
  if (seg.reason === 'no_data') return 'nenhum sinal deste aparelho antes daqui';
  const label = reasonLabel(seg.reason);
  if (!cause) return `${label} (sinal não encontrado no log do dia)`;
  const lag = cause.t - seg.a;
  if (seg.state === 'away' && lag > 2000) {
    return `${label} às ${fmt.at(cause.t)}; a saída conta do último input, ${duration(lag)} antes`;
  }
  return `${label} — sinal “${cause.event}” às ${fmt.at(cause.t)}`;
}

function rangeText(seg: Seg, { fmt, now, isToday }: Ctx): string {
  const live = isToday && seg.b >= now;
  return `${fmt.at(seg.a)} → ${live ? 'agora' : fmt.at(seg.b)} (${duration(seg.b - seg.a)}${live ? ' até aqui' : ''})`;
}

/** O sinal logo antes e logo depois do instante. */
function neighbors(d: Detail, fmt: Fmt): string {
  const before = d.sigBefore
    ? `anterior ${fmt.at(d.sigBefore.t)} ${d.sigBefore.event} (${duration(d.t - d.sigBefore.t)} antes)`
    : 'nenhum antes';
  const later = d.sigAfter
    ? `próximo ${fmt.at(d.sigAfter.t)} ${d.sigAfter.event} (${duration(d.sigAfter.t - d.t)} depois)`
    : 'nenhum depois';
  return `${before} · ${later}`;
}

const Row = ({ k, children }: { k: string; children: ReactNode }) => (
  <>
    <dt>{k}</dt>
    <dd>{children}</dd>
  </>
);

/** O miolo do cartão (hover) e do painel fixado. */
function DetailRows({ d, ctx }: { d: Detail; ctx: Ctx }) {
  const { fmt } = ctx;
  const { seg, prevSeg, nextSeg } = d;
  if (!seg) return <dl className="neo-presence-dl"><Row k="Estado">sem dados</Row></dl>;
  const busy = seg.busy.length ? seg.busy.map(busyLabel).join(', ') : null;
  const trigs = d.trigs.map((tr) => (
    <div key={tr.ts}>
      ▼ {TRIGGER_LABEL[tr.kind] ?? tr.kind} às {fmt.at(tr.t)} ·{' '}
      {tr.away_for_s != null ? `${duration(tr.away_for_s * 1000)} fora` : 'ausência desconhecida'}
      {tr.late && ' · sinal atrasado (não fala)'}
    </div>
  ));

  if (d.atCut && prevSeg) {
    return (
      <dl className="neo-presence-dl">
        <Row k="Mudou">
          <StateName s={prevSeg.state} /> <span className="neo-presence-arrow">→</span> <StateName s={seg.state} />
        </Row>
        <Row k="Por quê">{whyText(seg, d.cause, ctx)}</Row>
        {busy && <Row k="Ocupado">{busy}</Row>}
        <Row k="Antes">
          {STATE_LABEL[prevSeg.state]} · {rangeText(prevSeg, ctx)}
        </Row>
        <Row k="Depois">
          {STATE_LABEL[seg.state]} · {rangeText(seg, ctx)}
        </Row>
        {d.cause ? <Row k="Sinal">{sigText(d.cause, fmt)}</Row> : <Row k="Sinais">{neighbors(d, fmt)}</Row>}
        {trigs.length > 0 && <Row k="Gatilho">{trigs}</Row>}
      </dl>
    );
  }

  const live = ctx.isToday && seg.b >= ctx.now;
  return (
    <dl className="neo-presence-dl">
      <Row k="Estado">
        <StateName s={seg.state} /> · {rangeText(seg, ctx)}
      </Row>
      {busy && <Row k="Ocupado">{busy}</Row>}
      <Row k="Entrou">
        {fmt.at(seg.a)}
        {prevSeg && <> · vindo de {STATE_LABEL[prevSeg.state]}</>} · {whyText(seg, d.cause, ctx)}
      </Row>
      <Row k="Saiu">
        {nextSeg ? (
          <>
            {fmt.at(nextSeg.a)} · para {STATE_LABEL[nextSeg.state]} · {reasonLabel(nextSeg.reason)} · daqui a{' '}
            {duration(nextSeg.a - d.t)}
          </>
        ) : live ? (
          'ainda neste estado'
        ) : (
          'fim do dia'
        )}
      </Row>
      <Row k="Sinais">{neighbors(d, fmt)}</Row>
      {trigs.length > 0 && <Row k="Gatilho">{trigs}</Row>}
    </dl>
  );
}

const PresenceTimeline = ({ day, dayStart, until, isToday, devices, signals, rules, fmt, pin, onPin }: Props) => {
  const d0 = useMemo(() => Date.parse(dayStart), [dayStart]);
  const now = useMemo(() => Date.parse(until), [until]);
  const ctx: Ctx = { fmt, rules, now, isToday };

  const lanes = useMemo<Lane[]>(
    () =>
      devices.map((dev) => {
        const segs = dev.segments.map((s) => ({ ...s, a: Date.parse(s.start), b: Date.parse(s.end) }));
        return {
          id: dev.device_id,
          segs,
          cuts: segs.slice(1).map((s) => s.a),
          trigs: dev.triggers.map((t) => ({ ...t, t: Date.parse(t.ts) })),
          sigs: signals
            .filter((s) => s.device_id === dev.device_id)
            .map((s) => ({ ...s, t: Date.parse(s.ts) }))
            .sort((x, y) => x.t - y.t),
        };
      }),
    [devices, signals],
  );

  // Visão: por padrão só o trecho com dados (arredondado à hora cheia) — um dia
  // com 2 h de sinais vira fiapo numa barra de 24 h. O zoom (arrastar) manda nela.
  const [wholeDay, setWholeDay] = useState(false);
  const [zoom, setZoom] = useState<View | null>(null);
  const base = useMemo<View>(() => {
    const full = { start: d0, end: d0 + DAY_MS };
    const real = lanes.flatMap((l) => l.segs).filter((s) => s.reason !== 'no_data');
    if (wholeDay || real.length === 0) return full;
    const first = Math.min(...real.map((s) => s.a));
    const last = Math.max(...real.map((s) => s.b));
    const start = Math.max(d0, d0 + Math.floor((first - d0) / HOUR_MS) * HOUR_MS);
    const end = Math.min(full.end, d0 + Math.ceil((last - d0) / HOUR_MS) * HOUR_MS);
    return end - start >= HOUR_MS ? { start, end } : full;
  }, [lanes, wholeDay, d0]);
  const view = zoom ?? base;
  const span = view.end - view.start;
  const pct = (t: number) => ((t - view.start) / span) * 100;

  const clampView = (start: number, end: number): View => {
    let s = start;
    let e = end;
    if (e - s < MIN_ZOOM_MS) {
      const c = (s + e) / 2;
      s = c - MIN_ZOOM_MS / 2;
      e = c + MIN_ZOOM_MS / 2;
    }
    const lo = d0;
    const hi = d0 + DAY_MS;
    if (s < lo) [s, e] = [lo, e + (lo - s)];
    if (e > hi) [s, e] = [s - (e - hi), hi];
    return { start: Math.max(lo, s), end: Math.min(hi, e) };
  };

  const ticks = useMemo(() => {
    const stepMin = TICK_STEPS_MIN.find((m) => span / (m * 60_000) <= MAX_TICKS) ?? 180;
    const step = stepMin * 60_000;
    const out: number[] = [];
    for (let t = d0 + Math.ceil((view.start - d0) / step) * step; t <= view.end + 1; t += step) out.push(t);
    return out;
  }, [view.start, view.end, span, d0]);

  const totals = useMemo(() => {
    const acc: Record<PState, number> = { active: 0, busy: 0, away: 0, unknown: 0 };
    for (const l of lanes) for (const s of l.segs) acc[s.state] += s.b - s.a;
    return acc;
  }, [lanes]);

  // A camada estática (faixas, sinais, gatilhos) não muda com o mouse.
  const layers = useMemo(
    () =>
      lanes.map((lane) => {
        const p = (t: number) => ((t - view.start) / (view.end - view.start)) * 100;
        return {
          segs: lane.segs
            .filter((s) => s.b > view.start && s.a < view.end)
            .map((s) => {
              const left = Math.max(p(s.a), 0);
              return (
                <div
                  key={s.start}
                  className={`neo-presence-seg is-${s.state}`}
                  style={{ left: `${left}%`, width: `${Math.max(Math.min(p(s.b), 100) - left, 0.08)}%` }}
                />
              );
            }),
          rug: lane.sigs
            .filter((s) => s.t >= view.start && s.t <= view.end)
            .map((s, n) => (
              <i
                key={`${s.ts}-${n}`}
                className={ROUTINE.has(s.event) ? 'is-routine' : 'is-event'}
                style={{ left: `${p(s.t)}%` }}
              />
            )),
          trigs: lane.trigs
            .filter((t) => t.t >= view.start && t.t <= view.end)
            .map((t) => (
              <div
                key={t.ts}
                className={`neo-presence-trigger${t.late ? ' is-late' : ''}`}
                style={{ left: `${p(t.t)}%` }}
              />
            )),
        };
      }),
    [lanes, view.start, view.end],
  );

  // ── mouse ──────────────────────────────────────────────────────────────

  const [hover, setHover] = useState<Hover | null>(null);
  const [drag, setDrag] = useState<Drag | null>(null);

  const locate = (e: RPointerEvent<HTMLDivElement>, lane: Lane) => {
    const r = e.currentTarget.getBoundingClientRect();
    const x = Math.min(Math.max(e.clientX - r.left, 0), r.width);
    const msPerPx = span / Math.max(r.width, 1);
    const raw = view.start + x * msPerPx;
    let t = raw;
    let snapped = false;
    let best = SNAP_PX * msPerPx;
    for (const c of lane.cuts) {
      const dist = Math.abs(c - raw);
      if (dist <= best) {
        best = dist;
        t = c;
        snapped = true;
      }
    }
    return { x, raw, t, snapped, msPerPx, r };
  };

  const onMove = (e: RPointerEvent<HTMLDivElement>, lane: Lane) => {
    const L = locate(e, lane);
    if (drag && drag.lane === lane.id) setDrag({ ...drag, x1: L.x, t1: L.raw });
    setHover({
      lane: lane.id, t: L.t, snapped: L.snapped, msPerPx: L.msPerPx,
      clientX: e.clientX, top: L.r.top, bottom: L.r.bottom,
    });
  };

  const onDown = (e: RPointerEvent<HTMLDivElement>, lane: Lane) => {
    if (e.button !== 0) return;
    const L = locate(e, lane);
    setDrag({ lane: lane.id, x0: L.x, x1: L.x, t0: L.raw, t1: L.raw });
    e.currentTarget.setPointerCapture(e.pointerId);
  };

  const onUp = (e: RPointerEvent<HTMLDivElement>, lane: Lane) => {
    if (!drag || drag.lane !== lane.id) return;
    const L = locate(e, lane);
    setDrag(null);
    if (Math.abs(L.x - drag.x0) >= DRAG_PX) {
      const unit = Math.abs(L.raw - drag.t0) >= 10 * 60_000 ? 60_000 : 1000;
      const round = (t: number) => d0 + Math.round((t - d0) / unit) * unit;
      setZoom(clampView(round(Math.min(drag.t0, L.raw)), round(Math.max(drag.t0, L.raw))));
      return;
    }
    const same = pin && pin.device === lane.id && Math.abs(pin.t - L.t) <= SNAP_PX * L.msPerPx;
    onPin(same ? null : { device: lane.id, t: L.t });
  };

  // Rolar a página com o cartão aberto o deixaria solto no lugar errado.
  useEffect(() => {
    if (!hover) return;
    const clear = () => setHover(null);
    window.addEventListener('scroll', clear, true);
    return () => window.removeEventListener('scroll', clear, true);
  }, [hover]);

  // ── fixado ─────────────────────────────────────────────────────────────

  const pinLane = pin ? lanes.find((l) => l.id === pin.device) ?? null : null;
  const pinned = pin && pinLane ? describe(pinLane, pin.t, SNAP_PX * (span / 900)) : null;

  const jump = (dir: -1 | 1) => {
    if (!pin || !pinLane) return;
    const c =
      dir < 0
        ? [...pinLane.cuts].reverse().find((x) => x < pin.t - 500)
        : pinLane.cuts.find((x) => x > pin.t + 500);
    if (c == null) return;
    onPin({ device: pin.device, t: c });
    if (c < view.start || c > view.end) setZoom(clampView(c - span / 2, c + span / 2));
  };

  useEffect(() => {
    if (!pin) return;
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement | null;
      if (el && /^(INPUT|SELECT|TEXTAREA)$/.test(el.tagName)) return;
      if (e.key === 'ArrowLeft') jump(-1);
      else if (e.key === 'ArrowRight') jump(1);
      else if (e.key === 'Escape') onPin(null);
      else return;
      e.preventDefault();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  });

  const dragging = drag && Math.abs(drag.x1 - drag.x0) >= DRAG_PX ? drag : null;
  const hoverLane = hover ? lanes.find((l) => l.id === hover.lane) ?? null : null;
  const hovered = hover && hoverLane && !dragging ? describe(hoverLane, hover.t, SNAP_PX * hover.msPerPx) : null;

  const tipStyle = (() => {
    if (!hover) return undefined;
    const w = Math.min(TIP_W, window.innerWidth - 16);
    const left = Math.min(Math.max(hover.clientX - w / 2, 8), window.innerWidth - w - 8);
    const below = hover.bottom + 10;
    return below + 230 > window.innerHeight
      ? { left, width: w, top: hover.top - 18, transform: 'translateY(-100%)' }
      : { left, width: w, top: below };
  })();

  const titleOf = (d: Detail) =>
    d.atCut && d.prevSeg && d.seg
      ? `Mudança às ${fmt.at(d.t)}`
      : `${fmt.at(d.t)}`;

  const nearSignals = (() => {
    if (!pinned) return null;
    const k = after(pinned.lane.sigs, pinned.t);
    return {
      before: pinned.lane.sigs.slice(Math.max(0, k - NEAR_SIGNALS), k),
      later: pinned.lane.sigs.slice(k, k + NEAR_SIGNALS),
    };
  })();

  const sigRow = (s: Sig, cause: Sig | null) => (
    <tr key={`${s.ts}-${s.event}`} className={s === cause ? 'is-cause' : undefined}>
      <td>{fmt.at(s.t)}</td>
      <td className="neo-meta-faint">
        {s.t < (pinned?.t ?? 0) ? '−' : '+'}
        {duration(s.t - (pinned?.t ?? 0))}
      </td>
      <td>
        {s.event}
        {s.late && <span className="neo-presence-tag">atrasado</span>}
        {s === cause && <span className="neo-presence-tag is-cause">causou</span>}
      </td>
      <td>{idleText(s.idle_s)}</td>
      <td>{s.app ?? '—'}</td>
      <td>{s.mic_users.join(', ') || '—'}</td>
    </tr>
  );

  return (
    <>
      <div className="neo-presence-head">
        <h3 className="neo-h3">Linha do tempo · {day}</h3>
        <div className="neo-presence-head-actions">
          {zoom && (
            <>
              <span className="neo-meta">
                <span className="neo-meta-value">{fmt.at(view.start)}</span> →{' '}
                <span className="neo-meta-value">{fmt.at(view.end)}</span>
              </span>
              <button type="button" className="neo-btn-ghost" onClick={() => setZoom(null)}>
                Desfazer zoom
              </button>
            </>
          )}
          <button
            type="button"
            className="neo-btn-ghost"
            onClick={() => {
              setZoom(null);
              setWholeDay((v) => !v);
            }}
          >
            {wholeDay ? 'Só o trecho com dados' : 'Dia inteiro'}
          </button>
        </div>
      </div>
      <p className="neo-desc">
        Refeita do log de sinais pela mesma máquina que roda ao vivo. Passe o mouse para ver a hora exata e o
        motivo; perto de uma mudança de estado o cursor gruda nela. Arraste para ampliar um trecho, clique para
        fixar os detalhes (← → andam entre as mudanças). Triângulos são gatilhos de chegada; os risquinhos
        embaixo, os sinais recebidos.
      </p>

      {lanes.length === 0 && <p className="neo-muted">Nenhum sinal neste dia.</p>}

      {lanes.map((lane, n) => {
        const hot = hover && hover.lane === lane.id ? hovered : null;
        const hotSeg = hot && !hot.atCut ? hot.seg : null;
        return (
          <div key={lane.id} className="neo-presence-device">
            {lanes.length > 1 && <div className="neo-meta-faint">{lane.id.slice(0, 8)}</div>}
            <div
              className="neo-presence-lane"
              onPointerDown={(e) => onDown(e, lane)}
              onPointerMove={(e) => onMove(e, lane)}
              onPointerUp={(e) => onUp(e, lane)}
              onPointerLeave={() => !drag && setHover(null)}
              onPointerCancel={() => {
                setDrag(null);
                setHover(null);
              }}
            >
              <div className="neo-presence-track">
                {layers[n].segs}
                {hotSeg && (
                  <div
                    className="neo-presence-hot"
                    style={{
                      left: `${Math.max(pct(hotSeg.a), 0)}%`,
                      width: `${Math.max(Math.min(pct(hotSeg.b), 100) - Math.max(pct(hotSeg.a), 0), 0.08)}%`,
                    }}
                  />
                )}
                {layers[n].trigs}
                {isToday && now >= view.start && now <= view.end && (
                  <div className="neo-presence-now-mark" style={{ left: `${pct(now)}%` }} />
                )}
              </div>
              <div className="neo-presence-rug">{layers[n].rug}</div>

              {pin && pin.device === lane.id && pin.t >= view.start && pin.t <= view.end && (
                <div className="neo-presence-pin" style={{ left: `${pct(pin.t)}%` }} />
              )}
              {hot && (
                <div
                  className={`neo-presence-cross${hover?.snapped ? ' is-snap' : ''}`}
                  style={{ left: `${pct(hot.t)}%` }}
                />
              )}
              {dragging && dragging.lane === lane.id && (
                <div
                  className="neo-presence-brush"
                  style={{ left: Math.min(dragging.x0, dragging.x1), width: Math.abs(dragging.x1 - dragging.x0) }}
                />
              )}
            </div>
          </div>
        );
      })}

      <div className="neo-presence-hours">
        {ticks.map((t) => {
          const p = pct(t);
          return (
            <span
              key={t}
              style={{
                left: `${p}%`,
                transform: p < 2 ? 'none' : p > 98 ? 'translateX(-100%)' : 'translateX(-50%)',
              }}
            >
              {fmt.hm(new Date(t).toISOString())}
            </span>
          );
        })}
      </div>

      <div className="neo-presence-legend">
        {(['active', 'busy', 'away', 'unknown'] as PState[]).map((s) => (
          <span key={s}>
            <i className={`neo-presence-swatch is-${s}`} /> {STATE_LABEL[s]}{' '}
            <span className="neo-meta-value">{minutes(totals[s])}</span>
          </span>
        ))}
        <span>
          <i className="neo-presence-rugkey is-event" /> evento
        </span>
        <span>
          <i className="neo-presence-rugkey is-routine" /> heartbeat
        </span>
      </div>

      {pinned && (
        <div className="neo-presence-pinned">
          <div className="neo-presence-pinned-head">
            <strong>
              {titleOf(pinned)}
              {lanes.length > 1 && <span className="neo-meta-faint"> · {pinned.lane.id.slice(0, 8)}</span>}
            </strong>
            <div className="neo-presence-head-actions">
              <button type="button" className="neo-btn-ghost" onClick={() => jump(-1)} title="Mudança anterior (←)">
                ← Anterior
              </button>
              <button type="button" className="neo-btn-ghost" onClick={() => jump(1)} title="Próxima mudança (→)">
                Próxima →
              </button>
              <button
                type="button"
                className="neo-btn-ghost"
                onClick={() => setZoom(clampView(pinned.t - PIN_ZOOM_MS, pinned.t + PIN_ZOOM_MS))}
              >
                Ampliar ±15 min
              </button>
              <button type="button" className="neo-btn-ghost" onClick={() => onPin(null)} title="Fechar (Esc)">
                Fechar
              </button>
            </div>
          </div>
          <DetailRows d={pinned} ctx={ctx} />
          {nearSignals && (nearSignals.before.length > 0 || nearSignals.later.length > 0) && (
            <table className="neo-presence-table">
              <thead>
                <tr>
                  <th>Hora</th>
                  <th>Δ</th>
                  <th>Sinal</th>
                  <th>Ocioso</th>
                  <th>App em frente</th>
                  <th>Mic</th>
                </tr>
              </thead>
              <tbody>
                {nearSignals.before.map((s) => sigRow(s, pinned.cause))}
                <tr className="neo-presence-mark-row">
                  <td colSpan={6}>
                    ▸ {fmt.at(pinned.t)}
                    {pinned.atCut && pinned.prevSeg && pinned.seg
                      ? ` · ${STATE_LABEL[pinned.prevSeg.state]} → ${STATE_LABEL[pinned.seg.state]}`
                      : pinned.seg
                        ? ` · ${STATE_LABEL[pinned.seg.state]}`
                        : ''}
                  </td>
                </tr>
                {nearSignals.later.map((s) => sigRow(s, pinned.cause))}
              </tbody>
            </table>
          )}
        </div>
      )}

      {hover && tipStyle && (hovered || dragging) && (
        <div className="neo-presence-tip" style={tipStyle}>
          {dragging ? (
            <>
              <div className="neo-presence-tip-title">Soltar para ampliar</div>
              <div>
                {fmt.at(Math.min(dragging.t0, dragging.t1))} → {fmt.at(Math.max(dragging.t0, dragging.t1))} (
                {duration(Math.abs(dragging.t1 - dragging.t0))})
              </div>
            </>
          ) : (
            hovered && (
              <>
                <div className={`neo-presence-tip-title${hovered.atCut ? ' is-cut' : ''}`}>{titleOf(hovered)}</div>
                <DetailRows d={hovered} ctx={ctx} />
                <div className="neo-presence-tip-foot">clique para fixar · arraste para ampliar</div>
              </>
            )
          )}
        </div>
      )}
    </>
  );
};

export default PresenceTimeline;
