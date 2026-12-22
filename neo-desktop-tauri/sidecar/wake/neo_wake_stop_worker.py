"""Run the existing stop detector on PCM from the wake process. Owns no microphone."""

import os
import sys

from neo_wake_capture import (
    FRAME, StopDetector, _default_refs_dir, _env_float, emit, limit_onnx_threads, load_stop_detectors,
)

import numpy as np


def main():
    limit_onnx_threads()
    threshold = _env_float("NEO_WAKE_STOP_THRESHOLD", 0.64)
    cooldown = _env_float("NEO_WAKE_STOP_COOLDOWN_MS", 800) / 1000
    refs_dir = os.environ.get("NEO_WAKE_REFS_DIR") or _default_refs_dir()
    slugs = set(filter(None, os.environ.get("NEO_WAKE_STOP_SLUGS", "").split(",")))
    detectors = load_stop_detectors(refs_dir, slugs, threshold)
    if {slug for slug, _ in detectors} != slugs:
        raise RuntimeError("Nao foi possivel carregar as referencias de interrupcao.")

    stop = StopDetector(detectors, threshold, cooldown, False)
    emit({"event": "ready"})
    generation = None
    size = 1 + FRAME * 2
    while True:
        packet = sys.stdin.buffer.read(size)
        if len(packet) != size:
            return
        if packet[0] != generation:
            generation = packet[0]
            stop.reset()
        stop.feed(np.frombuffer(packet, dtype="<i2", offset=1), generation=generation)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        emit({"event": "error", "message": str(exc)})
        sys.exit(2)
