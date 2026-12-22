"""Local speaker verification on the PCM preceding a wake candidate."""

import argparse
from collections import deque
from hashlib import sha256
import json
import os
from pathlib import Path
import wave

import numpy as np


class SpeakerVerifier:
    def __init__(self, model, profile=None):
        import sherpa_onnx

        self.model_hash = sha256(Path(model).read_bytes()).hexdigest()
        config = sherpa_onnx.SpeakerEmbeddingExtractorConfig(
            model=str(model), num_threads=1, provider="cpu",
        )
        if not config.validate():
            raise ValueError("Modelo de locutor inválido.")
        self.extractor = sherpa_onnx.SpeakerEmbeddingExtractor(config)
        self.frames = deque(maxlen=50)  # Four seconds at the capture's 80 ms step.
        self.reference = None
        if profile:
            data = json.loads(Path(profile).read_text())
            if data["model_sha256"] != self.model_hash:
                raise ValueError("A referência de voz pertence a outro modelo.")
            vector = np.asarray(data["embedding"], dtype=np.float32)
            if vector.shape != (self.extractor.dim,) or not np.isfinite(vector).all():
                raise ValueError("Referência de voz inválida.")
            self.reference = self.normalize(vector)

    @staticmethod
    def normalize(vector):
        norm = np.linalg.norm(vector)
        if not np.isfinite(norm) or norm < 1e-8:
            raise ValueError("Referência de voz sem informação suficiente.")
        return vector / norm

    def reset(self):
        self.frames.clear()

    def feed(self, frame):
        self.frames.append(frame.copy())

    def embedding(self, pcm):
        # Trim the edges using 20 ms energy windows; never pad a short call into
        # a longer one. Silence contributes no evidence of speaker identity.
        pcm = np.asarray(pcm, dtype=np.int16)
        chunks = len(pcm) // 320
        if not chunks:
            return None
        audio = pcm[:chunks * 320].astype(np.float32) / 32768
        energy = np.sqrt(np.mean(audio.reshape(-1, 320) ** 2, axis=1))
        voiced = np.flatnonzero(energy >= max(0.003, float(energy.max()) * 0.12))
        if len(voiced) < 15:  # At least 300 ms of non-silent signal.
            return None
        audio = audio[voiced[0] * 320:(voiced[-1] + 1) * 320]
        stream = self.extractor.create_stream()
        stream.accept_waveform(sample_rate=16000, waveform=audio)
        stream.input_finished()
        if not self.extractor.is_ready(stream):
            return None
        return self.normalize(np.asarray(self.extractor.compute(stream), dtype=np.float32))

    def score(self):
        if self.reference is None:
            raise ValueError("Referência da voz ausente.")
        if not self.frames:
            return None
        vector = self.embedding(np.concatenate(self.frames))
        return None if vector is None else float(vector @ self.reference)


def read_wav(path):
    with wave.open(str(path)) as audio:
        if (audio.getnchannels(), audio.getsampwidth(), audio.getframerate()) != (1, 2, 16000):
            raise ValueError(f"{path.name}: esperado PCM mono 16-bit a 16 kHz.")
        return np.frombuffer(audio.readframes(audio.getnframes()), dtype="<i2")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--profile", type=Path, help="avalia uma sessão reservada usando a referência existente")
    args = parser.parse_args()
    data = json.loads(args.manifest.read_text())
    if args.profile:
        if data.get("purpose") != "speaker_validation":
            parser.error("avalie uma sessão marcada como validação de locutor")
        verifier = SpeakerVerifier(args.model, args.profile)
        profile = json.loads(args.profile.read_text())
        if data["session"] == profile["session"]:
            parser.error("cadastro e validação precisam ser sessões diferentes")
        scores = []
        for sample in data["samples"]:
            name = sample["file"]
            if Path(name).name != name:
                raise ValueError("Caminho inválido no manifesto.")
            pcm = read_wav(args.manifest.parent / name)
            # Clip-level diagnostic. Live verification uses context ending at
            # the wake candidate, so it still needs a separate streaming test.
            vector = verifier.embedding(pcm[-64000:])
            scores.append({"file": name, "score": None if vector is None else float(vector @ verifier.reference)})
        args.output.write_text(json.dumps({"session": data["session"], "speaker_role": data["speaker_role"],
                                          "scores": scores}, indent=2))
        print(f"{len(scores)} scores exportados. Compare sua voz com outras pessoas antes de escolher o limiar.")
        return
    if data.get("purpose") != "speaker_enrollment" or data.get("speaker_role") != "owner":
        parser.error("use uma sessão de cadastro da própria voz exportada pelo painel")
    verifier = SpeakerVerifier(args.model)
    vectors = []
    for sample in data["samples"]:
        name = sample["file"]
        if Path(name).name != name:
            raise ValueError("Caminho de áudio inválido no manifesto.")
        vector = verifier.embedding(read_wav(args.manifest.parent / name))
        if vector is None:
            raise ValueError(f"Fala insuficiente em {name}. Regrave o clipe.")
        vectors.append(vector)
    if len(vectors) < 6:
        parser.error("grave pelo menos seis tomadas para cadastrar sua voz")
    reference = verifier.normalize(np.mean(vectors, axis=0))
    profile = {
        "version": 1, "model_sha256": verifier.model_hash, "session": data["session"],
        "embedding": reference.tolist(), "samples": len(vectors),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.output.with_suffix(".tmp")
    with temporary.open("w", encoding="utf-8") as stream:
        os.chmod(temporary, 0o600)
        json.dump(profile, stream)
    os.replace(temporary, args.output)
    print(f"Referência local criada com {len(vectors)} tomadas.")


if __name__ == "__main__":
    main()
