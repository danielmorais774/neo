#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"
uv venv --python 3.11 .venv-livekit
uv pip install --python .venv-livekit/bin/python \
  'livekit-wakeword==2.1.3' 'sounddevice==0.5.5' 'numpy==2.4.6' 'onnxruntime==1.32.0' 'sherpa-onnx==2.0.3'
.venv-livekit/bin/python -c 'from livekit.wakeword import WakeWordModel; import sounddevice'
