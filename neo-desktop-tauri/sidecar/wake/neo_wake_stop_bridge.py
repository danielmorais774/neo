"""Bridge between the LiveKit capture process and the existing EfficientWord-Net runtime."""

import json
import os
from pathlib import Path
import queue
import subprocess
import threading

from neo_wake_capture import _tts_speaking, emit


class StopBridge:
    def __init__(self):
        self.process = None
        self.frames = queue.Queue(maxsize=8)
        self.generation = 0
        self.closing = threading.Event()

    def start(self):
        directory = Path(__file__).resolve().parent
        python = os.environ.get("NEO_WAKE_STOP_PYTHON") or str(directory / ".venv-eff/bin/python")
        self.process = subprocess.Popen(
            [python, "-u", str(directory / "neo_wake_stop_worker.py")],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        )
        for line in self.process.stdout:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if event.get("event") == "error":
                raise RuntimeError(event.get("message"))
            if event.get("event") == "ready":
                break
            emit(event)
        else:
            raise RuntimeError("O runtime de interrupcao encerrou durante a inicializacao.")
        threading.Thread(target=self.write_frames, daemon=True).start()
        threading.Thread(target=self.read_events, daemon=True).start()

    def write_frames(self):
        while not self.closing.is_set():
            try:
                generation, pcm = self.frames.get(timeout=0.2)
            except queue.Empty:
                continue
            if generation == self.generation:
                try:
                    self.process.stdin.write(bytes([generation]) + pcm)
                    self.process.stdin.flush()
                except (BrokenPipeError, OSError):
                    return

    def read_events(self):
        for line in self.process.stdout:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if event.get("event") == "interrupt" and (
                event.pop("generation", None) != self.generation or not _tts_speaking.is_set()
            ):
                continue
            emit(event)

    def check(self):
        if self.process.poll() is not None:
            raise RuntimeError("O runtime de interrupcao encerrou.")

    def reset(self):
        self.generation = (self.generation + 1) % 256

    def feed(self, frame):
        try:
            self.frames.put_nowait((self.generation, frame.astype("<i2", copy=False).tobytes()))
        except queue.Full:
            self.reset()

    def close(self):
        self.closing.set()
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
