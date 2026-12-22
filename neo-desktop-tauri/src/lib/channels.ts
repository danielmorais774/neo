// Canais em blocos (neo-core/docs/canais-plan.md §8, §9). Um canal (#geral,
// #agenda) agrega as sessões que nascem do Neo; cada sessão é um bloco.
//
// Stores de módulo, como lib/activeSession.ts: a coluna da esquerda e a vista do
// canal leem daqui sem fazer o ChatPage re-renderizar. Só consultam o core com
// alguém inscrito.

import { useSyncExternalStore } from 'react';
import type { NeoNotification } from '../types/electron';
import type { GeneratedFile } from '../types/message';

// ── Tipos (a forma do JSON de /api/v1/channels) ──────────────────────────────

export interface ChannelInfo {
  slug: string;
  name: string;
  kind: 'general' | 'schedule' | string;
  live: boolean;
  position: number;
  blocks: number;
  last_activity_at: string | null;
}

export interface BlockLink {
  session_id: string;
  title: string;
}

export interface BlockMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  created_at: string | null;
  source?: string | null;
  rule?: string | null;
  moved?: boolean;
  trigger?: string | null;
  links?: BlockLink[];
  input_source?: string | null;
  /** Execução da agenda que ficou calada, e o motivo ("estado igual ao anterior", …). */
  silenced?: string | null;
  /** Arquivos entregues na mensagem (file_save, repasse da tarefa à parte): o botão de baixar. */
  files?: GeneratedFile[];
}

export interface BlockTask {
  id: string;
  name: string;
  enabled: boolean;
  next_run_at: string | null;
  last_status: string | null;
  only_if_changed: boolean;
  run_count: number;
  /** A memória que vale (o core aplica a regra: "só se mudar" liga, aviso fixo desliga). */
  memory?: boolean;
  memory_reason?: string;
  /** O estado que a próxima execução vai receber (vazio sem memória). */
  memory_state?: string;
  memory_state_at?: string | null;
}

export interface ChannelBlock {
  session_id: string;
  key: string | null;
  status: string;
  title: string | null;
  keywords: string[];
  message_count: number;
  started_at: string | null;
  last_activity_at: string | null;
  messages: BlockMessage[];
  task?: BlockTask;
}

export interface RouteStep {
  rule: string;
  matched: boolean;
  note: string;
}

export interface RoutePreview {
  rule: string;
  channel: string;
  session_id: string | null;
  title: string;
  why: string;
  bridge_to: string | null;
  steps: RouteStep[];
  /** O código não tem certeza: vale pedir de novo com `judge` (o modelo leve confere, R4). */
  judge_wanted?: boolean;
  /** O que o modelo disse, quando ele foi consultado (ou o veredito guardado da prévia). */
  judge?: { letter: string | null; certeza: string | null; motivo: string | null; ms: number | null;
    error: string | null; cached?: boolean | null };
}

/** `pick` que pede um bloco novo só para a próxima mensagem (o `PICK_NEW` do router.py). */
export const PICK_NEW = 'new';

/** Um chip do compositor (canais-contexto-plan §9): o texto e o bloco de onde ele saiu. */
export interface Suggestion {
  text: string;
  session_id: string;
  title: string;
}

export interface Suggestions {
  enabled: boolean;
  based_on: string | null;
  items: Suggestion[];
  /** O Neo ainda está respondendo: os chips vêm depois da resposta. */
  waiting?: boolean;
}

/** O que cada regra quer dizer (o "por quê?" do compositor). */
export const RULE_NAMES: Record<string, string> = {
  R1: 'você escolheu',
  R2: 'responde a uma pergunta do Neo',
  R3: 'cita o assunto de um bloco',
  R4: 'o modelo leu os blocos',
  R5: 'continua o bloco em foco',
  R6: 'assunto novo',
};

/** Bloco parado há mais que isto conta como encerrado (o `block_idle_min` do core). */
const BLOCK_IDLE_MIN = 30;

// ── Datas ────────────────────────────────────────────────────────────────────

/** O core manda `timestamp without time zone` em UTC, às vezes sem o "Z". */
export function parseUtc(iso: string | null | undefined): Date | null {
  if (!iso) return null;
  const s = /[zZ]|[+-]\d\d:?\d\d$/.test(iso) ? iso : `${iso}Z`;
  const d = new Date(s);
  return Number.isNaN(d.getTime()) ? null : d;
}

export function hhmm(d: Date | null): string {
  if (!d) return '';
  return d.toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' });
}

