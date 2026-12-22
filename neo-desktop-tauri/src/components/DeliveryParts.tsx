// As partes do balão de uma entrega de job em camadas
// (neo-core/docs/resposta-final-e-bastidores-plan.md):
//
//   * ResultCard: o resultado ÍNTEGRO abaixo da conclusão (itens do caderno ou o
//     relatório literal). Aberto ou fechado quem decide é o core (`result_open`).
//   * BackstagePanel: o ⓘ do balão. Em vez do JSON cru de antes, mostra como a
//     resposta foi feita (a trilha), o que ficou registrado (aba, diário), os
//     prints do caminho e, fechado, o técnico.

import RichMarkdown from './RichMarkdown';
import { memo, useMemo, useState } from 'react';
import type { Delivery, Message, MessageDetails } from '../types';
import type { InlineImageRef } from '../lib/inlineImages';
import InlineImages from './InlineImages';
import './DeliveryParts.css';

const URL_RE = /(https?:\/\/[^\s)]+)/g;
const IS_URL = /^https?:\/\//;

/** Texto com os endereços clicáveis (abrem no navegador do sistema). */
function Linkified({ text }: { text: string }) {
  const parts = text.split(URL_RE);
  return (
    <>
      {parts.map((part, i) =>
        IS_URL.test(part) ? (
          <a
            key={i}
            href={part}
            onClick={(e) => {
              e.preventDefault();
              void window.electronAPI?.openExternalUrl?.(part)?.catch(() => {});
            }}
          >
            {part}
          </a>
        ) : (
          <span key={i}>{part}</span>
        ),
      )}
    </>
  );
}

/** A primeira seção de um relatório em markdown: até o 2º título, ou 12 linhas. */
function firstSection(report: string): { head: string; rest: boolean } {
  const lines = report.split('\n');
  let titles = 0;
  for (let i = 0; i < lines.length; i++) {
    if (/^#{1,6}\s/.test(lines[i])) {
      titles += 1;
      if (titles === 2) return { head: lines.slice(0, i).join('\n').trim(), rest: true };
    }
    if (i >= 12) return { head: lines.slice(0, i).join('\n').trim(), rest: true };
  }
  return { head: report.trim(), rest: false };
}

/** A marca "[aba B]" liga o item ao endereço da aba, que mora nos bastidores:
 *  serve ao cérebro (que a vê no texto), não a quem lê o cartão. */
function semAba(text: string): string {
  return text.replace(/\s*\[aba [A-Z][0-9]*\]\s*$/, '');
}

