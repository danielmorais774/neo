/* Tipos, rótulos e formatadores da tela Presença (PresencePanel + PresenceTimeline). */

export const HOUR_MS = 3600 * 1000;
export const DAY_MS = 24 * HOUR_MS;

export type PState = 'away' | 'active' | 'busy' | 'unknown';

export interface Segment {
  state: PState;
  start: string;
  end: string;
  /** O que causou a ENTRADA neste estado (evento, ``idle``, ``silence`` ou ``no_data``). */
  reason: string;
  busy: string[];
}

export interface Trigger {
  kind: 'first_of_day' | 'arrival';
  ts: string;
  away_for_s: number | null;
  late: boolean;
  event: string;
}

export interface DeviceDay {
  device_id: string;
  segments: Segment[];
  triggers: Trigger[];
}

export interface SignalRow {
  ts: string;
  event: string;
  idle_s: number | null;
  late: boolean;
  device_id: string;
  app: string | null;
  mic_users: string[];
}

export interface Fmt {
  hm: (iso: string | null) => string;
  hms: (iso: string | null) => string;
  /** Mesmo que ``hms``, de um instante em ms. */
  at: (ms: number) => string;
}

export const STATE_LABEL: Record<PState, string> = {
  active: 'Ativo',
  busy: 'Ocupado',
  away: 'Ausente',
  unknown: 'Desconhecido',
};

export const TRIGGER_LABEL: Record<string, string> = {
  first_of_day: 'Bom dia',
  arrival: 'Chegada',
};

export const REASON_LABEL: Record<string, string> = {
  idle: 'pausa sem input',
  silence: 'sinais pararam',
  no_data: 'sem dados',
  context: 'contexto mudou',
  unlocked: 'desbloqueou',
  locked: 'bloqueou',
  resumed: 'voltou a mexer',
  app_opened: 'abriu o app',
  screen_sleep: 'tela apagou',
  system_sleep: 'Mac dormiu',
  session_inactive: 'trocou de usuário',
  session_active: 'voltou ao usuário',
  screensaver_start: 'protetor de tela',
  heartbeat: 'heartbeat',
};

export const reasonLabel = (r: string) => REASON_LABEL[r] ?? r;

/** ``mic:zoom.us`` → "microfone: zoom.us" (core/presence/state.py:busy_reasons). */
export function busyLabel(b: string): string {
  const [kind, rest] = b.split(/:(.*)/s);
  if (kind === 'mic') return `microfone: ${rest}`;
  if (kind === 'meeting_app') return `reunião: ${rest}`;
  if (kind === 'fullscreen') return 'tela cheia';
  if (kind === 'neo_live') return 'Neo Live';
  return b;
}

/** Duração redonda (totais): "42 min", "5h28". */
export function minutes(ms: number): string {
  const m = Math.round(ms / 60000);
  if (m < 60) return `${m} min`;
  return `${Math.floor(m / 60)}h${String(m % 60).padStart(2, '0')}`;
}

/** Duração precisa (detalhe): "42 s", "3 min 12 s", "1h05". */
export function duration(ms: number): string {
  const s = Math.round(Math.abs(ms) / 1000);
  if (s < 60) return `${s} s`;
  const m = Math.floor(s / 60);
  if (m < 60) return s % 60 ? `${m} min ${s % 60} s` : `${m} min`;
  return `${Math.floor(m / 60)}h${String(m % 60).padStart(2, '0')}`;
}