export function whenLabel(d: Date | null, now = new Date()): string {
  if (!d) return '';
  const sameDay = d.toDateString() === now.toDateString();
  if (sameDay) return hhmm(d);
  return `${d.toLocaleDateString('pt-BR', { day: '2-digit', month: '2-digit' })} ${hhmm(d)}`;
}

export function blockClosed(block: ChannelBlock, now = new Date()): boolean {
  if (block.task) return false; // bloco de tarefa nunca fecha (decisão 8 da agenda)
  const last = parseUtc(block.last_activity_at);
  return !last || now.getTime() - last.getTime() > BLOCK_IDLE_MIN * 60_000;
}

/** Que tipo de bloco é, pela chave (`day:`, `arrival:`, `task:`…). */
export function blockKind(block: Pick<ChannelBlock, 'key'>): { kind: string; label: string } {
  const key = block.key || '';
  const prefix = key.split(':')[0];
  switch (prefix) {
    case 'day':
      return { kind: 'day', label: 'Bom dia' };
    case 'arrival':
      return { kind: 'arrival', label: 'Enquanto você estava fora' };
    case 'routine':
      return { kind: 'routine', label: 'Rotina' };
    case 'reminder':
      return { kind: 'reminder', label: 'Lembrete' };
    case 'task':
      return { kind: 'task', label: 'Tarefa' };
    case 'bridge':
      return { kind: 'bridge', label: 'Ponte' };
    default:
      return { kind: 'talk', label: 'Conversa' };
  }
}

/** Bloco-ponte (D3): o id do bloco citado de outro canal. */
export function bridgeTarget(block: Pick<ChannelBlock, 'key'>): string | null {
  const key = block.key || '';
  return key.startsWith('bridge:') ? key.slice('bridge:'.length) : null;
}

// ── Chamadas (via Rust, com o token do aparelho) ─────────────────────────────

function api() {
  const e = window.electronAPI;
  if (!e?.channelsRequest) throw new Error('canais indisponíveis neste cliente');
  return e;
}

export const channelsApi = {
  list: () => api().channelsRequest<{ channels: ChannelInfo[] }>('GET', '/api/v1/channels'),
  create: (name: string) => api().channelsRequest<ChannelInfo>('POST', '/api/v1/channels', { name }),
  rename: (slug: string, name: string) =>
    api().channelsRequest<{ slug: string; name: string }>('PATCH', `/api/v1/channels/${encodeURIComponent(slug)}`, {
      name,
    }),
  remove: (slug: string) =>
    api().channelsRequest<{ deleted: boolean; blocks: number }>('DELETE', `/api/v1/channels/${encodeURIComponent(slug)}`),
  blocks: (slug: string, opts: { limit?: number; messages?: number; before?: string } = {}) => {
    const q = new URLSearchParams();
    if (opts.limit) q.set('limit', String(opts.limit));
    if (opts.messages !== undefined) q.set('messages', String(opts.messages));
    if (opts.before) q.set('before', opts.before);
    return api().channelsRequest<{ channel: string; blocks: ChannelBlock[]; count: number }>(
      'GET',
      `/api/v1/channels/${encodeURIComponent(slug)}/blocks?${q.toString()}`,
    );
  },
  preview: (slug: string, text: string, pick?: string | null, judge = false) =>
    api().channelsRequest<RoutePreview>('POST', `/api/v1/channels/${encodeURIComponent(slug)}/route`, {
      text,
      pick: pick || null,
      judge,
    }),
  /** Os chips do compositor: o core gera quando a última mensagem do canal muda. */
  suggestions: (slug: string) =>
    api().channelsRequest<Suggestions>('GET', `/api/v1/channels/${encodeURIComponent(slug)}/suggestions`),
  removeBlock: (sessionId: string) =>
    api().channelsRequest<{ deleted: boolean }>('DELETE', `/api/v1/channels/blocks/${encodeURIComponent(sessionId)}`),
  move: (messageId: string, target: string | 'new') =>
    api().channelsRequest<{ moved: string[]; from: string; to: string }>(
      'POST',
      `/api/v1/channels/messages/${encodeURIComponent(messageId)}/move`,
      { target_session_id: target },
    ),
};

// ── Canal aberto no centro ───────────────────────────────────────────────────

export interface OpenChannel {
  slug: string;
  /** Bloco para rolar até ele (Histórico da tarefa, "Abrir no canal"). */
  focus: string | null;
  /** Muda a cada pedido, para rolar de novo até o mesmo bloco. */
  nonce: number;
}

