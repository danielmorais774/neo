// "Tentar de novo" num turno que falhou, só no desktop (canais-plan.md §9.1).
//
// O core fecha o turno derrubado com uma frase fixa salva como resposta (`_fail_turn`
// no ai_service). O botão reenvia a mesma mensagem pelo caminho normal, então o banco
// fica com "X → falha → X → resposta"; a tela esconde o primeiro par.

/** Começo das duas frases do core (`TURN_FAILED_REPLY` e `TURN_FAILED_NO_CREDIT`). */
const FAILED_PREFIX = 'Não consegui responder agora —';

export function isFailedReply(content: string | null | undefined): boolean {
  return !!content && content.startsWith(FAILED_PREFIX);
}

interface Said {
  role: string;
  content: string;
  /** `schedule`: disparo da agenda, não é mensagem dele. */
  source?: string | null;
}

/**
 * Tira o par "mensagem → falha" quando a MESMA mensagem vem logo em seguida (o
 * reenvio). Só vizinhos: qualquer coisa no meio mantém tudo. Disparos da agenda
 * repetem o texto sozinhos e cada falha deles continua visível.
 */
export function collapseRetries<T extends Said>(list: T[]): T[] {
  const out: T[] = [];
  for (let i = 0; i < list.length; i += 1) {
    const [msg, reply, again] = [list[i], list[i + 1], list[i + 2]];
    const retried =
      msg.role === 'user' &&
      msg.source !== 'schedule' &&
      reply?.role === 'assistant' &&
      isFailedReply(reply.content) &&
      again?.role === 'user' &&
      again.content === msg.content;
    if (retried) i += 1; // pula a mensagem e a falha
    else out.push(msg);
  }
  return out;
}
