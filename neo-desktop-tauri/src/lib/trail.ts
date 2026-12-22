// Trilha de pensamento: o andamento de um job vira linha discreta e, quando a
// entrega do job chega, se recolhe no ⓘ dela.
// Plano: neo-core/docs/resposta-final-e-bastidores-plan.md (C5).
//
// A decisão de PAPEL é do core (`display` no histórico e na notificação). Ao vivo
// a resposta do turno chega pelo `complete`, que não tem `display`, mas tem os
// `jobs` que ela abriu: é o mesmo critério do core (`papel_da_mensagem`), então
// ao vivo e na conversa reaberta o desenho é igual.

import type { Message, MessageDisplay } from '../types';

/** Papel da mensagem na trilha, ou `null` quando ela é uma mensagem comum. */
export function displayOf(m: Message): MessageDisplay | null {
  if (m.display && m.display.group?.length) return m.display;
  if (m.role !== 'assistant') return null;
  const jobId = String(m.details?.jobId || '').trim();
  if (m.details?.eventType === 'agent_job_result' && jobId) {
    return { role: 'final', group: [jobId] };
  }
  if (m.jobs?.length && (m.messageType === 'text' || m.messageType === 'result')) {
    return { role: 'progress', group: m.jobs.map((j) => j.id) };
  }
  return null;
}

/** Frase curta demais não diz nada sozinha ("Fechado.", "Pronto."): junta-se
 *  à seguinte até ter pelo menos isto. */
const MIN_SENTENCE = 40;

/** A primeira frase, sem markdown, até `max` caracteres. É o texto da linha de
 *  pensamento; o resto abre com um clique. */
export function firstSentence(text: string, max = 140): string {
  const plain = (text || '')
    .replace(/\[\[[A-Z]+:[^\]]*\]\]/g, ' ') // marcadores [[IMAGE:…]], [[FILE:…]]
    .replace(/```[\s\S]*?```/g, ' ')
    .replace(/[*_`#>]/g, '')
    .replace(/\s+/g, ' ')
    .trim();
  const sentences = plain.match(/[^.!?…]+(?:[.!?…]+|$)/g) ?? [plain];
  let first = '';
  for (const sentence of sentences) {
    first = `${first} ${sentence.trim()}`.trim();
    if (first.length >= MIN_SENTENCE) break;
  }
  if (first.length <= max) return first;
  const cut = first.slice(0, max);
  const lastSpace = cut.lastIndexOf(' ');
  return `${(lastSpace > max * 0.6 ? cut.slice(0, lastSpace) : cut).trimEnd()}…`;
}

// A entrega com trilha é um objeto NOVO; sem cache, toda mudança na lista criaria
// outro e a bolha (memo) re-renderizaria à toa. A chave é a própria entrega + os
// ids da trilha.
const cache = new WeakMap<Message, { key: string; value: Message }>();

function withTrail(final: Message, trail: Message[]): Message {
  const key = trail.map((m) => `${m.id}:${m.content.length}`).join('|');
  const hit = cache.get(final);
  if (hit && hit.key === key) return hit.value;
  const value = { ...final, trail };
  cache.set(final, { key, value });
  return value;
}

/**
 * A lista que a conversa desenha: o andamento cuja entrega JÁ chegou sai da linha
 * do tempo e vai para `trail` da entrega. Andamento sem entrega fica (ele é a
 * única notícia daquele trabalho). A ordem nunca muda.
 *
 * Uma resposta que abriu dois jobs só se recolhe quando os dois entregaram, e vai
 * para a entrega que chegou por último.
 */
export function groupTrail(messages: Message[]): Message[] {
  const finals = new Map<string, number>();
  messages.forEach((m, i) => {
    const d = displayOf(m);
    if (d?.role !== 'final') return;
    for (const g of d.group) if (!finals.has(g)) finals.set(g, i);
  });
  if (!finals.size) return messages;

  const trails = new Map<number, Message[]>();
  const hidden = new Set<number>();
  messages.forEach((m, i) => {
    const d = displayOf(m);
    if (d?.role !== 'progress') return;
    const targets = d.group.map((g) => finals.get(g));
    if (!targets.length || targets.some((t) => t === undefined || t < i)) return;
    const target = Math.max(...(targets as number[]));
    hidden.add(i);
    trails.set(target, [...(trails.get(target) ?? []), m]);
  });
  if (!hidden.size) return messages;

  const out: Message[] = [];
  messages.forEach((m, i) => {
    if (hidden.has(i)) return;
    const trail = trails.get(i);
    out.push(trail ? withTrail(m, trail) : m);
  });
  return out;
}