let openState: OpenChannel | null = null;
const openListeners = new Set<() => void>();

function setOpen(next: OpenChannel | null): void {
  openState = next;
  openListeners.forEach((notify) => notify());
}

export function openChannel(slug: string, focus: string | null = null): void {
  setOpen({ slug, focus, nonce: (openState?.nonce ?? 0) + 1 });
}

export function closeChannel(): void {
  if (openState) setOpen(null);
}

export function getOpenChannel(): OpenChannel | null {
  return openState;
}

export function useOpenChannel(): OpenChannel | null {
  return useSyncExternalStore(
    (notify) => {
      openListeners.add(notify);
      return () => {
        openListeners.delete(notify);
      };
    },
    () => openState,
  );
}

// Abrir uma conversa (seletor, Novo chat) fecha o canal: o centro volta ao chat.
if (typeof window !== 'undefined') {
  window.addEventListener('neo-load-session', () => closeChannel());
  window.addEventListener('neo-new-chat', () => closeChannel());
}

// ── "Visto" por canal (a linha "novidades desde" e o contador) ───────────────
// localStorage: um aparelho, um dono, como a marca de novo das conversas.

const SEEN_KEY = 'neo.channels.seen';

function loadSeen(): Record<string, string> {
  try {
    const raw = window.localStorage.getItem(SEEN_KEY);
    const parsed = raw ? JSON.parse(raw) : {};
    return parsed && typeof parsed === 'object' ? parsed : {};
  } catch {
    return {};
  }
}

let seen: Record<string, string> = loadSeen();
const seenListeners = new Set<() => void>();

export function channelSeenAt(slug: string): Date | null {
  return parseUtc(seen[slug] ?? null);
}

export function markChannelSeen(slug: string, at = new Date()): void {
  saveSeen({ ...seen, [slug]: at.toISOString() });
}

/** Canal renomeado leva o "visto" para o slug novo; apagado (`to` null) o perde. */
function moveSeen(from: string, to: string | null): void {
  const { [from]: at, ...rest } = seen;
  saveSeen(to && at ? { ...rest, [to]: at } : rest);
}

function saveSeen(next: Record<string, string>): void {
  seen = next;
  try {
    window.localStorage.setItem(SEEN_KEY, JSON.stringify(seen));
  } catch {
    /* sem storage, vale até fechar o app */
  }
  seenListeners.forEach((notify) => notify());
}

export function useChannelsSeen(): Record<string, string> {
  return useSyncExternalStore(
    (notify) => {
      seenListeners.add(notify);
      return () => {
        seenListeners.delete(notify);
      };
    },
    () => seen,
  );
}

// ── Lista de canais + índice bloco → canal ───────────────────────────────────

export interface ChannelSummary extends ChannelInfo {
  /** Última atividade de cada bloco: o contador sai disto com o "visto" da hora. */
  activity: (string | null)[];
  /** O bloco mais recente (o que a lista mostra embaixo do nome). */
  latest: ChannelBlock | null;
}

interface ChannelsSnapshot {
  channels: ChannelSummary[];
  /** session_id → slug, de todos os blocos lidos (links da volta, ponte). */
  blockIndex: Map<string, string>;
  status: 'idle' | 'loading' | 'ready' | 'error';
  error: string | null;
}

const REFRESH_MS = 60_000;
let snapshot: ChannelsSnapshot = { channels: [], blockIndex: new Map(), status: 'idle', error: null };
const listListeners = new Set<() => void>();
let timer: number | undefined;
let inflight: Promise<void> | null = null;
let stopNotifications: (() => void) | undefined;
let stopAgentEvents: (() => void) | undefined;
/** Quem mais quer saber quando um canal mexeu (a vista aberta). */
const activityListeners = new Set<(slug: string) => void>();

function emitList(next: ChannelsSnapshot): void {
  snapshot = next;
  listListeners.forEach((notify) => notify());
}

/** Blocos com mensagem depois do "visto" deste canal. */
export function unreadCount(ch: Pick<ChannelSummary, 'slug' | 'activity'>): number {
  const seenAt = channelSeenAt(ch.slug);
  if (!seenAt) return ch.activity.length;
  return ch.activity.filter((iso) => {
    const at = parseUtc(iso);
    return at !== null && at > seenAt;
  }).length;
}

