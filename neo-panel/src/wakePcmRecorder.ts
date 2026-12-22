const SAMPLE_RATE = 16000;
const WORKLET = `
class WakePcmProcessor extends AudioWorkletProcessor {
  process(inputs) {
    const channel = inputs[0]?.[0];
    if (channel) this.port.postMessage(channel);
    return true;
  }
}
registerProcessor('wake-pcm', WakePcmProcessor);
`;

export interface WakeClip {
  wav: Blob;
  durationMs: number;
  peak: number;
  clipped: number;
  input: string;
}

export async function recordWakeClip(
  deviceId: string,
  stop: AbortSignal,
  cancel: AbortSignal,
  onReady: () => void,
): Promise<WakeClip> {
  if (!navigator.mediaDevices?.getUserMedia || !window.AudioWorkletNode) {
    throw new Error('A captura PCM requer microfone e AudioWorklet em HTTPS ou localhost.');
  }
  const context = new AudioContext();
  const module = URL.createObjectURL(new Blob([WORKLET], { type: 'text/javascript' }));
  let stream: MediaStream | undefined;
  try {
    // Resume within the click, before waiting for microphone permission.
    const resumed = context.resume();
    void resumed.catch(() => {});
    stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        channelCount: 1,
        deviceId: deviceId ? { exact: deviceId } : undefined,
        echoCancellation: false,
        noiseSuppression: false,
        autoGainControl: false,
      },
    });
    await resumed;
    cancel.throwIfAborted();
    await context.audioWorklet.addModule(module);
    cancel.throwIfAborted();

    const source = context.createMediaStreamSource(stream);
    const worklet = new AudioWorkletNode(context, 'wake-pcm', { channelCount: 1 });
    const track = stream.getAudioTracks()[0];
    const chunks = await new Promise<Float32Array[]>((resolve, reject) => {
      const frames: Float32Array[] = [];
      let length = 0;
      let ready = false;
      let end = context.sampleRate * 20;
      const timeout = window.setTimeout(() => finish(new Error('O microfone parou de enviar áudio.')), 22000);
      const finish = (error?: Error | DOMException) => {
        window.clearTimeout(timeout);
        stop.removeEventListener('abort', finishWithTail);
        cancel.removeEventListener('abort', abort);
        track.removeEventListener('ended', ended);
        worklet.port.close();
        source.disconnect();
        worklet.disconnect();
        if (error) reject(error);
        else resolve(frames);
      };
      const finishWithTail = () => {
        end = Math.min(end, length + Math.round(context.sampleRate * 0.5));
      };
      const abort = () => finish(new DOMException('Gravação cancelada.', 'AbortError'));
      const ended = () => finish(new Error('O microfone foi desconectado.'));
      stop.addEventListener('abort', finishWithTail, { once: true });
      cancel.addEventListener('abort', abort, { once: true });
      track.addEventListener('ended', ended, { once: true });
      worklet.port.onmessage = ({ data }: MessageEvent<Float32Array>) => {
        frames.push(data);
        length += data.length;
        if (!ready && length >= context.sampleRate * 0.4) {
          ready = true;
          onReady();
        }
        if (length >= end) finish();
      };
      source.connect(worklet);
      worklet.connect(context.destination);
    });

    const input = track.label || 'Microfone padrão';
    const buffer = context.createBuffer(1, chunks.reduce((total, frame) => total + frame.length, 0), context.sampleRate);
    let offset = 0;
    for (const chunk of chunks) {
      buffer.getChannelData(0).set(chunk, offset);
      offset += chunk.length;
    }
    const offline = new OfflineAudioContext(1, Math.ceil(buffer.duration * SAMPLE_RATE), SAMPLE_RATE);
    const rendered = offline.createBufferSource();
    rendered.buffer = buffer;
    rendered.connect(offline.destination);
    rendered.start();
    const samples = (await offline.startRendering()).getChannelData(0);
    cancel.throwIfAborted();
    return { input, ...encodeWav(samples) };
  } finally {
    stream?.getTracks().forEach((track) => track.stop());
    URL.revokeObjectURL(module);
    await context.close();
  }
}

function encodeWav(samples: Float32Array): Omit<WakeClip, 'input'> {
  const bytes = new ArrayBuffer(44 + samples.length * 2);
  const view = new DataView(bytes);
  for (const [offset, label] of [[0, 'RIFF'], [8, 'WAVE'], [12, 'fmt '], [36, 'data']] as const) {
    for (let i = 0; i < label.length; i++) view.setUint8(offset + i, label.charCodeAt(i));
  }
  view.setUint32(4, bytes.byteLength - 8, true);
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, SAMPLE_RATE, true);
  view.setUint32(28, SAMPLE_RATE * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  view.setUint32(40, samples.length * 2, true);
  let peak = 0;
  let atCeiling = 0;
  samples.forEach((sample, index) => {
    const value = Math.max(-1, Math.min(1, sample));
    peak = Math.max(peak, Math.abs(value));
    if (Math.abs(value) >= 0.998) atCeiling++;
    view.setInt16(44 + 2 * index, Math.round(value * (value < 0 ? 32768 : 32767)), true);
  });
  return {
    wav: new Blob([bytes], { type: 'audio/wav' }),
    durationMs: Math.round(samples.length * 1000 / SAMPLE_RATE),
    peak,
    clipped: atCeiling / samples.length,
  };
}