function preview(text: string, max = 90): string {
  const t = text.replace(/[#*_`>]/g, '').replace(/\s+/g, ' ').trim();
  return t.length > max ? `${t.slice(0, max).trimEnd()}…` : t;
}

export const ResultCard = memo(function ResultCard({ delivery }: { delivery: Delivery }) {
  const itens = delivery.result ?? [];
  const report = (delivery.report ?? '').trim();
  const [open, setOpen] = useState(Boolean(delivery.result_open));
  const [all, setAll] = useState(false);
  const secao = useMemo(() => (report && delivery.v < 2 ? firstSection(report) : null), [report, delivery.v]);
  const evidenceImages: InlineImageRef[] = (delivery.backstage?.conferencia?.result.items ?? [])
    .filter(item => /^https?:\/\//.test(item.fields.imagem?.value || ''))
    .map(item => ({ source: item.fields.imagem.value, caption: item.fields.nome?.value || 'Produto', fromCatalog: false, fromRemote: true }));

  if (!itens.length && !report) return null;

  const rotulo = report
    ? 'Relatório completo'
    : itens.length === 1
      ? '1 item'
      : `${itens.length} itens`;

  if (!open) {
    const primeira = report ? report.split('\n').find((l) => l.trim()) ?? '' : semAba(itens[0]);
    return (
      <button type="button" className="result-card result-card--closed" onClick={() => setOpen(true)}>
        <span className="result-card-chevron" aria-hidden="true">▸</span>
        <span className="result-card-label">{rotulo}</span>
        <span className="result-card-preview">{preview(primeira)}</span>
      </button>
    );
  }

  const limite = Math.max(1, delivery.result_preview || 3);
  const visiveis = all ? itens : itens.slice(0, limite);
  return (
    <div className="result-card result-card--open">
      <button type="button" className="result-card-header" onClick={() => setOpen(false)}>
        <span className="result-card-chevron" aria-hidden="true">▾</span>
        <span className="result-card-label">{rotulo}</span>
      </button>
      {report ? (
        <div className="result-card-report">
          <RichMarkdown evidenceImages={evidenceImages}>
            {all || !secao?.rest ? report : secao.head}
          </RichMarkdown>
        </div>
      ) : (
        <ul className="result-card-list">
          {visiveis.map((item, i) => (
            <li key={i}>
              <Linkified text={semAba(item)} />
            </li>
          ))}
        </ul>
      )}
      {(report ? Boolean(secao?.rest) : itens.length > limite) && (
        <button type="button" className="result-card-more" onClick={() => setAll((v) => !v)}>
          {all ? 'mostrar menos' : report ? 'ver tudo' : `ver todos (${itens.length})`}
        </button>
      )}
    </div>
  );
});

function imageRefs(delivery?: Delivery): InlineImageRef[] {
  return (delivery?.backstage?.images ?? [])
    .filter((i) => i.file_id)
    .map((i) => ({ source: `file:${i.file_id}`, caption: i.caption, fromCatalog: true, fromRemote: false }));
}

function duracao(s: number | null | undefined): string {
  if (s == null) return '';
  if (s < 60) return `${s} s`;
  return `${Math.floor(s / 60)} min ${s % 60 ? `${s % 60} s` : ''}`.trim();
}

const STATUS: Record<string, string> = {
  completed: 'concluída',
  failed: 'falhou',
  waiting: 'esperando você',
  timeout: 'estourou o tempo',
  cancelled: 'cancelada',
};

export const BackstagePanel = memo(function BackstagePanel({
  delivery,
  trail,
  details,
}: {
  delivery?: Delivery;
  trail?: Message[];
  details?: MessageDetails;
}) {
  const [tecnico, setTecnico] = useState(false);
  const footers = delivery?.backstage?.footers ?? [];
  const imagens = useMemo(() => imageRefs(delivery), [delivery]);
  const job = delivery?.backstage?.job;
  const extras = Object.entries(details ?? {}).filter(([k]) => k !== 'notificationId');

  return (
    <div className="backstage-panel">
      {trail && trail.length > 0 && (
        <section>
          <h4>Como cheguei aqui</h4>
          <ol className="backstage-trail">
            {trail.map((m) => (
              <li key={m.id}>
                <span className="backstage-time">
                  {m.timestamp.toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' })}
                </span>
                <span className="backstage-text">{m.content.trim().replace(/\n{2,}/g, '\n')}</span>
              </li>
            ))}
          </ol>
        </section>
      )}
      {footers.length > 0 && (
        <section>
          <h4>O que ficou registrado</h4>
          <ul className="backstage-footers">
            {footers.map((f, i) => (
              <li key={i}>
                <Linkified text={f} />
              </li>
            ))}
          </ul>
        </section>
      )}
      {delivery?.backstage?.conferencia && (
        <section>
          <h4>Conferência</h4>
          <p>{({ complete: 'Conferido', partial: 'Parcial', blocked: 'Bloqueado' } as const)[delivery.backstage.conferencia.outcome]}</p>
          {delivery.backstage.conferencia.result.items.map(item => (
            <details key={item.key}>
              <summary>{item.fields.nome?.value || item.fields.valor?.value || 'Item'}</summary>
              <dl>
                {Object.entries(item.fields).map(([name, evidence]) => (
                  <div key={name}>
                    <dt>{name}: {evidence.value}</dt>
                    <dd><Linkified text={evidence.url} /> · {new Date(evidence.at).toLocaleString('pt-BR')} · {evidence.tab} · leitura {evidence.step}</dd>
                    <dd><q>{evidence.excerpt}</q></dd>
                  </div>
                ))}
              </dl>
            </details>
          ))}
          {delivery.backstage.conferencia.result.gaps.length > 0 && <ul>
            {delivery.backstage.conferencia.result.gaps.map((gap, i) => <li key={i}>{gap}</li>)}
          </ul>}
          {delivery.backstage.conferencia.result.candidates.filter(c => c.discarded || new Set(c.prices.map(p => p.value)).size > 1).map((candidate, i) => (
            <details key={i}>
              <summary>{candidate.discarded ? `Descartado: ${candidate.discarded}` : 'Preços divergentes'}</summary>
              <Linkified text={candidate.key} />
              <pre>{JSON.stringify(candidate.discarded ? candidate.discard_evidence : candidate.prices, null, 2)}</pre>
            </details>
          ))}
          <details><summary>Caderno da execução</summary>
            <pre>{delivery.backstage.conferencia.raw_notes.join('\n\n')}</pre>
            {delivery.backstage.conferencia.raw_report && <pre>{delivery.backstage.conferencia.raw_report}</pre>}
          </details>
        </section>
      )}
      {imagens.length > 0 && (
        <section className="backstage-images">
          <h4>Prints do caminho</h4>
          <InlineImages images={imagens} />
        </section>
      )}
      <section>
        <button type="button" className="backstage-toggle" onClick={() => setTecnico((v) => !v)}>
          {tecnico ? '▾' : '▸'} Técnico
        </button>
        {tecnico && (
          <dl className="backstage-tech">
            {job?.id && (
              <>
                <dt>tarefa</dt>
                <dd>
                  {job.title || job.kind} · {STATUS[job.status] ?? job.status}
                  {job.duration_s != null ? ` · ${duracao(job.duration_s)}` : ''}
                </dd>
                <dt>job</dt>
                <dd>
                  <code>{job.id}</code> ({job.kind})
                </dd>
              </>
            )}
            {extras.map(([k, v]) => (
              <span key={k} className="backstage-tech-row">
                <dt>{k}</dt>
                <dd>{typeof v === 'object' ? JSON.stringify(v) : String(v)}</dd>
              </span>
            ))}
          </dl>
        )}
      </section>
    </div>
  );
});