export function refreshChannels(): Promise<void> {
  if (inflight) return inflight;
  if (snapshot.status === 'idle' || snapshot.status === 'error') {
    emitList({ ...snapshot, status: 'loading', error: null });
  }
  inflight = (async () => {
    try {
      const { channels } = await channelsApi.list();
      const index = new Map<string, string>();
      const summaries = await Promise.all(
        channels.map(async (ch) => {
          const { blocks } = await channelsApi.blocks(ch.slug, { limit: 40, messages: 0 });
          blocks.forEach((b) => index.set(b.session_id, ch.slug));
          return { ...ch, activity: blocks.map((b) => b.last_activity_at), latest: blocks[0] ?? null };
        }),
      );
      emitList({ channels: summaries, blockIndex: index, status: 'ready', error: null });
    } catch (err) {
      console.warn('[Neo] Canais não vieram:', err);
      emitList({ ...snapshot, status: snapshot.channels.length ? 'ready' : 'error', error: String(err) });
    } finally {
      inflight = null;
    }
  })();
  return inflight;
}

/** Relê a lista depois de uma mudança: uma leitura em andamento começou antes dela. */
async function reloadChannels(): Promise<void> {
  if (inflight) await inflight;
  await refreshChannels();
}

/** Cria o canal, relê a lista e abre o canal novo no centro. */
export async function createChannel(name: string): Promise<void> {
  const created = await channelsApi.create(name);
  await reloadChannels();
  openChannel(created.slug);
}

export async function renameChannel(slug: string, name: string): Promise<void> {
  const renamed = await channelsApi.rename(slug, name);
  moveSeen(slug, renamed.slug);
  await reloadChannels();
  // Só troca o centro se é este o canal aberto (a vista remonta no slug novo).
  if (renamed.slug !== slug && openState?.slug === slug) openChannel(renamed.slug);
}

export async function deleteChannel(slug: string): Promise<void> {
  await channelsApi.remove(slug);
  if (openState?.slug === slug) closeChannel();
  moveSeen(slug, null);
  await reloadChannels();
}

/** Os canais do core (`DEFAULT_CHANNELS`): não renomeiam nem apagam. */
export function isOwnChannel(slug: string): boolean {
  return slug !== 'geral' && slug !== 'agenda';
}

/** A frase do core, sem o "neo-core respondeu 409 Conflict:" que o Rust põe na frente. */
export function channelError(err: unknown): string {
  return String(err).replace(/^.*neo-core respondeu [^:]*:\s*/, '');
}

/** Um aviso do Neo é de um canal? (`payload.channel`, ou o disparo da agenda). */
export function channelOfNotification(n: Pick<NeoNotification, 'payload'> | null | undefined): string | null {
  const payload = ((n && n.payload) || {}) as Record<string, unknown>;
  const ch = String(payload.channel || '').trim();
  if (ch) return ch;
  if (payload.source === 'schedule') return 'agenda';
  const sid = String(payload.session_id || '').trim();
  return (sid && snapshot.blockIndex.get(sid)) || null;
}

/** Avisa quem está olhando um canal que ele mexeu (mensagem nova, envio). */
export function notifyChannelActivity(slug: string): void {
  activityListeners.forEach((fn) => fn(slug));
  void refreshChannels();
}

export function onChannelActivity(fn: (slug: string) => void): () => void {
  activityListeners.add(fn);
  return () => {
    activityListeners.delete(fn);
  };
}

function subscribeList(notify: () => void): () => void {
  listListeners.add(notify);
  if (listListeners.size === 1) {
    void refreshChannels();
    timer = window.setInterval(() => void refreshChannels(), REFRESH_MS);
    stopNotifications = window.electronAPI?.onNotification?.((n: NeoNotification) => {
      if (String(n?.kind || '') !== 'chat_message') return;
      const slug = channelOfNotification(n);
      if (slug) notifyChannelActivity(slug);
    });
    // Live de canal (wake word, notch): o turno terminou num bloco do canal.
    stopAgentEvents = window.electronAPI?.onAgentEvent?.((event) => {
      const slug = String(event.data?.channel || '');
      if (slug && (event.type === 'complete' || event.type === 'error')) notifyChannelActivity(slug);
    });
  }
  return () => {
    listListeners.delete(notify);
    if (listListeners.size === 0) {
      if (timer !== undefined) window.clearInterval(timer);
      timer = undefined;
      stopNotifications?.();
      stopNotifications = undefined;
      stopAgentEvents?.();
      stopAgentEvents = undefined;
    }
  };
}

export function useChannels(): ChannelsSnapshot {
  return useSyncExternalStore(subscribeList, () => snapshot);
}

export function getBlockIndex(): Map<string, string> {
  return snapshot.blockIndex;
}
