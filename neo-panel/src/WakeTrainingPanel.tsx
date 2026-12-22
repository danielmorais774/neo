import { useEffect, useRef, useState } from 'react';
import Screen from './ui/Screen';
import { categories, distances, scriptVersion, speakerScript, wakeScript } from './wakeCorpus';
import { recordWakeClip, type WakeClip } from './wakePcmRecorder';
import { wakeSessionArchive } from './wakeSessionArchive';

type Phase = 'idle' | 'starting' | 'recording' | 'finishing';
type Destination = 'calibracao' | 'validacao';

function fileName(session: string, index: number, script: typeof wakeScript) {
  return `${session}-${String(index + 1).padStart(2, '0')}-${script[index].category}.wav`;
}

function Playback({ wav }: { wav: Blob }) {
  const [url, setUrl] = useState('');
  useEffect(() => {
    const next = URL.createObjectURL(wav);
    setUrl(next);
    return () => URL.revokeObjectURL(next);
  }, [wav]);
  return url ? <audio controls src={url} aria-label="Ouvir a gravação" /> : null;
}

function download(blob: Blob, name: string) {
  const href = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = href;
  link.download = name;
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(href), 1000);
}

const row = { display: 'flex', gap: 12, flexWrap: 'wrap', alignItems: 'center' } as const;

