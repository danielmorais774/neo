"""Local PCM capture, policy and EfficientWord-Net barge-in for wake sidecars."""

import os
import sys
import json
import time
import signal
import threading

# Cap de threads ANTES de importar numpy/onnxruntime: cada inferencia em 1 thread.
# openWakeWord roda ~12 inferencias/s; sem cap, o onnxruntime espalha cada uma por
# todos os cores e satura o Mac (ja aconteceu no neo_wake.py -> 418% CPU).
for _thr_env in (
    "OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
    "VECLIB_MAXIMUM_THREADS", "NUMEXPR_NUM_THREADS", "NUMBA_NUM_THREADS",
):
    os.environ.setdefault(_thr_env, "1")

SAMPLE_RATE = 16000
FRAME = 1280       # 80ms @16k -- o passo nativo do openWakeWord
STOP_WINDOW = 24000  # 1.5s -- janela do EfficientWord-Net (stop)
STOP_HOP = 6000      # 0.375s -- desliza a janela do stop
SILENCE_FLOOR = 0.01
# Piso p/ emitir o evento "score" (monitor de teste no app): so quando ha algo
# tipo-wake (>= isto) -- em silencio/fala comum o score fica ~0 e nao emite nada.
SCORE_EMIT_FLOOR = 0.25


def emit(obj: dict) -> None:
    try:
        sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
        sys.stdout.flush()
    except Exception:
        os._exit(0)


def log(msg) -> None:
    emit({"event": "log", "message": str(msg)})


def die(msg, *, retryable=False) -> None:
    emit({"event": "error", "message": str(msg), "retryable": retryable})
    sys.exit(1 if retryable else 2)


_tts_speaking = threading.Event()


def _stdin_reader() -> None:
    """Estado de fala do Neo, empurrado pelo Rust ({"tts": bool}). Enquanto fala,
    so o "pare" importa; ocioso, so o wake."""
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        if "tts" in msg:
            if msg.get("tts"):
                _tts_speaking.set()
            else:
                _tts_speaking.clear()


def _parent_death_watch() -> None:
    """Sai se o app pai morrer (ppid vira 1) -- evita orfao segurando o mic."""
    while True:
        time.sleep(2)
        if os.getppid() == 1:
            os._exit(0)


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        log(f"{name} invalido ({raw!r}); usando {default}")
        return default


def _env_int(name: str, default: int) -> int:
    return int(_env_float(name, default))


def _default_refs_dir() -> str:
    return os.path.expanduser("~/Library/Application Support/neo-desktop/wake/refs")


def limit_onnx_threads():
    import onnxruntime as ort

    original = ort.InferenceSession

    def single_thread(*args, **kwargs):
        options = kwargs.get("sess_options") or ort.SessionOptions()
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1
        options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        kwargs["sess_options"] = options
        return original(*args, **kwargs)

    ort.InferenceSession = single_thread


def load_stop_detectors(refs_dir, stop_slugs, threshold):
    from eff_word_net.audio_processing import Resnet50_Arc_loss
    from eff_word_net.engine import HotwordDetector

    model = Resnet50_Arc_loss()
    detectors = []
    for slug in sorted(stop_slugs):
        try:
            det = HotwordDetector(hotword=slug, model=model,
                                  reference_file=os.path.join(refs_dir, f"{slug}_ref.json"),
                                  threshold=threshold, continuous=False, verbose=False)
            detectors.append((slug, det))
        except Exception as e:
            log(f"stop '{slug}' ignorado: {e}")
    return detectors


class StopDetector:
    def __init__(self, detectors, threshold, cooldown, debug):
        self.detectors = detectors
        self.threshold = threshold
        self.cooldown = cooldown
        self.debug = debug
        self.last_fire = 0.0
        self.reset()

    def reset(self):
        import numpy as np

        self.buffer = np.zeros(STOP_WINDOW, dtype=np.float32)
        self.fill = 0

    def feed(self, frame, generation=None):
        import numpy as np

        self.buffer[:-FRAME] = self.buffer[FRAME:]
        self.buffer[-FRAME:] = frame.astype(np.float32) / 32768.0
        self.fill += FRAME
        now = time.monotonic()
        if self.fill < STOP_HOP or now - self.last_fire < self.cooldown:
            return
        self.fill = 0
        if np.max(np.abs(self.buffer)) < SILENCE_FLOOR:
            return
        best_slug, best_score = None, 0.0
        for slug, detector in self.detectors:
            try:
                result = detector.scoreFrame(self.buffer, unsafe=True)
            except Exception:
                continue
            if result:
                score = float(result.get("confidence", 0.0))
                if self.debug and score >= self.threshold - 0.08:
                    log(f"stop '{slug}' score={score:.3f}")
                if score >= self.threshold and score > best_score:
                    best_slug, best_score = slug, score
        if best_slug is not None:
            self.last_fire = now
            event = {"event": "interrupt", "model": best_slug, "score": round(best_score, 4)}
            if generation is not None:
                event["generation"] = generation
            emit(event)


class WakeTrigger:
    def __init__(self, threshold, cooldown, frames):
        self.threshold = threshold
        self.cooldown = cooldown
        self.frames = frames
        self.consecutive = 0
        self.last_fire = float("-inf")

    def observe(self, score, now):
        self.consecutive = self.consecutive + 1 if score >= self.threshold else 0
        if self.consecutive < self.frames or now - self.last_fire < self.cooldown:
            return False
        self.consecutive = 0
        self.last_fire = now
        return True


