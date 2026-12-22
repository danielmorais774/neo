# Wake word local no Neo Desktop

## Piloto Axios com LiveKit

Treine o `axios.onnx` conforme a F1 do [plano Axios](../../../neo-core/docs/wake-word-axios-livekit-plan.md#f1--treino-e-calibração). Coloque o modelo em `sidecar/wake/models/axios.onnx` ou indique seu caminho absoluto em `NEO_WAKE_LIVEKIT_MODEL`. A aba `/wake` do Neo Panel grava o roteiro em voz real. **Baixar sessão** exporta um `.tar` com o manifesto e todos os WAVs. Extraia o conteúdo na mesma pasta antes de medir.

```sh
cd neo-desktop-tauri
./sidecar/wake/setup-livekit.sh
NEO_WAKE_ENABLED=1 NEO_WAKE_ENGINE=livekit npx tauri dev
```

Abra **Configurações → Palavra de despertar → Testar reconhecimento**, inicie o teste e diga “Axios” e “acesso”. O piloto registra detecções sem abrir o Modo Live. O log `[Wake]` mostra o motor, a entrada e os disparos. Depois do aceite descrito no plano, `NEO_WAKE_LIVEKIT_ACTIVATE=1` permite abrir o Live por voz. Para usar o detector anterior, inicie sem `NEO_WAKE_ENGINE=livekit`.

O sidecar LiveKit usa Python 3.11 e abre o microfone uma vez. Quando há referências de interrupção cadastradas, ele passa PCM ao processo que roda EfficientWord-Net no ambiente original `.venv-eff`. Ajuste `NEO_WAKE_STOP_PYTHON` se esse ambiente estiver em outro caminho. O desktop pareado busca somente a política de wake no core. Em caso de indisponibilidade, usa a última política válida ou o padrão local. A inferência roda no Mac.

Para comparar o áudio do painel com o caminho nativo, use o mesmo microfone e repita um manifesto. Para calibrar, examine vários limiares. Na validação, use o limiar já escolhido e o áudio contínuo reservado. WAVs externos precisam ser PCM 16-bit mono a 16 kHz.

```sh
cd neo-desktop-tauri/sidecar/wake
.venv-livekit/bin/python record_dataset.py --from-manifest /caminho/axios-rodada.json --output /caminho/amostras-nativas
.venv-livekit/bin/python bench_wake.py --model models/axios.onnx --split calibracao \
  --threshold .35 .5 .65 --manifest /caminho/axios-rodada.json --negative /caminho/audio-continuo
.venv-eff/bin/python bench_wake.py --engine openwakeword --model models/ei_neo.onnx --split calibracao \
  --threshold .6 --frames 1 --manifest /caminho/axios-rodada.json --negative /caminho/audio-continuo
```

Na linha de base, ajuste `--threshold`, `--frames` e `--cooldown-ms` para refletir o processo atual. Além do roteiro do painel, passe gravações de “Ei Neo” com `--positive` para medir o gatilho antigo em mais condições. O relatório fornece o hash do modelo, o recall por limiar e os falsos disparos por hora do áudio contínuo. O teste no desktop mede latência, TTS e a abertura do Live.

## Cadastro few-shot e interrupção por voz

Detector de palavra-de-despertar do Neo Desktop. Roda **no Mac**, na CPU,
**offline** — independe do PC gamer e da rede. É o **Estágio 1** do Modo Live:
ao ouvir o gatilho, o app acende o Modo Live (Estágio 2, `useLiveMode`).

Reconhecimento **few-shot pela sua voz** (EfficientWord-Net): você grava algumas
amostras da frase ("Ei Neo") na interface; cada frase vira uma referência de
embeddings (`<slug>_ref.json`) e, ao vivo, o mic é comparado por similaridade.
É *speaker-dependent* — sintoniza no seu timbre.

```
mic (16kHz, 1.5s) → embedding → cosine vs refs → {"event":"wake",...} no stdout
                  → src-tauri/src/services/wake.rs (supervisor)
                  → evento Tauri "wake-detected" → useWakeWord → toggleLive()
```

## Setup (uma vez)

```bash
cd sidecar/wake
./setup.sh          # brew portaudio + venv .venv-eff + EfficientWord-Net (--no-deps) + pins
```

> Por que `--no-deps`: o EfficientWord-Net pina dependências quebradas
> (`PyAudio==0.2.11` não compila no arm64; `numpy==1.22`) e ainda roda
> `pip install` no *import-time* para `tflite_runtime`/`librosa`. O `setup.sh`
> instala o pacote sem deps e fixa o conjunto que funciona (ver `requirements.txt`),
> deixando o import limpo e offline.

## Como usar

1. Abra **Configurações → Palavra de despertar → Configurar interrupção por voz**.
2. Clique em **Gravar amostra** e diga “pare”. Repita até completar a contagem exibida.
3. Clique em **Ativar** na frase cadastrada. Com a escuta local ligada, diga “pare” durante uma resposta do Modo Live.

## Arquivos

- `neo_wake.py` — detector (sempre ligado): carrega `refs/*_ref.json`, escuta o
  mic em janelas de 1.5s (24000 amostras @16k) e emite `wake`.
- `neo_wake_enroll.py` — one-shot: gera `<slug>_ref.json` a partir dos `.wav`.
- `requirements.txt` / `setup.sh` — ambiente.

Armazenamento (gerenciado pelo Rust): `~/Library/Application Support/neo-desktop/wake/`
→ `manifest.json`, `samples/<slug>/NN.wav`, `refs/<slug>_ref.json`.

## Config por env (opcional; o Rust passa o que precisa)

```bash
NEO_WAKE_ENABLED=1          # autostart do detector ao abrir o app
NEO_WAKE_PYTHON=/abs/sidecar/wake/.venv-eff/bin/python
NEO_WAKE_SCRIPT=/abs/sidecar/wake/neo_wake.py
# NEO_WAKE_REFS_DIR=...      # default: ~/Library/Application Support/neo-desktop/wake/refs
# NEO_WAKE_THRESHOLD=0.7     # similaridade mínima 0..1
# NEO_WAKE_COOLDOWN_MS=3000
```

## Teste isolado (sem o app)

```bash
# precisa de uma frase já cadastrada (refs). Threshold/refs via env:
NEO_WAKE_REFS_DIR="$HOME/Library/Application Support/neo-desktop/wake/refs" \
  ./.venv-eff/bin/python neo_wake.py
```

## Precisão

Few-shot com poucas amostras é instantâneo e personalizado, porém mais sensível
a ruído/distância. Para ficar bom: grave **4–6 amostras** variando levemente o
tom, e ajuste `NEO_WAKE_THRESHOLD` (↑ menos falso-positivo, ↓ mais sensível).
