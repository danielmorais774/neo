// Conversas com mensagem nova que chegou com outra conversa aberta (regra da
// bolha, neo-core/docs/canais-plan.md §10). O `chat_message` de um job, de um
// aviso ou de uma liberação só vira bolha na conversa DONA dele; se ela não é a
// aberta, o texto já está salvo no histórico dela pelo core, e aqui fica só a
// marca "novo" na lista até ele abrir a conversa.
//
// Store de módulo pelo mesmo motivo do lib/activeSession.ts. Guardada no
// localStorage (um aparelho, um dono): conveniência, e funciona sem ele.

import { useSyncExternalStore } from 'react';

const STORAGE_KEY = 'neo.unreadSessions';
/** Teto da lista: marca velha de conversa apagada não pode crescer para sempre. */
const MAX_ENTRIES = 50;

function load(): string[] {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    const parsed = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed) ? parsed.filter((id) => typeof id === 'string' && id) : [];
  } catch {
    return [];
  }
}

let current: ReadonlySet<string> = new Set(load());
const listeners = new Set<() => void>();

function commit(next: Set<string>): void {
  current = next;
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify([...next].slice(-MAX_ENTRIES)));
  } catch {
    /* sem storage, a marca vive só até fechar o app */
  }
  listeners.forEach((notify) => notify());
}

export function markSessionUnread(sessionId: string): void {
  if (!sessionId || current.has(sessionId)) return;
  const next = new Set(current);
  next.add(sessionId);
  commit(next);
}

export function clearSessionUnread(sessionId: string): void {
  if (!sessionId || !current.has(sessionId)) return;
  const next = new Set(current);
  next.delete(sessionId);
  commit(next);
}

function subscribe(notify: () => void): () => void {
  listeners.add(notify);
  return () => {
    listeners.delete(notify);
  };
}

function getSnapshot(): ReadonlySet<string> {
  return current;
}

export function useUnreadSessions(): ReadonlySet<string> {
  return useSyncExternalStore(subscribe, getSnapshot);
}

/** A regra da bolha: o `chat_message` entra como bolha só na conversa dona.
 *  Sem dono (`session_id` vazio) ou com dono que não é a aberta: não entra. Sem
 *  conversa aberta conhecida também não, porque não há como provar que é a dona. */
export function belongsToOpenConversation(ownerSessionId: string, openSessionId: string): boolean {
  const owner = ownerSessionId.trim();
  return Boolean(owner) && owner === openSessionId.trim();
}
