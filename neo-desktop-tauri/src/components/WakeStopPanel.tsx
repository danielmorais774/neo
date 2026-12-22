import { useEffect, useState } from 'react';
import type { WakePhrase } from '../lib/tauriApi';
import { recordPcm16k, analyzeLevel } from '../lib/wakeRecorder';

function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : String(error);
}

export default function WakeStopPanel() {
  const [phrases, setPhrases] = useState<WakePhrase[]>([]);
  const [label, setLabel] = useState('');
  const [recording, setRecording] = useState(false);
  const [busySlug, setBusySlug] = useState<string | null>(null);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  useEffect(() => {
    let active = true;
    window.electronAPI?.wakePhrases().then((list) => {
      if (active) setPhrases(list.filter((phrase) => phrase.role === 'stop'));
    }).catch((reason: unknown) => {
      if (active) setError(errorMessage(reason));
    });
    return () => { active = false; };
  }, []);

  function update(phrase: WakePhrase) {
    setPhrases((previous) => previous.some((item) => item.slug === phrase.slug)
      ? previous.map((item) => item.slug === phrase.slug ? phrase : item)
      : [...previous, phrase]);
  }

  async function record(text: string, clearInput = false) {
    if (!text || recording || busySlug) return;
    setError('');
    setNotice('');
    setRecording(true);
    try {
      const samples = await recordPcm16k(1500);
      const level = analyzeLevel(samples);
      if (!level.ok) {
        setError(level.reason);
        return;
      }
      update(await window.electronAPI.wakeAddSample(text, samples, 'stop'));
      if (clearInput) setLabel('');
      if (level.weak) setNotice(level.reason);
    } catch (reason) {
      setError(errorMessage(reason));
    } finally {
      setRecording(false);
    }
  }

  async function enroll(slug: string) {
    setError('');
    setBusySlug(slug);
    try {
      update(await window.electronAPI.wakeEnroll(slug));
    } catch (reason) {
      setError(errorMessage(reason));
    } finally {
      setBusySlug(null);
    }
  }

  async function remove(slug: string) {
    setError('');
    setBusySlug(slug);
    try {
      await window.electronAPI.wakeDeletePhrase(slug);
      setPhrases((previous) => previous.filter((phrase) => phrase.slug !== slug));
    } catch (reason) {
      setError(errorMessage(reason));
    } finally {
      setBusySlug(null);
    }
  }

  const busy = recording || Boolean(busySlug);

  return (
    <div className="wake-section">
      <p className="wake-hint">
        {recording
          ? 'Fale agora.'
          : 'Diga “pare” para interromper o Neo enquanto ele fala. Grave as amostras e ative a frase abaixo.'}
      </p>
      <form className="wake-newrow" onSubmit={(event) => {
        event.preventDefault();
        void record(label.trim() || 'Pare', true);
      }}>
        <input
          className="wake-input"
          aria-label="Frase de interrupção"
          placeholder="Pare"
          value={label}
          disabled={busy}
          onChange={(event) => setLabel(event.target.value)}
        />
        <button type="submit" className="wake-rec-btn" disabled={busy}>
          {recording ? 'Gravando…' : 'Gravar amostra'}
        </button>
      </form>
      {phrases.length > 0 && (
        <ul className="wake-list">
          {phrases.map((phrase) => (
            <li key={phrase.slug} className="wake-item">
              <div className="wake-item-main">
                <strong>{phrase.label}</strong>
                <small>{phrase.sampleCount}/{phrase.minSamples} amostras{phrase.enrolled ? ' · Ativa' : ''}</small>
              </div>
              <div className="wake-item-actions">
                <button type="button" className="wake-mini" disabled={busy} onClick={() => void record(phrase.label)}>
                  Mais uma amostra
                </button>
                <button
                  type="button"
                  className="wake-mini primary"
                  disabled={busy || phrase.sampleCount < phrase.minSamples}
                  onClick={() => void enroll(phrase.slug)}
                >
                  {phrase.enrolled ? 'Atualizar' : 'Ativar'}
                </button>
                <button
                  type="button"
                  className="wake-mini danger"
                  disabled={busy}
                  aria-label={`Remover “${phrase.label}”`}
                  onClick={() => void remove(phrase.slug)}
                >
                  Remover
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}
      {error && <p role="status" className="wake-error">{error}</p>}
      {notice && <p role="status" className="wake-notice">{notice}</p>}
    </div>
  );
}
