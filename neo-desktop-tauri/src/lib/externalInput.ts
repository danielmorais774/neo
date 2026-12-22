// Entrada externa (POST 127.0.0.1:17873/v1/input — src-tauri/src/entrada.rs): um
// agente local põe uma mensagem no chat como se o Daniel tivesse digitado. O Rust
// valida e decide o id da conversa; aqui ela entra na fila até o ChatPage tratar,
// e o ChatPage responde (ack) se aceitou. Doc: neo-core/docs/desktop-entrada-externa.md.
//
// **Um listener nativo, nunca dois.** Mesmo motivo do barramento do `agent-event`
// (tauriApi.ts): `listen()` por efeito vazava um segundo listener no StrictMode e no
// HMR, e o evento chegava em dobro. Aqui isso seria o MESMO pedido virando dois
// turnos. O estado mora no globalThis para sobreviver ao HMR deste módulo.
//
// **Fila, e não chamada direta.** O ChatPage só existe na aba Chat. Com a aba
// Dispositivos aberta o pedido espera na fila, o App volta para o Chat (ouvindo
// `onExternalInputArrived`) e o ChatPage, ao montar, drena a fila.

import { invoke } from '@tauri-apps/api/core';
import { listen } from '@tauri-apps/api/event';

export interface ExternalInput {
  requestId: string;
  text: string;
  /** A conversa onde a mensagem entra: nova (gerada pelo Rust) ou existente. */
  sessionId: string;
  isNew: boolean;
  mode?: 'live';
  /** epoch ms: depois disto o Rust já respondeu 503, então não roda. */
  deadlineMs: number;
}

export interface ExternalInputAck {
  ok: boolean;
  /** `busy` = turno em andamento (o HTTP vira 409). */
  code?: 'busy' | 'error';
  error?: string;
  openSessionId?: string;
}

/** Trata um pedido. Chama `ack` assim que decidir (antes de trocar de conversa e
 *  rodar o turno) e só resolve quando terminar — a fila espera por ele. */
export type ExternalInputHandler = (
  req: ExternalInput,
  ack: (a: ExternalInputAck) => void
) => Promise<void>;

interface ExternalInputBus {
  started: boolean;
  queue: ExternalInput[];
  handler: ExternalInputHandler | null;
  arrived: Set<() => void>;
  draining: boolean;
}

const bus: ExternalInputBus = ((
  globalThis as unknown as { __neoExternalInputBus?: ExternalInputBus }
).__neoExternalInputBus ??= {
  started: false,
  queue: [],
  handler: null,
  arrived: new Set(),
  draining: false,
});

function sendAck(requestId: string, ack: ExternalInputAck): void {
  invoke('external_input_ack', { requestId, ack }).catch((err) =>
    console.warn('[externalInput] ack não chegou ao Rust (prazo vencido?):', err)
  );
}

function ensureListener(): void {
  if (bus.started) return;
  bus.started = true;
  void listen<ExternalInput>('external-input', (event) => {
    bus.queue.push(event.payload);
    for (const cb of [...bus.arrived]) {
      try {
        cb();
      } catch (err) {
        console.error('[externalInput] subscriber threw:', err);
      }
    }
    void drain();
  });
}

async function drain(): Promise<void> {
  if (bus.draining) return;
  bus.draining = true;
  try {
    while (bus.handler && bus.queue.length) {
      const req = bus.queue.shift()!;
      // O HTTP já respondeu 503 a este: rodar agora seria um turno que ninguém pediu.
      if (Date.now() > req.deadlineMs) {
        console.warn('[externalInput] pedido vencido, descartado:', req.requestId);
        continue;
      }
      let acked = false;
      const ack = (a: ExternalInputAck) => {
        if (acked) return;
        acked = true;
        sendAck(req.requestId, a);
      };
      try {
        await bus.handler(req, ack);
      } catch (err) {
        console.error('[externalInput] handler falhou:', err);
        ack({ ok: false, code: 'error', error: String(err) });
      }
      // Handler que terminou sem decidir não deixa o HTTP esperando o prazo.
      ack({ ok: false, code: 'error', error: 'o chat não decidiu' });
    }
  } finally {
    bus.draining = false;
  }
}

/** O ChatPage registra quem trata (um por vez). Devolve o "desregistrar". */
export function setExternalInputHandler(handler: ExternalInputHandler): () => void {
  ensureListener();
  bus.handler = handler;
  void drain();
  return () => {
    if (bus.handler === handler) bus.handler = null;
  };
}

/** Avisa que chegou um pedido (o App usa para mostrar o chat). */
export function onExternalInputArrived(cb: () => void): () => void {
  ensureListener();
  bus.arrived.add(cb);
  return () => {
    bus.arrived.delete(cb);
  };
}