def run_detector(engine, model_path, load_model, need_frames, *, pilot=False, stop_bridge=None,
                 speaker=None, speaker_threshold=None) -> None:
    threshold = _env_float("NEO_WAKE_THRESHOLD", 0.5)
    stop_threshold = _env_float("NEO_WAKE_STOP_THRESHOLD", 0.64)
    cooldown_s = _env_float("NEO_WAKE_COOLDOWN_MS", 3000.0) / 1000.0
    stop_cooldown_s = _env_float("NEO_WAKE_STOP_COOLDOWN_MS", 800.0) / 1000.0
    debug = os.environ.get("NEO_WAKE_DEBUG", "").strip() in ("1", "true", "yes", "on")
    refs_dir = os.environ.get("NEO_WAKE_REFS_DIR", "").strip() or _default_refs_dir()
    stop_slugs = {
        s.strip() for s in os.environ.get("NEO_WAKE_STOP_SLUGS", "").split(",") if s.strip()
    }
    input_device = os.environ.get("NEO_WAKE_INPUT_DEVICE", "").strip() or None
    if input_device is not None and input_device.isdigit():
        input_device = int(input_device)

    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))

    if not os.path.exists(model_path):
        die(f"modelo {engine} nao encontrado: {model_path}")
        return

    try:
        import sounddevice as sd
    except Exception as e:
        die(f"sounddevice/PortAudio ausente: {e}")
        return

    try:
        if stop_bridge is None:
            limit_onnx_threads()
        wake_key, predict, reset = load_model(model_path)
    except Exception as e:
        die(f"falha ao carregar o modelo {engine}: {e}")
        return

    # --- STOP: EfficientWord-Net (few-shot, opcional) ------------------------
    stop_detectors = []
    if stop_slugs and stop_bridge is None:
        try:
            stop_detectors = load_stop_detectors(refs_dir, stop_slugs, stop_threshold)
        except Exception as e:
            log(f"EfficientWord-Net indisponivel; barge-in desligado: {e}")

    threading.Thread(target=_stdin_reader, daemon=True).start()
    threading.Thread(target=_parent_death_watch, daemon=True).start()

    if stop_bridge is not None and stop_slugs:
        try:
            stop_bridge.start()
        except Exception as e:
            die(f"Nao foi possivel preparar a interrupcao por voz: {e}")

    stop = StopDetector(stop_detectors, stop_threshold, stop_cooldown_s, debug)
    trigger = WakeTrigger(threshold, cooldown_s, need_frames)
    was_speaking = False
    opened = False

    try:
        with sd.InputStream(
            samplerate=SAMPLE_RATE, channels=1, dtype="int16",
            blocksize=FRAME, device=input_device,
        ) as stream:
            opened = True
            emit({
                "event": "ready",
                "engine": engine,
                "models": [wake_key] + (sorted(stop_slugs) if stop_bridge else [s for s, _ in stop_detectors]),
                "threshold": threshold,
                "window": FRAME,
                "input": str(stream.device),
            })
            while True:
                data, overflowed = stream.read(FRAME)
                if overflowed:
                    if speaker is not None:
                        speaker.reset()
                    log("overflow de audio")
                    if stop_bridge is not None:
                        reset()
                    trigger.consecutive = 0
                    stop.reset()
                    if stop_bridge is not None:
                        stop_bridge.reset()
                frame_i16 = data[:, 0]
                now = time.monotonic()
                speaking = _tts_speaking.is_set()
                if speaking != was_speaking:
                    if speaker is not None:
                        speaker.reset()
                    if stop_bridge is not None:
                        reset()
                    trigger.consecutive = 0
                    stop.reset()
                    if stop_bridge is not None:
                        stop_bridge.reset()
                    was_speaking = speaking

                if stop_bridge is not None and stop_slugs:
                    stop_bridge.check()

                if speaking:
                    # --- barge-in "pare": alimenta a janela do EfficientWord-Net ---
                    if stop_bridge is not None and stop_slugs:
                        stop_bridge.feed(frame_i16)
                    elif stop_detectors:
                        stop.feed(frame_i16)
                    continue

                # --- WAKE (ocioso) ---
                # openWakeWord (doc do predict) recomenda ALIMENTAR e PONTUAR todo
                # frame de 1280 (80ms) continuamente -- ele mesmo trata silencio
                # (score ~0). O gate de SILENCE_FLOOR anterior PULAVA o score de
                # frames baixos (continue) e fragmentava a deteccao: com mic mais
                # quieto dava "nem escuta". Agora scoreia sempre, como o upstream.
                score = predict(frame_i16)
                if speaker is not None:
                    speaker.feed(frame_i16)
                if score >= SCORE_EMIT_FLOOR:
                    # monitor de teste no app (tela "Teste de Wake"): mostra o score
                    # de cada fala tipo-wake, mesmo abaixo do limiar (near-misses).
                    emit({"event": "score", "model": wake_key, "score": round(float(score), 4)})
                if debug and score >= threshold - 0.15:
                    log(f"wake score={score:.3f} consec={trigger.consecutive}")
                if trigger.observe(score, now):
                    if speaker is not None:
                        started_verifying = time.monotonic()
                        speaker_score = speaker.score()
                        accepted = speaker_score is not None and speaker_score >= speaker_threshold
                        log(f"speaker score={speaker_score} accepted={accepted} "
                            f"wake={score:.3f} elapsed_ms={(time.monotonic()-started_verifying)*1000:.0f}")
                        speaker.reset()
                        if not accepted:
                            reset()
                            continue
                    if stop_bridge is not None:
                        reset()
                    emit({"event": "candidate" if pilot else "wake", "model": wake_key,
                          "score": round(float(score), 4)})
    except KeyboardInterrupt:
        pass
    except Exception as e:
        die(f"erro no stream de audio: {e}", retryable=opened)
