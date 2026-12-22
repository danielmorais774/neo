#!/usr/bin/env python3
"""Detector local de Axios. A captura e o barge-in usam o host do sidecar."""

import os
from pathlib import Path

from neo_wake_capture import SAMPLE_RATE, run_detector
from neo_wake_stop_bridge import StopBridge


def load_livekit(model_path):
    from livekit.wakeword import WakeWordModel
    from onnxruntime import SessionOptions

    options = SessionOptions()
    options.intra_op_num_threads = 1
    options.inter_op_num_threads = 1
    model = WakeWordModel(models=[model_path], sample_rate=SAMPLE_RATE, sess_options=options)
    key = Path(model_path).stem
    return "axios", lambda frame: float(model.predict(frame)[key]), model.reset


if __name__ == "__main__":
    model_path = os.environ.get("NEO_WAKE_LIVEKIT_MODEL") or str(
        Path(__file__).resolve().parent / "models" / "axios.onnx"
    )
    activate = os.environ.get("NEO_WAKE_LIVEKIT_ACTIVATE") == "1"
    bridge = StopBridge()
    try:
        speaker = None
        speaker_threshold = None
        if os.environ.get("NEO_WAKE_SPEAKER_ENABLED") == "1":
            from neo_wake_capture import die
            from neo_wake_speaker import SpeakerVerifier

            try:
                speaker_threshold = float(os.environ["NEO_WAKE_SPEAKER_THRESHOLD"])
                if not 0 < speaker_threshold < 1:
                    raise ValueError("Limiar de locutor precisa estar entre zero e um.")
                speaker = SpeakerVerifier(os.environ["NEO_WAKE_SPEAKER_MODEL"],
                                          os.environ["NEO_WAKE_SPEAKER_PROFILE"])
            except Exception as error:
                die(f"Verificação da voz indisponível: {error}")
        run_detector("LiveKit Axios", model_path, load_livekit, 1, pilot=not activate, stop_bridge=bridge,
                     speaker=speaker, speaker_threshold=speaker_threshold)
    finally:
        bridge.close()
