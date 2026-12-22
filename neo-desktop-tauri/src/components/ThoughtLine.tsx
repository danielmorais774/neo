// Linha de pensamento: o andamento de um job (a resposta que abriu a tarefa, os
// avisos do meio) desenhado como nota discreta, não como balão. Quando a entrega
// do job chega, lib/trail.ts a tira daqui e ela passa a morar no ⓘ da entrega.
// Plano: neo-core/docs/resposta-final-e-bastidores-plan.md (C5, D4, D5).

import { memo, useState } from 'react';
import type { Message } from '../types';
import { AGENT_FOR_JOB_KIND, AGENT_NAME } from '../lib/agentActivity';
import { displayOf, firstSentence } from '../lib/trail';
import { useJobs } from '../hooks/useJobs';
import ClaudeNoBalao from './ClaudeNoBalao';
import './ThoughtLine.css';

const VIVOS = new Set(['queued', 'running']);
const CAIU = new Set(['failed', 'timeout', 'cancelled']);

function ThoughtLine({ message }: { message: Message }) {
  const [open, setOpen] = useState(false);
  const { jobs } = useJobs();
  const group = displayOf(message)?.group ?? [];
  const dele = jobs.filter((j) => group.includes(j.id));
  // Sem a lista ainda (primeira consulta), andamento sem entrega conta como vivo.
  const rodando = dele.length === 0 || dele.some((j) => VIVOS.has(j.status));
  const caiu = !rodando && dele.some((j) => CAIU.has(j.status));
  const kind = message.jobs?.find((j) => group.includes(j.id))?.kind ?? dele[0]?.kind ?? '';
  const agente = AGENT_FOR_JOB_KIND[kind];
  const rotulo = agente ? AGENT_NAME[agente] : 'Tarefa';
  const curto = firstSentence(message.content);
  const temMais = curto.replace(/…$/, '').length < message.content.trim().length - 2;

  return (
    <div className={`thought-line${rodando ? ' thought-line--running' : ''}`}>
      <button
        type="button"
        className="thought-line-body"
        onClick={() => temMais && setOpen((v) => !v)}
        aria-expanded={open}
        title={temMais ? (open ? 'Mostrar menos' : 'Mostrar tudo') : undefined}
      >
        <span className="thought-line-agent">
          {rodando && <span className="thought-line-dot" aria-hidden="true" />}
          {rotulo}
        </span>
        <span className="thought-line-text">{open ? message.content.trim() : curto}</span>
        {caiu && <span className="thought-line-status">a tarefa parou sem avisar</span>}
      </button>
      <span className="thought-line-time">
        {message.timestamp.toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' })}
      </span>
      {message.jobs
        ?.filter((j) => j.kind === 'claude_code')
        .map((j) => <ClaudeNoBalao key={j.id} jobId={j.id} />)}
    </div>
  );
}

export default memo(ThoughtLine);
