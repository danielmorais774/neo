import { useEffect, useState } from 'react';
import { useWakeEnabled } from '../hooks';
import type { WakeStatus } from '../lib/tauriApi';
import WakeStopPanel from './WakeStopPanel';
import WakeTestPanel from './WakeTestPanel';
import './WakeSettings.css';

export default function WakeSettings() {
  const [enabled, setEnabled] = useWakeEnabled();
  const [status, setStatus] = useState<WakeStatus | null>(null);
  const [showTest, setShowTest] = useState(false);
  const listening = enabled || Boolean(status?.running);

  useEffect(() => {
    let active = true;
    const refresh = async () => {
      const next = await window.electronAPI?.wakeStatus().catch(() => null);
      if (active && next) setStatus(next);
    };
    void refresh();
    const timer = window.setInterval(refresh, 1000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, []);

  const state = status?.error ? 'Escuta indisponível'
    : status?.ready ? 'Escutando neste Mac'
    : listening ? 'Preparando o microfone…'
    : 'Escuta desativada';

  return (
    <div className="settings-section">
      <div className="settings-section-title">
        <h3>Palavra de despertar</h3>
        <p>
          {status
            ? status.pilot
              ? `“${status.trigger}” em piloto. As detecções aparecem no teste.`
              : `Diga “${status.trigger}” para abrir o Modo Live.`
            : 'Ativação por voz no Modo Live.'}
        </p>
      </div>
      <button
        type="button"
        className={`wake-toggle ${listening ? 'on' : ''}`}
        role="switch"
        aria-label="Escuta da palavra de despertar"
        aria-checked={listening}
        onClick={() => {
          setEnabled(!listening);
          if (listening) {
            void window.electronAPI?.wakeStop().then(setStatus).catch(() => {});
          }
        }}
      >
        <span className="wake-toggle-track" aria-hidden="true">
          <span className="wake-toggle-thumb" />
        </span>
        <span className="wake-toggle-copy">
          <strong>Escuta local</strong>
          <small>{state}</small>
        </span>
      </button>
      {status?.error && <p role="status" className="wake-error">{status.error}</p>}
      {status?.speakerVerification && <p className="wake-hint">Confirmação da sua voz ativada</p>}
      <details className="wake-details" onToggle={(event) => setShowTest(event.currentTarget.open)}>
        <summary>Testar reconhecimento</summary>
        {showTest && <WakeTestPanel status={status} />}
      </details>
      <details className="wake-details">
        <summary>Configurar interrupção por voz</summary>
        <WakeStopPanel />
      </details>
    </div>
  );
}