export default function WakeTrainingPanel() {
  const [session, setSession] = useState(() => `axios-${new Date().toISOString().slice(0, 10)}-${crypto.randomUUID().slice(0, 8)}`);
  const [purpose, setPurpose] = useState('wake');
  const [speakerRole, setSpeakerRole] = useState('owner');
  const script = purpose === 'wake' ? wakeScript : speakerScript;
  const [destination, setDestination] = useState<Destination>('calibracao');
  const [index, setIndex] = useState(0);
  const [clips, setClips] = useState<Record<number, WakeClip>>({});
  const [phase, setPhase] = useState<Phase>('idle');
  const [devices, setDevices] = useState<MediaDeviceInfo[]>([]);
  const [deviceId, setDeviceId] = useState('');
  const [notice, setNotice] = useState('');
  const capture = useRef<{ stop: AbortController; cancel: AbortController } | null>(null);

  useEffect(() => () => capture.current?.cancel.abort(), []);

  const item = script[index];
  const clip = clips[index];
  const count = Object.keys(clips).length;
  const busy = phase !== 'idle';

  async function listInputs() {
    if (!navigator.mediaDevices?.enumerateDevices) return;
    try {
      const inputs = (await navigator.mediaDevices.enumerateDevices()).filter((device) => device.kind === 'audioinput');
      setDevices(inputs.filter((device) => device.deviceId && device.deviceId !== 'default'));
    } catch {
      setDevices([]);
    }
  }

  useEffect(() => {
    void listInputs();
  }, []);

  async function start() {
    if (capture.current) return;
    const controllers = { stop: new AbortController(), cancel: new AbortController() };
    capture.current = controllers;
    setNotice('');
    setPhase('starting');
    try {
      const next = await recordWakeClip(deviceId, controllers.stop.signal, controllers.cancel.signal, () => {
        setPhase('recording');
        void listInputs();
      });
      setClips((previous) => ({ ...previous, [index]: next }));
      if (next.clipped > 0.005) setNotice('A gravação saturou. Afaste-se um pouco e regrave.');
      else if (next.peak < 0.05) setNotice('A gravação ficou muito baixa. Confira o microfone e ouça antes de usar.');
    } catch (error) {
      if (!controllers.cancel.signal.aborted) {
        setNotice(error instanceof Error ? error.message : String(error));
      }
    } finally {
      if (capture.current === controllers) {
        capture.current = null;
        if (!controllers.cancel.signal.aborted) setPhase('idle');
      }
    }
  }

  function reset() {
    if (count && !window.confirm('Iniciar outra rodada e descartar os clipes desta tela?')) return;
    setSession(`axios-${new Date().toISOString().slice(0, 10)}-${crypto.randomUUID().slice(0, 8)}`);
    setClips({});
    setIndex(0);
    setNotice('');
  }

  function manifest() {
    const samples = Object.entries(clips).map(([number, sample]) => {
      const i = Number(number);
      return {
        file: fileName(session, i, script),
        ...script[i],
        input: sample.input,
        duration_ms: sample.durationMs,
        peak: sample.peak,
        clipped: sample.clipped,
      };
    });
    const data = { version: purpose === 'wake' ? scriptVersion : 'axios-speaker-1', purpose, speaker_role: purpose === 'speaker_enrollment' ? 'owner' : speakerRole, trigger: 'axios', session, destination, samples };
    return new Blob([JSON.stringify(data, null, 2) + '\n'], { type: 'application/json' });
  }

  function downloadSession() {
    const files = Object.entries(clips).map(([number, sample]) => ({
      name: fileName(session, Number(number), script), content: sample.wav,
    }));
    files.push({ name: `${session}.json`, content: manifest() });
    download(wakeSessionArchive(files), `${session}.tar`);
  }

  return (
    <Screen icon="mic" title="Wake · Treino Axios">
      <div style={{ maxWidth: 860, display: 'grid', gap: 16 }}>
        <p>Diga “Axios” na sua pronúncia habitual. Aguarde o aviso para falar e aguarde o fim da frase antes de parar. Grave outra rodada em sessão separada para a validação.</p>

        {purpose !== 'wake' && <p>Grave as 18 tomadas com sua voz habitual. Para validar, faça outra sessão em outro momento e peça a uma pessoa diferente para repetir o roteiro em uma sessão marcada como “Outra pessoa”.</p>}
        <div style={row}>
          <label>
            Roteiro{' '}
            <select value={purpose} disabled={busy || count > 0} onChange={(event) => { setPurpose(event.target.value); setIndex(0); }}>
              <option value="wake">Reconhecimento de Axios</option>
              <option value="speaker_enrollment">Cadastrar minha voz</option>
              <option value="speaker_validation">Validar quem falou</option>
            </select>
          </label>
          {purpose === 'speaker_validation' && <label>
            Quem vai gravar{' '}
            <select value={speakerRole} disabled={busy || count > 0} onChange={(event) => setSpeakerRole(event.target.value)}>
              <option value="owner">Eu</option>
              <option value="other">Outra pessoa</option>
            </select>
          </label>}
          <label>
            Destino{' '}
            <select value={destination} disabled={busy || count > 0} onChange={(event) => setDestination(event.target.value as Destination)}>
              <option value="calibracao">Calibração</option>
              <option value="validacao">Validação</option>
            </select>
          </label>
          <label>
            Microfone{' '}
            <select value={deviceId} disabled={busy} onChange={(event) => setDeviceId(event.target.value)}>
              <option value="">Padrão do navegador</option>
              {devices.map((device, i) => <option key={device.deviceId} value={device.deviceId}>{device.label || `Entrada ${i + 1}`}</option>)}
            </select>
          </label>
          <span>{count} de {script.length} gravadas</span>
        </div>

        <section aria-label="Frase atual" style={{ padding: 20, border: '1px solid var(--neo-hairline)', borderRadius: 12 }}>
          <div>{categories[item.category]} · {index + 1}/{script.length}</div>
          <h2 style={{ marginBlock: 8 }}>{item.text}</h2>
          <p>{distances[item.distance]} · {item.style}</p>
          <div style={row}>
            <button type="button" disabled={busy} onClick={() => void start()}>{clip ? 'Regravar' : 'Gravar'}</button>
            {phase === 'recording' && <button type="button" onClick={() => { setPhase('finishing'); capture.current?.stop.abort(); }}>Parar</button>}
            {clip && !busy && <Playback wav={clip.wav} />}
            {clip && <button type="button" disabled={busy} onClick={() => download(clip.wav, fileName(session, index, script))}>Baixar WAV</button>}
          </div>
          <div role="status" aria-live="polite" style={{ marginTop: 8 }}>
            {phase === 'starting' && 'Preparando o microfone…'}
            {phase === 'recording' && 'Gravando. Pode falar.'}
            {phase === 'finishing' && 'Concluindo a gravação…'}
            {notice}
          </div>
        </section>

        <div style={row}>
          <button type="button" disabled={busy || index === 0} onClick={() => { setNotice(''); setIndex(index - 1); }}>Anterior</button>
          <label>
            Frase{' '}
            <select value={index} disabled={busy} onChange={(event) => { setNotice(''); setIndex(Number(event.target.value)); }}>
              {script.map((prompt, i) => <option key={i} value={i}>{i + 1}. {prompt.text}{clips[i] ? ' ✓' : ''}</option>)}
            </select>
          </label>
          <button type="button" disabled={busy || index === script.length - 1} onClick={() => { setNotice(''); setIndex(index + 1); }}>Próxima</button>
        </div>

        <div style={row}>
          <button type="button" disabled={busy || !count} onClick={downloadSession}>Baixar sessão</button>
          <button type="button" disabled={busy || !count} onClick={() => download(manifest(), `${session}.json`)}>Baixar manifesto</button>
          <button type="button" disabled={busy} onClick={reset}>Nova rodada</button>
          <small>Baixe a sessão antes de sair. O arquivo inclui os WAVs e o manifesto.</small>
        </div>
      </div>
    </Screen>
  );
}
