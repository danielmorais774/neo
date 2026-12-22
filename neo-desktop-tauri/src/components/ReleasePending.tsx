// "Pendências": os pedidos de liberação que esperam a decisão dele (F2 do plano
// arquivos-do-pedido-e-liberacoes, item 6).
//
// O card flutuante é um AVISO; esta lista é o PEDIDO. Fechar o aviso não decide nada,
// e o pedido continua aqui até ele liberar, recusar ou o prazo acabar. O texto sai do
// próprio pedido (campo, destino, finalidade, de onde veio) e nunca mostra o valor do
// dado: só o rótulo.

import { useEffect, useMemo, useState } from 'react';
import type { ReleaseItem } from '../lib/tauriApi';
import { openConversation, useActiveSession } from '../lib/activeSession';
import { refreshReleases, useReleases } from '../hooks/useReleases';
import { useSessionsList } from '../hooks/useSessionsList';
import { avisoDeOrigem, campoLegivel, minutosRestantes } from '../lib/releases';

interface CardProps {
  item: ReleaseItem;
  agora: number;
  isHere: boolean;
  originTitle: string;
}

function ReleaseCard({ item, agora, isHere, originTitle }: CardProps) {
  const [busy, setBusy] = useState<'liberar' | 'recusar' | null>(null);
  const [error, setError] = useState('');
  const aviso = avisoDeOrigem(item);
  const minutos = minutosRestantes(item.expira_em, agora);
  const campos = item.campos.map(campoLegivel).join(', ') || 'um dado';

  const decide = async (approve: boolean) => {
    setBusy(approve ? 'liberar' : 'recusar');
    setError('');
    try {
      await window.electronAPI?.decideRelease(item.id, approve);
    } catch (err) {
      // 409 = já decidido em outro aparelho ou expirado: a lista recarrega e some.
      setError(String(err));
    } finally {
      setBusy(null);
      void refreshReleases();
    }
  };

  return (
    <article className="bg-card release-card" aria-label={`Liberar ${campos}?`}>
      <div className="release-head">
        <span className="release-lock" aria-hidden="true">🔐</span>
        <span className="release-title">Liberar {campos}?</span>
        {minutos !== null && <span className="release-eta">{minutos > 0 ? `${minutos} min` : 'expirando'}</span>}
      </div>
      {aviso && <div className="release-warn">⚠️ {aviso}</div>}
      <dl className="release-facts">
        <div>
          <dt>Destino</dt>
          <dd>{item.destino} <span className="release-kind">({item.destino_tipo})</span></dd>
        </div>
        {item.finalidade && (
          <div>
            <dt>Para</dt>
            <dd>{item.finalidade}</dd>
          </div>
        )}
        {item.risco_motivos[0] && (
          <div>
            <dt>Motivo</dt>
            <dd>{item.risco_motivos[0]}</dd>
          </div>
        )}
      </dl>
      {item.session_id && (
        <div className="bg-card-origin">
          <span>de:</span>
          {isHere ? (
            <>
              <span className="bg-card-origin-title">{originTitle}</span>
              <span className="bg-here">esta conversa</span>
            </>
          ) : (
            <button type="button" className="bg-link" onClick={() => openConversation(item.session_id!)}>
              {originTitle}
            </button>
          )}
        </div>
      )}
      {error && <div className="bg-card-error">{error}</div>}
      <div className="bg-card-actions">
        <button type="button" className="bg-btn release-yes" disabled={busy !== null} onClick={() => void decide(true)}>
          {busy === 'liberar' ? 'Liberando…' : 'Liberar só isto'}
        </button>
        <button type="button" className="bg-btn bg-btn-danger" disabled={busy !== null} onClick={() => void decide(false)}>
          {busy === 'recusar' ? 'Recusando…' : 'Não liberar'}
        </button>
      </div>
    </article>
  );
}

export function ReleasePending() {
  const { releases } = useReleases();
  const { sessions } = useSessionsList();
  const currentSessionId = useActiveSession();
  const [agora, setAgora] = useState(() => Date.now());

  // O "expira em N min" anda sem esperar a próxima volta da consulta.
  useEffect(() => {
    if (!releases.length) return;
    const id = window.setInterval(() => setAgora(Date.now()), 15_000);
    return () => window.clearInterval(id);
  }, [releases.length]);

  const titles = useMemo(
    () => new Map(sessions.map((s) => [s.session_id, s.title || 'Conversa sem título'])),
    [sessions],
  );

  if (!releases.length) return null;
  return (
    <section className="release-list" aria-label="Pendências de liberação">
      <h3 className="release-section">
        Pendências <span className="bg-filter-count">{releases.length}</span>
      </h3>
      {releases.map((item) => (
        <ReleaseCard
          key={item.id}
          item={item}
          agora={agora}
          isHere={!!currentSessionId && item.session_id === currentSessionId}
          originTitle={
            (item.session_id && titles.get(item.session_id)) ||
            (item.session_id === currentSessionId ? 'Nova conversa' : `conversa ${item.session_id?.slice(0, 8)}`)
          }
        />
      ))}
    </section>
  );
}

export default ReleasePending;
