// O botão da resposta que falhou (lib/retry.ts), no chat e no canal. Dois cliques:
// só o desktop não sabe se o turno chegou a executar algo antes de cair.

import { useState } from 'react';
import './RetryButton.css';

export function RetryButton({ onRetry, disabled = false }: { onRetry: () => void; disabled?: boolean }) {
  const [asking, setAsking] = useState(false);

  if (!asking) {
    return (
      <div className="retry-row">
        <button type="button" className="retry-btn" onClick={() => setAsking(true)} disabled={disabled}>
          <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M21 12a9 9 0 1 1-2.6-6.4 M21 3v6h-6" />
          </svg>
          Tentar de novo
        </button>
      </div>
    );
  }

  return (
    <div className="retry-row" role="group" aria-label="Confirmar nova tentativa">
      <span className="retry-warn">Se o Neo já tinha executado algo, isso pode repetir.</span>
      <button
        type="button"
        className="retry-btn on"
        disabled={disabled}
        autoFocus
        onClick={() => {
          setAsking(false);
          onRetry();
        }}
      >
        Repetir
      </button>
      <button type="button" className="retry-btn" onClick={() => setAsking(false)}>
        Cancelar
      </button>
    </div>
  );
}

export default RetryButton;
