#!/usr/bin/env python3
"""
neo_wake_oww -- detector de wake word local do Neo Desktop, versao openWakeWord.

Substitui o few-shot do EfficientWord-Net (neo_wake.py) por um modelo openWakeWord
TREINADO (ei_neo.onnx, na 5070 Ti: TTS + a voz real do usuario -- ver
neo-wake-openwakeword-training). Motivo: a separacao de score do few-shot era
ridicula (positivos reais 0.64-0.69 com limiar 0.64 = margem 0.004). O openWakeWord
separa muito melhor, entao a regra de disparo aqui e SIMPLES (limiar + N frames +
cooldown), sem o hack de "2 hits guardados" que compensava o detector antigo.

Contrato JSON com o supervisor Rust (services/wake.rs) e IDENTICO ao neo_wake.py --
mesmos eventos, mesmas envs -- entao o Rust nao muda; so aponta NEO_WAKE_SCRIPT aqui.

    {"event":"ready","models":[...],"threshold":0.5,"window":1280}
    {"event":"wake","model":"ei_neo","score":0.93}      # acende o Modo Live
    {"event":"interrupt","model":"pare","score":0.88}    # barge-in (EfficientWord-Net)
    {"event":"log","message":"..."}
    {"event":"error","message":"..."}

WAKE = openWakeWord (models/ei_neo.onnx). STOP ("pare") continua no EfficientWord-Net
(few-shot pelas refs cadastradas): so age durante a fala do Neo, recall > precisao, e
nao foi (ainda) migrado. Os dois frameworks coexistem no .venv-eff.

Envs (compat com neo_wake.py):
    NEO_WAKE_OWW_MODEL       caminho do .onnx (default: <script_dir>/models/ei_neo.onnx)
    NEO_WAKE_THRESHOLD       limiar do wake (default 0.5)
    NEO_WAKE_OWW_FRAMES      frames consecutivos >= limiar p/ disparar (default 1)
    NEO_WAKE_STOP_THRESHOLD  limiar do "pare" (default 0.64)
    NEO_WAKE_COOLDOWN_MS     silencio minimo entre wakes (default 3000)
    NEO_WAKE_STOP_COOLDOWN_MS  cooldown do "pare" (default 800)
    NEO_WAKE_STOP_SLUGS      slugs que sao "stop" (ex.: "pare,pause")
    NEO_WAKE_REFS_DIR        pasta dos *_ref.json (stop). Default: Application Support.
    NEO_WAKE_INPUT_DEVICE    indice/nome do mic (default: SO)
    NEO_WAKE_DEBUG           1 = loga scores perto do limiar
"""
import os

from neo_wake_capture import _env_int, run_detector


def _default_model() -> str:
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "models", "ei_neo.onnx")


def load_openwakeword(model_path):
    from openwakeword.model import Model as OwwModel

    model = OwwModel(wakeword_models=[model_path], inference_framework="onnx")
    key = next(iter(model.models))
    return key, lambda frame: float(model.predict(frame)[key]), model.reset


def main() -> None:
    model_path = os.environ.get("NEO_WAKE_OWW_MODEL", "").strip() or _default_model()
    run_detector("openWakeWord", model_path, load_openwakeword,
                 max(1, _env_int("NEO_WAKE_OWW_FRAMES", 1)))


if __name__ == "__main__":
    main()
