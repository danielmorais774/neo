// Uma busca por imagem, mesmo com o cartão montando várias vezes.
//
// O cartão remonta muito: a lista do chat é virtualizada (bolha que sai da tela
// desmonta) e o StrictMode monta duas vezes em dev. Sem isto, cada remontagem
// baixava tudo de novo pelo túnel: 20 imagens viravam 40 pedidos (sessão 3cd719f8).
//
// Só o catálogo (`file:<id>`) fica guardado, porque o conteúdo de um id não muda.
// Arquivo do disco muda no mesmo caminho (print sobrescrito) e é relido sempre;
// dele só se aproveita a busca que ainda está em andamento. Falha nunca é guardada.

import type { ChatImage } from './tauriApi';

/** Teto da soma das data URLs guardadas (em caracteres). */
const MAX_CACHED_CHARS = 48 * 1024 * 1024;

/** Mais antiga primeiro (Map preserva a ordem de inserção). */
const ready = new Map<string, ChatImage>();
const inFlight = new Map<string, Promise<ChatImage>>();
let cachedChars = 0;

function remember(source: string, image: ChatImage): void {
  const size = image.dataUrl.length;
  if (!/^file:/i.test(source) || ready.has(source) || size > MAX_CACHED_CHARS) return;
  ready.set(source, image);
  cachedChars += size;
  for (const [oldest, old] of ready) {
    if (cachedChars <= MAX_CACHED_CHARS) break;
    ready.delete(oldest);
    cachedChars -= old.dataUrl.length;
  }
}

/** Imagem já baixada, para o cartão remontar sem piscar nem mudar de altura. */
export function cachedChatImage(source: string): ChatImage | undefined {
  const image = ready.get(source);
  if (image) {
    // Vai para o fim da fila de descarte.
    ready.delete(source);
    ready.set(source, image);
  }
  return image;
}

export function loadChatImage(source: string): Promise<ChatImage> {
  const cached = cachedChatImage(source);
  if (cached) return Promise.resolve(cached);

  const running = inFlight.get(source);
  if (running) return running;

  const api = window.electronAPI;
  if (!api?.loadChatImage) {
    return Promise.reject(new Error('Este app não sabe carregar imagens (build antigo).'));
  }
  const load = api
    .loadChatImage(source)
    .then((image) => {
      remember(source, image);
      return image;
    })
    .finally(() => inFlight.delete(source));
  inFlight.set(source, load);
  return load;
}
