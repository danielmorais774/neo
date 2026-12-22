// Pedidos de liberação pendentes, para a lateral "Pendências" (F2 do plano
// arquivos-do-pedido-e-liberacoes, item 6).
//
// O servidor é a fonte da verdade: o card flutuante pode ser fechado, perdido por
// aparelho fora do ar ou nunca aparecer (janela de silêncio, app fechado), e o
// pedido continua pendente até ele decidir ou expirar. Por isso esta lista não
// depende de notificação: lê `GET /liberacoes/minhas` ao abrir, ao voltar à janela,
// ao fim de cada turno (é quando o pedido costuma nascer), a cada volta do relógio
// e quando o desktop reconecta ao core.
//
// Store de módulo, como `useJobs`: nada disto re-renderiza o ChatPage.

import { useSyncExternalStore } from 'react';
import type { ReleaseItem } from '../lib/tauriApi';

export interface ReleasesSnapshot {
  releases: ReleaseItem[];
  status: 'idle' | 'loading' | 'ready' | 'error';
  error: string;
}

/** Há pedido pendente: confere de perto, o prazo do card é de 15 minutos. */
const FAST_POLL_MS = 10_000;
const SLOW_POLL_MS = 30_000;

let snapshot: ReleasesSnapshot = { releases: [], status: 'idle', error: '' };
const listeners = new Set<() => void>();
let timer: number | undefined;
let inflight: Promise<void> | null = null;
let again = false;
let stopAgentEvents: (() => void) | undefined;

function emit(next: ReleasesSnapshot): void {
  snapshot = next;
  listeners.forEach((notify) => notify());
}

function schedule(): void {
  window.clearTimeout(timer);
  timer = undefined;
  if (!listeners.size || document.hidden) return;
  timer = window.setTimeout(
    () => void refreshReleases(),
    snapshot.releases.length ? FAST_POLL_MS : SLOW_POLL_MS,
  );
}

/** Busca agora. Pedido durante uma busca vira mais uma volta no fim dela: depois de
 *  decidir, a resposta em voo pode ainda trazer o pedido. */
export function refreshReleases(): Promise<void> {
  if (inflight) {
    again = true;
    return inflight;
  }
  if (snapshot.status === 'idle') emit({ ...snapshot, status: 'loading' });
  inflight = (async () => {
    try {
      const page = await window.electronAPI?.listPendingReleases();
      emit({ releases: page?.liberacoes ?? [], status: 'ready', error: '' });
    } catch (err) {
      // Aparelho não pareado ou core fora: com lista na tela, mantém a lista.
      console.warn('[Neo] Pendências de liberação não vieram:', err);
      emit({ ...snapshot, status: snapshot.releases.length ? 'ready' : 'error', error: String(err) });
    } finally {
      inflight = null;
      if (again && listeners.size) {
        again = false;
        void refreshReleases();
      } else {
        again = false;
        schedule();
      }
    }
  })();
  return inflight;
}

function onVisibility(): void {
  if (document.hidden) {
    window.clearTimeout(timer);
    timer = undefined;
  } else if (listeners.size) {
    void refreshReleases();
  }
}

function onOnline(): void {
  if (listeners.size) void refreshReleases();
}

function start(): void {
  document.addEventListener('visibilitychange', onVisibility);
  // Voltou a rede (reconexão): o card que saiu enquanto estava fora do ar não chegou.
  window.addEventListener('online', onOnline);
  window.addEventListener('focus', onOnline);
  stopAgentEvents = window.electronAPI?.onAgentEvent((event) => {
    if (event.type === 'complete') void refreshReleases();
  });
  void refreshReleases();
}

function stop(): void {
  document.removeEventListener('visibilitychange', onVisibility);
  window.removeEventListener('online', onOnline);
  window.removeEventListener('focus', onOnline);
  stopAgentEvents?.();
  stopAgentEvents = undefined;
  window.clearTimeout(timer);
  timer = undefined;
}

function subscribe(notify: () => void): () => void {
  listeners.add(notify);
  if (listeners.size === 1) start();
  return () => {
    listeners.delete(notify);
    if (listeners.size === 0) stop();
  };
}

function getSnapshot(): ReleasesSnapshot {
  return snapshot;
}

export function useReleases(): ReleasesSnapshot {
  return useSyncExternalStore(subscribe, getSnapshot);
}
