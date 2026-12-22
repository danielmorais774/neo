import { useCallback, useEffect, useRef, useState } from 'react';
import type { WakeStatus } from '../lib/tauriApi';

interface Utterance {
  peak: number;
  lastScoreAt: number;
  fired: boolean;
}

const SPEECH_GAP_MS = 420;
const MAX_FALAS = 12;

// Keep stop requests from a closing test ordered ahead of a new test.
let modeChange = Promise.resolve();

function setTestMode(enabled: boolean) {
  const request = modeChange.then(() => window.electronAPI.wakeSetTestMode(enabled));
  modeChange = request.catch(() => {});
  return request;
}

export default function WakeTestPanel({ status }: { status: WakeStatus | null }) {
  const [testing, setTesting] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  const [score, setScore] = useState(0);
  const [results, setResults] = useState<Utterance[]>([]);
  const current = useRef<Utterance | null>(null);
  const ownsMode = useRef(false);
  const trigger = status?.trigger;
  const confuser = trigger === 'Axios' ? 'acesso' : 'ei';

  const finalize = useCallback(() => {
    const phrase = current.current;
    if (!phrase) return;
    current.current = null;
    setResults((previous) => [phrase, ...previous].slice(0, MAX_FALAS));
    setScore(0);
  }, []);

  useEffect(() => {
    if (!testing) return;

    function record(value: number, fired: boolean) {
      const now = performance.now();
      if (current.current && now - current.current.lastScoreAt > SPEECH_GAP_MS) finalize();
      const previous = current.current;
      current.current = {
        peak: previous ? Math.max(previous.peak, value) : value,
        lastScoreAt: now,
        fired: fired || Boolean(previous?.fired),
      };
      setScore(value);
    }

    const offScore = window.electronAPI.onWakeScore((event) => record(event.score, false));
    const offFire = window.electronAPI.onWakeTestFire((event) => record(event.score, true));
    const timer = window.setInterval(() => {
      if (current.current && performance.now() - current.current.lastScoreAt > SPEECH_GAP_MS) finalize();
    }, 120);

    return () => {
      offScore();
      offFire();
      window.clearInterval(timer);
    };
  }, [testing, finalize]);

  useEffect(() => () => {
    if (ownsMode.current) void setTestMode(false).catch(() => {});
  }, []);

  async function toggleTest() {
    const start = !testing;
    setPending(true);
    setError('');
    if (start) {
      ownsMode.current = true;
      current.current = null;
      setResults([]);
      setScore(0);
    }
    try {
      await setTestMode(start);
      if (!start) {
        ownsMode.current = false;
        finalize();
      }
      setTesting(start);
    } catch {
      if (start) ownsMode.current = false;
      setError(start ? 'Não foi possível iniciar o teste.' : 'Não foi possível encerrar o teste.');
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="wake-section">
      <p className="wake-hint">
        {status?.ready && trigger
          ? `Experimente “${trigger}” e “${confuser}”. Durante o teste, as detecções aparecem aqui.`
          : 'Ative a escuta e aguarde o microfone ficar pronto.'}
      </p>
      <div className="wake-test-actions">
        <button
          type="button"
          className="wake-mini"
          disabled={pending || (!testing && !status?.ready)}
          onClick={() => void toggleTest()}
        >
          {testing ? 'Encerrar teste' : 'Iniciar teste'}
        </button>
        {testing && <span role="status" className="wake-hint">Teste em andamento</span>}
      </div>
      {error && <p role="status" className="wake-error">{error}</p>}
      {(testing || results.length > 0) && (
        <div className="wake-test-results">
          {testing && <meter min={0} max={1} value={score} aria-label="Pontuação da fala atual" />}
          {status && <p className="wake-hint">Limiar do detector: {status.threshold.toFixed(2)}</p>}
          {results.length > 0 && (
            <ul className="wake-list" aria-label="Resultados recentes">
              {results.map((phrase) => (
                <li key={phrase.lastScoreAt} className="wake-test-result">
                  <span>{phrase.fired ? 'Reconhecida' : 'Sem disparo'}</span>
                  <strong>{phrase.peak.toFixed(3)}</strong>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}
