# neo-voice

Serviço de **voz** do Neo: transforma fala em texto (**STT**) e texto em fala (**TTS**) para os
clientes do Neo (desktop, ilha da notch, painel web e core).

Os modelos pesados rodam na GPU de um **PC gamer** (RTX 5070 Ti). Um serviço leve em FastAPI fica
na frente deles, expõe uma API única na porta `5002` e **continua funcionando quando o PC está
desligado**, usando motores reserva.

> Nos comandos abaixo, troque `<PC_GAMER>`, `<HOST_VOZ>`, `<LXC_CPU>` e `<CELULAR>` pelos endereços
> da sua rede.

## Sumário

- [Visão geral](#visão-geral)
- [Hardware: o que roda onde](#hardware-o-que-roda-onde)
- [Motores](#motores)
- [Como o serviço decide quem atende](#como-o-serviço-decide-quem-atende)
- [API](#api)
- [Quem consome](#quem-consome)
- [Como subir](#como-subir)
- [Configuração](#configuração)
- [Medições](#medições)
- [Diagnóstico](#diagnóstico)
- [Estado atual e pendências](#estado-atual-e-pendências)
- [Estrutura da pasta](#estrutura-da-pasta)

## Visão geral

```mermaid
flowchart LR
  subgraph C[Clientes]
    D[neo-desktop-tauri<br/>Modo Live e notch]
    P[neo-panel]
    K[neo-core<br/>catálogo de vozes]
  end

  subgraph S["neo-voice :5002 (FastAPI, só CPU)"]
    V[VAD Silero<br/>+ correção do texto]
    M[monitor de engines]
    KO[Kokoro<br/>TTS reserva]
  end

  subgraph G["PC gamer — RTX 5070 Ti"]
    STT["STT Parakeet :5005<br/>Windows nativo"]
    TTS["Engines de TTS :5006–5011<br/>WSL2 Ubuntu"]
  end

  CPU["STT Parakeet em CPU :5005<br/>LXC no Proxmox"]
  CEL["STT Parakeet WebSocket :5007<br/>celular Android (Termux)"]
  OR[OpenRouter<br/>STT na nuvem]

  C -->|HTTP e WebSocket| S
  S --> STT
  S --> TTS
  S -.reserva 1 de STT.-> CPU
  S -.reserva 2 de STT.-> CEL
  S -.reserva 3 de STT.-> OR
```

**Por que assim:**

- Os clientes rodam em Mac (Apple Silicon, sem CUDA). Os modelos rodam muito mais rápido na RTX.
- Os motores são desacoplados: o cliente fala só com o `neo-voice` e não sabe qual GPU, modelo ou
  reserva atendeu.
- O PC gamer dorme, reinicia e disputa VRAM. Por isso há motores reserva e um monitor que desvia
  do que está fora.

## Hardware: o que roda onde

| Máquina | Hardware | O que roda | Obrigatória? |
|---|---|---|---|
| **PC gamer** | **NVIDIA RTX 5070 Ti 16 GB** (Blackwell, `sm_120`), Windows 11 + WSL2 Ubuntu, driver 596.21 | STT na GPU e todos os engines de TTS | Para voz de qualidade |
| **Host de voz** | LXC no Proxmox com Docker | O serviço `neo-voice` (container), com Silero VAD e Kokoro em CPU | Sim (ou rode o serviço em outra máquina) |
| **LXC de CPU** | Intel i9-10900 (10 núcleos / 20 threads, AVX2, sem AVX-512/VNNI), 8 GB, Ubuntu 22.04 | STT Parakeet em CPU (`int8`) | Não, é reserva |
| **Celular Android** | Sem root, ~7 GB de RAM, Termux + Debian (proot) | STT Parakeet em CPU (`int8`, 4 threads), por WebSocket | Não, é reserva |
| **VPS** (alternativa) | 4 vCPUs AMD EPYC, ~8 GB, Ubuntu 24.04 | Outra instância do `neo-voice`, que chega ao PC por ZeroTier | Não |
| **OpenRouter** | Nuvem | STT de último recurso (modelo em `NEO_STT_OPENROUTER_MODEL`; padrão Parakeet v3, em uso `nvidia/nemotron-3.5-transcribe`) | Não |

Detalhes do PC gamer que afetam a instalação:

- O STT roda no **Windows nativo**; o TTS roda no **WSL2**. No Windows nativo o WDDM estrangulava o
  Qwen3-TTS (RTF ~1,13 contra ~0,87 no WSL, medidos na instalação).
- A distro do WSL foi movida para um disco secundário, porque o `C:` é pequeno.
- Blackwell exige **torch com CUDA 12.8 (`cu128`)** no TTS e as wheels `nvidia-*` (CUDA 12.9 /
  cuDNN 9) no STT.
- Os engines **não sobem sozinhos no boot**: são iniciados manualmente.

## Motores

### STT (fala → texto)

Modelo: **Parakeet TDT 0.6B v3** em ONNX (`onnx-asr`). No PC e no LXC, o mesmo
[`neo_stt_engine.py`](engine-stt/neo_stt_engine.py) atende por HTTP na porta `5005`; o celular roda
um servidor próprio por WebSocket na porta `5007`.

| Versão | Runtime | Desempenho | Observação |
|---|---|---|---|
| GPU (PC gamer) | `onnxruntime-gpu 1.23.2`, Python 3.10 | 2–66 s de áudio em 0,1–1,6 s (`int8`) | Primeira opção |
| CPU (LXC) | `onnxruntime`, `int8`, 8 threads | RTF ~0,05, pico de ~2,1 GB de RAM | Reserva local, sem custo |
| Celular (Termux) | `onnxruntime`, `int8`, 4 threads | RTF ~0,1; ~1,7 GB de RAM | Reserva local, sem custo |

> ### ⚠ Use `NEO_STT_QUANT=int8`, inclusive na GPU
> O encoder **fp32** do repositório ONNX perde fala a partir de ~16 s: devolve texto vazio ou
> truncado. Ver a tabela em [Medições](#o-encoder-fp32-perde-fala).

O modelo detecta o idioma sozinho e não aceita idioma fixo. Por isso uma fala curta em português
pode sair em inglês; a [correção do texto](#correção-do-texto) trata o caso mais comum.

### TTS (texto → fala)

Todos os engines têm a mesma API (`/health`, `/voices`, `/tts`) e rodam no WSL2. O serviço escolhe
pelo campo `backend`.

| `backend` | Porta | Modelo | RTF¹ | VRAM | Clona voz | Observação |
|---|---|---|---|---|---|---|
| `coqui` | 5007 | XTTS-v2 | ~0,14 | — | Sim | **O mais indicado para conversa ao vivo.** 58 vozes. Padrão do desktop |
| `f5` | 5010 | F5-TTS-pt-br | ~0,2 | ~2,1 GB | Sim² | Português nativo, o mais leve |
| `cosyvoice` | 5009 | Fun-CosyVoice3 0.5B | ~0,5 | ~3,8 GB | Sim | Português não é idioma oficial; às vezes estica a fala |
| `chatterbox` | 5011 | Chatterbox Multilingual | ~0,57 | ~3,75 GB | Sim | Mais expressivo; fatia textos em até 200 caracteres |
| `qwen` | 5006 | Qwen3-TTS 0.6B | ~1,9 | — | Sim | 9 vozes. Mais lento que tempo real; não serve para conversa. Padrão da API |
| `dia` | 5008 | Nari Dia 1.6B | — | — | Não | Só inglês. Não está instalado hoje |
| `kokoro` | no serviço | Kokoro-82M (ONNX) | ~0,8 na VPS | só CPU | Não | Reserva automática, voz `pf_dora` |

¹ RTF = tempo de síntese ÷ duração do áudio. Menor que 1 é mais rápido que tempo real. Medidos em
junho e julho de 2026; variam bastante quando há disputa pela GPU.
² O F5 precisa também da transcrição do áudio de referência; o engine a obtém no STT da porta 5005.

**Teto de VRAM:** os seis engines de TTS mais o STT **não cabem** nos 16 GB. Em teste, a ocupação
chegou a 15,8 GB e o Coqui ficou de fora. Ligue só o que for usar.

**Clonagem:** envie um áudio de referência (6–20 s de fala limpa) para `POST /clone`. A voz aparece
como `clone_<id>` e persiste entre reinícios. Clone apenas vozes que você tem autorização para usar.

**Licenças dos modelos:** confira antes de usar fora do ambiente pessoal. O XTTS-v2 (CPML) e os
pesos base do F5-TTS (CC-BY-NC) são de uso não comercial.

## Como o serviço decide quem atende

### Monitor de engines

[`engine_monitor.py`](service/engine_monitor.py) consulta o `/health` de cada engine a cada 4 s e
guarda `up`, `down` ou `unknown` em memória. A primeira varredura termina **antes** de o serviço
aceitar requisições, e cada requisição real também atualiza a tabela. No STT, **só engine `up`
recebe áudio**: o que está desligado é pulado na hora, sem esperar timeout. A tabela aparece em
`GET /engines/status`.

### Reservas de STT

```
PC gamer (GPU)  →  LXC (CPU)  →  celular  →  OpenRouter (só a transcrição final)
```

Cada fala vai direto ao **primeiro dessa lista que está disponível**. Quando um engine mais à frente
volta, ele retoma a prioridade em até ~6 s. `GET /engines/status` mostra a lista e o próximo destino:

```json
"stt_route": { "next": "local-phone", "route": [
  { "source": "local",       "status": "down" },
  { "source": "local-cpu",   "status": "down" },
  { "source": "local-phone", "status": "up"   } ] }
```

Se um engine some entre duas varreduras, só a primeira fala depois disso paga a descoberta, e ela é
refeita no próximo da lista:

| Situação | Atraso extra nessa fala |
|---|---|
| Porta fechada (engine parado) | desprezível |
| Máquina desligada ou fora da rede | até 1,5 s (`NEO_STT_ENGINE_CONNECT_TIMEOUT`) |
| Engine travado, aceitando conexão sem responder | 4 s + metade da duração da fala, no máximo 20 s |

As transcrições parciais (legenda ao vivo) rodam em paralelo à captura, uma por vez: com engine
lento saem menos parciais, sem atrasar o texto final. Elas não vão para a nuvem, a menos que
`NEO_STT_FALLBACK_PARTIALS=1`. A origem aparece no log e no campo `source` (`local`, `local-cpu`,
`local-phone` ou `openrouter`).

### Reserva de TTS

Se o engine escolhido está fora ou falha, o **Kokoro** sintetiza na CPU do próprio serviço, com uma
voz diferente da escolhida. A resposta informa a origem em `source` (`engine` ou `kokoro`).

Dois controles, ajustáveis em tempo real (e pelo neo-panel):

| Controle | Ligado | Desligado |
|---|---|---|
| `/tts/fallback` | Kokoro cobre engine fora ou com erro | Falha do engine vira erro |
| `/tts/hedge` | Em engine mais rápido que tempo real, se o 1º áudio demora (mínimo 6 s), o Kokoro corre em paralelo e fala quem chegar primeiro | **Voz escolhida a todo custo:** o Kokoro fica proibido em qualquer caminho |

No modo "a todo custo", o `/ws/tts` insiste no engine (espera crescente de 1 a 15 s). Depois de duas
falhas, divide o trecho e tenta cada parte; um pedaço curto que nunca sai é pulado.

### Streaming sem buracos (`/ws/tts`)

- O texto é dividido em frases; a primeira sai sozinha, para o som começar cedo.
- A síntese do próximo trecho acontece enquanto o atual toca.
- O tamanho de cada trecho segue a folga de áudio já entregue e o RTF medido na hora.
- Engines mais lentos que tempo real acumulam áudio antes de começar (`NEO_TTS_PREBUFFER`).
- 60 ms de silêncio no início evitam que o primeiro fonema seja cortado.
- Se o cliente desconecta, a síntese em andamento é cancelada.

### Correção do texto

| Direção | Módulo | O que faz |
|---|---|---|
| Antes de falar | [`tts_text.py`](service/tts_text.py) | Escreve números, moeda, horas, datas e unidades por extenso em pt-BR; ajusta a pronúncia ("Neo" → "níu") |
| Depois de ouvir | [`stt_text.py`](service/stt_text.py) | Corrige o nome do assistente ("Neil", "New", "Knew" → "Neo") e descarta o eco da palavra de ativação |

Plano e medições da correção de entrada:
[`voice-input-normalization-plan.md`](../neo-core/docs/voice-input-normalization-plan.md).

### Detecção de fala

O Silero VAD fecha a fala após 0,8 s de silêncio. O silêncio final é mantido de propósito: o
Parakeet precisa dele para fechar a última palavra (aparar fazia "Cuba" virar "Cubo").

## API

Serviço em `http://<HOST_VOZ>:5002`.

| Rota | Função |
|---|---|
| `GET /` | Painel web com as abas **Ouvir** (STT) e **Falar** (TTS) |
| `WS /ws/panel` | STT: recebe PCM int16 mono 16 kHz e devolve JSON `partial`, `final` ou `response` |
| `WS /ws/audio` | STT no formato antigo: `FINAL_TEXT:` e `FINAL_RESPONSE:` |
| `WS /ws/tts` | TTS em streaming: envia um JSON e recebe `start`, vários `chunk` (JSON + PCM binário) e `done` |
| `POST /tts` | TTS sem streaming, devolve `audio/wav` (header `X-TTS-Source`) |
| `GET /voices?backend=` | Vozes do engine |
| `POST /clone` | Clona uma voz (multipart: `file`, `name`, `backend`) |
| `GET /health` | Estado do serviço, dos engines e das reservas |
| `GET /engines/status` | Tabela do monitor |
| `GET\|POST /stt/fallback` | Liga e desliga o OpenRouter |
| `GET\|POST /tts/fallback` | Liga e desliga o Kokoro |
| `GET\|POST /tts/hedge` | Liga e desliga a corrida por lentidão |
| `GET\|POST /stt/lexicon` | Edita o léxico de correção e a lista de palavras intocáveis |
| `POST /stt/normalize` | Testa a correção em um texto, sem áudio |

Exemplo:

```bash
curl -X POST http://<HOST_VOZ>:5002/tts \
  -H 'Content-Type: application/json' \
  -d '{"text": "Olá, eu sou o Neo.", "backend": "coqui", "language": "pt"}' \
  -o ola.wav
```

O campo `language` aceita o código ISO (`pt`); o serviço traduz para `portuguese` no Qwen.

> **Segurança:** use somente em rede privada. `NEO_STT_APIKEY` é repassada aos engines e protege
> apenas o `/ws/panel`; as demais rotas do serviço não exigem autenticação.

### Engine STT direto (porta 5005)

- `GET /health`: modelo, providers, `on_gpu` e nome da GPU.
- `POST /transcribe`: arquivo (`file`, wav/flac/ogg) ou PCM int16 cru com o header `X-Sample-Rate`.
- `WS /ws/transcribe`: envie PCM e o texto `flush` para fechar a fala.

## Quem consome

| Cliente | Uso | Como apontar |
|---|---|---|
| [`neo-desktop-tauri`](../neo-desktop-tauri/) | Modo Live e ilha da notch (STT e TTS) | `NEO_VOICE_WS_URL`; `NEO_VOICE_TTS_BACKEND` (padrão `coqui`) |
| [`neo-panel`](../neo-panel/) | Ajustes de voz, reservas e léxico | Proxy `/neo-voice` do Vite; `NEO_VOICE_URL` |
| [`neo-core`](../neo-core/) | Lista e resolve vozes ("usa a voz X", imitação) | `NEO_VOICE_URL` |
| `neo-pcgamer` (fora deste repositório) | Painel no próprio PC: VRAM e liga/desliga engines | `config.json` |

O desktop também tem, em Configurações, um painel que inicia, reinicia e para os engines por SSH.

## Como subir

A ordem normal é: **1)** engines no PC gamer, **2)** serviço, **3)** conferir o `/health`.

### 1a. STT no PC gamer (Windows)

```powershell
# instalação (uma vez), na pasta do engine
py -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
powershell -ExecutionPolicy Bypass -File open_firewall.ps1

# dia a dia: roda destacado, sobrevive ao fim da sessão SSH e grava em engine.log
powershell -ExecutionPolicy Bypass -File engine_ctl.ps1 start   # status | stop | restart
```

Para rodar em primeiro plano, use `run_engine.ps1`. Para testar só a GPU:
`.\.venv\Scripts\python probe_gpu.py <audio.wav>`.

### 1b. TTS no PC gamer (WSL2)

Cada engine tem sua pasta e seu ambiente Python dentro do WSL, e um script de controle executado
pelo Windows:

| Engine | Pasta no WSL | Script de controle | Recria o portproxy? |
|---|---|---|---|
| Qwen | `/opt/neo-tts` | `engine_ctl_wsl.ps1` | Não |
| Coqui | `/opt/neo-coqui` | `engine_ctl_coqui_wsl.ps1` | Não |
| Dia | `/opt/neo-dia` | `engine_ctl_dia_wsl.ps1` | Não |
| CosyVoice | `/opt/neo-cosyvoice` | `engine_ctl_cosyvoice_wsl.ps1` | Sim |
| F5 | `/opt/neo-f5` | `engine_ctl_f5_wsl.ps1` | Sim |
| Chatterbox | `/opt/neo-chatterbox` | `engine_ctl_chatterbox_wsl.ps1` | Sim |

```powershell
powershell -ExecutionPolicy Bypass -File engine_ctl_coqui_wsl.ps1 start   # status | stop | restart
```

Há scripts de instalação para Qwen, Coqui e Dia (`setup_wsl_*.sh`). CosyVoice, F5 e Chatterbox
foram instalados à mão.

Requisitos que costumam pegar:

- **Coqui:** Python 3.11 (via `uv`) e `transformers==4.57.3`; a série 5.x quebra a importação.
- **`PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True`** evita falso erro de memória no WSL (os
  scripts já definem).
- **Áudio de referência:** os engines trocam `torchaudio.load` por `soundfile`, porque o
  `torchcodec` não funciona no WSL.
- **CosyVoice:** o modelo exige um prefixo no texto (o engine já acrescenta) e o `PYTHONPATH` do
  Matcha-TTS (o script de controle já define).

#### Rede do WSL2 (portproxy)

Um engine no WSL só é alcançável pela rede com `netsh portproxy`, e o IP do WSL **muda a cada
reinício**. Os scripts marcados com "Sim" refazem isso no `start`. Para os demais, rode como
administrador:

```powershell
$wsl = (wsl hostname -I).Trim().Split(' ')[0]
foreach ($p in 5006,5007) {
  netsh interface portproxy delete v4tov4 listenport=$p listenaddress=0.0.0.0 | Out-Null
  netsh interface portproxy add v4tov4 listenport=$p listenaddress=0.0.0.0 connectport=$p connectaddress=$wsl
  $n = "neo-voice $p"
  if (-not (Get-NetFirewallRule -DisplayName $n -ErrorAction SilentlyContinue)) {
    New-NetFirewallRule -DisplayName $n -Direction Inbound -Action Allow -Protocol TCP -LocalPort $p | Out-Null
  }
}
```

### 1c. STT em CPU (opcional, Linux)

```bash
# em /opt/neo-stt-cpu
python3 -m venv .venv && .venv/bin/pip install -r requirements-cpu.txt
cp neo-stt-cpu.service /etc/systemd/system/ && systemctl enable --now neo-stt-cpu
./engine_ctl.sh status        # start | stop | restart | status
```

`NEO_STT_THREADS=8` é o melhor valor no i9-10900; com 20 threads o áudio curto fica ~40% mais lento.

### 1d. STT no celular (opcional, Termux)

O servidor do celular **não está neste repositório**. O `neo-voice` espera este protocolo:

| Direção | Mensagem |
|---|---|
| serviço → celular | frame binário PCM int16 mono (`?sample_rate=16000` na URL), depois `{"event": "end"}` |
| celular → serviço | `{"type": "final", "text": ..., "reason": "end" \| "max_len"}` (parciais são ignoradas) |
| saúde | `GET /health` por HTTP, na mesma porta |

Para ligar, defina no `service/.env`:

```bash
NEO_STT_PHONE_URL=ws://<CELULAR>:5007
# NEO_STT_PHONE_TOKEN=...   # se o servidor exigir token
```

O serviço precisa alcançar o celular pela rede: na mesma Wi-Fi ou por VPN. Medido da VPS por
VPN (26/11/2026), o celular ficou mais lento que o OpenRouter: 1,8 a 2,9 s contra 0,6 a 1,0 s.

Com `nvidia/nemotron-3.5-transcribe` (mesma data, medido da VPS), a mediana foi de 0,5 a 0,8 s.
Esse modelo **inventa texto em áudio sem fala** ("Okay.", frases inteiras), e enviar `language=pt`
piora. O filtro de voz (VAD) segurou silêncio, ruído e cliques sintéticos antes de chegar a ele.

`NEO_STT_OPENROUTER_LANGUAGE` define o idioma enviado à nuvem (vazio = não envia). O
`deepgram/nova-3` depende dele: sem idioma devolve texto sem sentido; com `pt-BR` inventou texto
em 8 de 15 áudios sem fala; com `multi`, em nenhum.

No aparelho, o engine é iniciado pelo script de inicialização do Termux, que roda ao abrir o app.
Para rodar também depois de reiniciar o celular, é preciso o app Termux:Boot.

### 2. O serviço

**Com Docker (recomendado, inclui o Kokoro).** Na raiz do repositório:

```bash
cp neo-voice/service/.env.example neo-voice/service/.env   # preencha OPENROUTER_API_KEY, se quiser
# no .env da raiz: PCGAMER_HOST=<PC_GAMER>
docker compose up -d --build neo-voice
```

Pontos de atenção:

- O compose da raiz publica a porta só em `127.0.0.1:5002`. Para atender outras máquinas da rede,
  ajuste `ports`.
- Defina `NEO_STT_CPU_ENGINE_URL` para o seu LXC, ou deixe vazio para desligar essa reserva.
- O código fica **dentro da imagem**: toda mudança exige `--build`. O recarregamento automático do
  `neo-core` não vale aqui.
- O host de voz do Proxmox usa um compose próprio, que não está neste repositório. Os arquivos são
  sincronizados para lá com Mutagen e a imagem é reconstruída no host.

**Sem Docker (desenvolvimento no Mac).**

```bash
cd neo-voice/service
/usr/bin/python3 -m venv .venv-sys
.venv-sys/bin/python -m pip install -r requirements.txt
NEO_STT_ENGINE_URL=http://<PC_GAMER>:5005 \
NEO_COQUI_ENGINE_URL=http://<PC_GAMER>:5007 \
  .venv-sys/bin/python neo_voice_server.py      # http://localhost:5002
```

Neste modo o Kokoro não fica disponível, a menos que você instale `kokoro-onnx` e aponte os arquivos
do modelo (`NEO_TTS_KOKORO_MODEL` e `NEO_TTS_KOKORO_VOICES`).

- **Rede Local do macOS:** um Python sem essa permissão falha com `Errno 65 No route to host`. Use o
  Python do sistema ou conceda a permissão em *Ajustes → Privacidade e Segurança → Rede Local*.
  Diagnóstico: `service/check_local_network.py`.
- **Microfone no painel web:** o navegador só libera em `localhost` ou HTTPS. Para um host remoto,
  use `ssh -L 5002:localhost:5002 <HOST_VOZ>` e abra `http://localhost:5002`.

### 3. Conferir

```bash
curl http://<HOST_VOZ>:5002/engines/status
```

## Configuração de transcrição e fim de turno

Abra `/config` pelo painel do neo-voice. A configuração é salva em
`service/state/stt_pipeline.json`. A tela informa se a chave do OpenRouter foi
carregada a partir do ambiente do serviço. Para acessar pela rede, configure
`NEO_STT_APIKEY` e use essa chave na tela.

### Smart Turn local

A imagem Docker inclui o modelo e as dependências. Para executar o serviço
diretamente em um host com wheels de ONNX Runtime compatíveis, instale
`requirements-smart-turn.txt` e coloque os pesos oficiais em
`neo-voice/service/state/smart-turn-v3.2-cpu.onnx`. Se usar outro diretório,
defina `NEO_SMART_TURN_MODEL` no ambiente do serviço. Em Termux, verifique
a disponibilidade da wheel para seu ambiente Python ou execute o serviço
em Linux/macOS. [Pesos oficiais do Smart Turn](https://huggingface.co/pipecat-ai/smart-turn-v3/blob/f766f81/smart-turn-v3.2-cpu.onnx)

Em **Fim da fala**, selecione **Silero + Smart Turn**. O Silero sinaliza uma
pausa e o Smart Turn estima se o usuário terminou. A pausa máxima limita a
espera. Se a inferência falhar, o serviço pode fechar por silêncio. O evento
final registra o motivo e um ID da fala. O Desktop solicita somente a
transcrição e entrega o texto pela sessão gRPC existente.

### OpenRouter

- Use **Somente OpenRouter** para testar a rota no microfone. O envio para
  transcrição ocorre por HTTP no final da fala. A opção **Somente local**
  força o uso dos motores locais. **Local com reserva configurada** segue o
  toggle de fallback existente.
- Use **Transcrever arquivo** para comparar gravações de até 20 segundos com
  diferentes modelos e idiomas. O teste mostra o texto bruto, o tratado,
  o tempo e o custo quando o OpenRouter o informa.
- Em **Correção da transcrição**, cadastre variantes conhecidas no formato
  `Gion = Zion`. Para reproduzir o ensaio inicial, escolha
  `google/gemini-2.5-flash-lite` e provider `google-ai-studio`. Salve e use
  **Testar correção** com “Revise os registros do Gion. Não abra o Docker.”
  O LLM escolhe substituições da lista permitida. O serviço aplica somente
  essas substituições e preserva o texto se a resposta for inválida ou
  exceder o prazo. A correção ao vivo exige ativação separada.
- **Sugerir ajustes em toda fala final** envia a transcrição ao corretor mesmo
  sem aliases cadastrados. Os ajustes sugeridos aparecem à parte no painel.
  Somente o modo **Variantes cadastradas** aplica correções do LLM ao texto
  entregue ao Neo.

O provider fixo vale para a rota de chat do corretor. Na transcrição,
o modelo identifica a opção de STT, e o gateway resolve o provedor.
Os dois testes funcionam fora da conversa. [Roteamento de transcrição no OpenRouter](https://openrouter.ai/blog/tutorials/transcription-on-openrouter/#how-does-provider-routing-work-for-transcription)

### Contexto recente da conversa

O serviço mantém até quatro mensagens de voz por WebSocket, limitadas a 320
caracteres cada. Quando uma fala curta faz referência ao que acabou de ser
dito, a normalização local pode usar as duas mensagens anteriores. Respostas
do Neo entram nessa janela quando retornam pelo próprio serviço ou quando o
cliente Live as encaminha. A janela em memória termina com a conexão. O Neo
Core mantém o histórico da conversa para os próximos turnos do agente.

A opção **Enviar também as quatro últimas falas da conexão ao corretor**
fica desativada por padrão. Se ativada junto com a correção por LLM, essas
mensagens são incluídas nos pedidos ao OpenRouter, conforme o modo do corretor.

Para investigar palavras erradas, marque **Ouvir o áudio enviado ao
transcritor** antes de iniciar a captura. O painel guarda na aba o último
trecho processado. **Comparar com OpenRouter** envia explicitamente esse mesmo
trecho ao modelo remoto selecionado em `/config` e mostra o resultado bruto
de cada transcrição, antes do corretor.

## Configuração

Principais variáveis. A lista completa está no topo de
[`neo_voice_server.py`](service/neo_voice_server.py) e no [`.env.example`](service/.env.example).
Os valores padrão dos endereços apontam para a rede original do projeto, então **defina os seus**.

| Variável | Padrão | Função |
|---|---|---|
| `NEO_STT_ENGINE_URL` | porta 5005 | STT na GPU |
| `NEO_STT_CPU_ENGINE_URL` | porta 5005 | STT em CPU; vazio desliga |
| `NEO_STT_PHONE_URL` | vazio | STT no celular (`ws://`); vazio desliga |
| `NEO_STT_PHONE_TOKEN` | vazio | Token do STT do celular |
| `NEO_STT_ENGINE_CONNECT_TIMEOUT` | `1.5` | Segundos para desistir de um engine que sumiu |
| `NEO_STT_TIMEOUT_BASE` / `NEO_STT_TIMEOUT_PER_SEC` | `4` / `0.5` | Prazo por fala: base + fator × duração |
| `NEO_TTS_ENGINE_URL` | porta 5006 | Qwen |
| `NEO_COQUI_ENGINE_URL` | porta 5007 | Coqui |
| `NEO_DIA_ENGINE_URL` | porta 5008 | Dia |
| `NEO_COSYVOICE_ENGINE_URL` | porta 5009 | CosyVoice |
| `NEO_F5_ENGINE_URL` | porta 5010 | F5 |
| `NEO_CHATTERBOX_ENGINE_URL` | porta 5011 | Chatterbox |
| `NEO_STT_PORT` | `5002` | Porta do serviço |
| `NEO_STT_APIKEY` | vazio | Chave repassada aos engines |
| `NEO_ENGINE_APIKEY` | vazio | Chave dos engines independente da autenticação do painel; quando vazia, usa `NEO_STT_APIKEY` |
| `NEO_CORE_URL` | vazio | Encaminha o texto transcrito ao core |
| `OPENROUTER_API_KEY` | vazio | Sem ela, não há STT na nuvem |
| `NEO_STT_FALLBACK` | `1` | STT na nuvem |
| `NEO_TTS_FALLBACK` | `1` | Kokoro |
| `NEO_TTS_HEDGE` | `1` | `0` = voz escolhida a todo custo |
| `NEO_TTS_ENGINE_TIMEOUT` | `20` (compose: `12`) | Segundos por trecho |
| `NEO_TTS_FIRST_AUDIO_HEDGE` | `6` | Prazo do 1º áudio |
| `NEO_TTS_LEXICON` | — | Pronúncias extras (JSON) |
| `NEO_STT_NORMALIZE` | `1` | Correção do texto transcrito |
| `VAD_SILENCE_SEC` | `0.8` | Silêncio que fecha a fala |
| `VAD_MIN_SPEECH_SEC` | `0.3` | Fala mínima aceita |
| `VAD_PREROLL_SEC` | `0.2` | Áudio guardado antes do início |
| `VAD_PARTIAL_SEC` | `0.6` | Intervalo das parciais |
| `VAD_MAX_UTTER_SEC` | `28` | Duração máxima; com engine fp32, use até `15` |

As escolhas feitas pelas rotas (`fallback`, `hedge`, léxico) ficam em `service/state/` e valem mais
que as variáveis. No Docker, esse diretório é um volume.

## Medições

### STT: CPU contra GPU

POST de PCM int16, mediana de 5, tempo de inferência do engine, sem rede.

| Áudio | CPU `int8` | RTX `int8` | CPU/RTX | RTX `fp32` (defeituosa) |
|---|---|---|---|---|
| 2 s | 140 ms | 105 ms | 1,3× | 27 ms |
| 5 s | 259 ms | 178 ms | 1,5× | 35 ms |
| 10 s | 464 ms | 299 ms | 1,6× | 58 ms |
| 15 s | 692 ms | 418 ms | 1,7× | 90 ms |
| 20 s | 909 ms | 528 ms | 1,7× | 115 ms |
| 28 s | 1,30 s | 710 ms | 1,8× | 141 ms |
| 66 s | 3,73 s | 1,58 s | 2,4× | 285 ms |

Em falas de 2–10 s, a CPU fica só 35–165 ms atrás da GPU. Como motor de parciais, ela acompanha o
ritmo de 0,6 s até ~13 s de fala acumulada; acima disso as parciais formam fila.

### O encoder fp32 perde fala

| Corte | fp32 (caracteres) | int8 (caracteres) |
|---|---|---|
| 16 s | **0** | 219 |
| 17 s | 173 | 245 |
| 18 s | **0** | 244 |
| 19 s | **0** | 253 |
| 21 s | 30 | 275 |
| 66 s | 159 | 812 |

A RTX e a CPU devolvem o mesmo resultado, e a troca cruzada de arquivos apontou o **encoder**. O
`int8` do repositório quantiza só os pesos de `MatMul`/`Gemm`. Na GPU ele é mais lento (o
`onnxruntime` insere cópias de memória), mas devolve a fala inteira.

## Diagnóstico

| Sintoma | Causa provável | O que fazer |
|---|---|---|
| Voz diferente da escolhida | Caiu no Kokoro | Veja `source` na resposta e `/engines/status` |
| TTS com timeout, STT funcionando | portproxy do WSL perdido após reinício | `start` do script ou o bloco `netsh` acima |
| STT lento depois de o PC dormir | Perdeu o contexto CUDA e foi para CPU | `engine_ctl.ps1 restart` |
| `Wsl/Service/E_UNEXPECTED` | WSL degradado | `wsl --shutdown` e suba os engines de novo |
| Engine morre ao carregar | VRAM cheia | Pare engines que não usa |
| Fala longa volta vazia | Engine STT em fp32 | `NEO_STT_QUANT=int8` |
| Engine fecha junto com o SSH | O OpenSSH do Windows mata a árvore de processos | Use `engine_ctl*.ps1 start` (lança via WMI) |
| CUDA não inicializa no Windows | DLLs fora do `PATH` | O engine adiciona `site-packages/nvidia/*/bin`; confira as wheels |
| "ponto" falado no fim das frases (XTTS) | Alucinação do modelo | Já contornado no engine; confira se a versão instalada é a atual |

Testes:

```bash
python3 -m pytest neo-voice/tests -q                             # roteamento e correção do texto
cd neo-voice/service                                             # com o venv do serviço
python ws_tts_test.py "texto" coqui ws://<HOST_VOZ>:5002/ws/tts  # 1º som e buracos
python ws_feed_wav.py <audio.wav> ws://<HOST_VOZ>:5002/ws/audio  # STT sem microfone
```

Nos logs do serviço, `TTS chunk N [...] margem=-...` indica que o áudio atrasou.

## Estado atual e pendências

**Verificação de 26/11/2026:**

- Os engines do PC gamer (5005–5011) não responderam à VPS por ZeroTier.
- O host de voz do Proxmox também não respondeu à VPS, e a rede dele não era alcançável da máquina
  de desenvolvimento, que estava em outra sub-rede. O estado desse host e do LXC de CPU **não foi
  confirmado**.
- A instância da VPS foi **atualizada nesta data** para o código atual. Com PC, LXC e celular fora do
  alcance dela, o STT vai direto ao OpenRouter (texto final 1,6 s depois do fim de uma fala de ~3 s)
  e a voz sai pelo Kokoro (1º áudio em 1,3 s). Ocupa ~1 GB de RAM. Publica só em `127.0.0.1:5002`.
- Com o serviço rodando no Mac, na mesma Wi-Fi do celular, o STT foi direto ao celular: texto final
  em 0,4 s (fala de 2 s), 0,7 s (5 s) e 1,4 s (13 s) depois do fim da fala.
- A troca de destino foi testada com um engine de PC simulado (ligar, morrer e travar).
- Os 59 testes passaram.

Os números de desempenho e VRAM deste documento são medições de junho e julho de 2026 e não foram
repetidos nessa verificação.

**Pendências conhecidas** (confirme na máquina antes de agir):

- [ ] Rodar o STT da GPU em `int8`: o `run_engine.cmd` do repositório não define `NEO_STT_QUANT`.
- [ ] Levar ao PC a versão atual do engine STT (correção de áudio estéreo) e do Chatterbox (pausa
      menor entre pedaços).
- [ ] Adicionar a recriação do portproxy aos scripts de Qwen, Coqui e Dia.
- [ ] Abrir caminho dos clientes até a instância da VPS (hoje só local nela).
- [ ] Celular: ligar o token e instalar o Termux:Boot (o STT já inicia ao abrir o Termux).
- [ ] Autenticação no serviço antes de qualquer exposição fora da rede privada.
- [ ] Avisar o cliente quando a voz cair no Kokoro.
- [ ] Reconhecimento de quem está falando: só o
      [plano](../neo-core/docs/speaker-recognition-plan.md), nada implementado.

## Estrutura da pasta

```
neo-voice/
├── service/                 # serviço :5002 (vai para a imagem Docker)
│   ├── neo_voice_server.py  # rotas, VAD, reservas e streaming
│   ├── engine_monitor.py    # tabela up/down dos engines
│   ├── stt_ws.py            # cliente do STT por WebSocket (celular)
│   ├── tts_text.py          # texto antes de falar
│   ├── stt_text.py          # texto depois de ouvir
│   ├── web/index.html       # painel web
│   └── *_test.py, ws_feed_wav.py, mic_to_engine.py
├── engine-stt/              # Parakeet: Windows (GPU) e Linux (CPU)
├── engine-tts/              # um engine por modelo + scripts de controle e instalação
├── scripts/                 # avaliação da correção contra transcrições reais
├── tests/
└── Dockerfile               # Python 3.11, torch CPU, Silero e Kokoro embutidos
```
