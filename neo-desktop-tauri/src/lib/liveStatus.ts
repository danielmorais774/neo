// O Modo Live do app está aberto? (o overlay mora no ChatPage)
//
// O App precisa saber para mostrar o chat (com o overlay) por cima de um canal
// aberto no centro: com o ChatPage escondido, a wake word abriria um Live
// invisível. Store de módulo pelo mesmo motivo do lib/activeSession.ts.

import { useSyncExternalStore } from 'react';

let active = false;
const listeners = new Set<() => void>();

export function setLiveActive(next: boolean): void {
  if (next === active) return;
  active = next;
  listeners.forEach((notify) => notify());
}

export function useLiveActive(): boolean {
  return useSyncExternalStore(
    (notify) => {
      listeners.add(notify);
      return () => {
        listeners.delete(notify);
      };
    },
    () => active,
  );
}

/** Pede ao ChatPage para abrir o Live num canal (botão "Live no # geral"). */
export function requestLiveInChannel(channel: string): void {
  window.dispatchEvent(new CustomEvent('neo-live-channel', { detail: { channel } }));
}
