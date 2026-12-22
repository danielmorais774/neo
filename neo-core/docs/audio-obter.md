# Áudio como arquivo (`neo_audio_obter`)

Em produção desde 01/12/2026. O código está em `core/audio/`: `escolha.py` tem a nota, `tools.py` a tool e os scripts que rodam no sandbox. Os números ficam em `[audio]` no `config/neo.toml`.

## Por que existe

No E2E 57c8cd12 (01/12), o pedido foi "Quero o hino nacional da Espanha em MP3".
- Quatro `web_search` de música trouxeram só páginas de player (SoundCloud e YouTube).
- O `neo_video_candidatos` perguntou "qual destes?".
- Depois do "B", o `neo_bash_background` com yt-dlp do YouTube morreu em 3 s no "confirm you're not a bot".
- O `then` do job só continua em sucesso, então o pedido acabou ali, calado.

No meio de uma tarefa (montar uma faixa, cortar um trecho), um MP3 é insumo. Travar nele trava a tarefa inteira.

## Como funciona

Tudo roda no sandbox, pelas fontes que respondem ao IP da VPS. Medido em 01/12:

| Fonte | Como | Medida |
| --- | --- | --- |
| Wikimedia Commons | API `generator=search … filetype:audio`, arquivo direto com licença | 0,5 s |
| Internet Archive | `advancedsearch` (por downloads) + `metadata` de até 4 itens; MP3 direto. Em coletânea, só as faixas que citam o pedido | ~2 s |
| SoundCloud | `yt-dlp scsearchN:` e download pelo yt-dlp | 3,8 s |
| YouTube | **fora**: barra o sandbox em toda tentativa desde 17/11 | — |

1. **Busca:** as três fontes em paralelo, para a consulta e até 2 alternativas (outros nomes ou idiomas).
2. **Nota (código, sem degrau "perguntar"):**
   - `peso_cobertura` × fração dos termos do pedido no título, autor ou álbum;
   - mais o `peso_fonte` (Commons 0,25, Archive 0,2, SoundCloud 0,1: acervo com licença primeiro);
   - mais `peso_popularidade` × log da popularidade dentro da mesma fonte. Com um item só na fonte, a popularidade é neutra (0,5).
   - Não concorrem: cobertura abaixo de `cobertura_min`, derivado (`penalidades`: remix, cover, karaokê, slowed, funk…) que o pedido não pede, e duração fora de `duracao_min_s`–`duracao_max_s`.
3. **Download e conversão:** o 1º elegível é baixado no sandbox (link direto, ou yt-dlp no SoundCloud), convertido pelo ffmpeg para o formato pedido (mp3 por padrão; ogg, wav, m4a, flac e opus) e conferido pelo ffprobe (duração ≥ 1 s). Se falhar, tenta o próximo, até `tentativas`.
4. **Resultado:**
   - `arquivo` (em `/workspace/audio/`), duração, gravação, autor, fonte, página e licença;
   - `outras_opcoes` e `procurado_em` (quantos resultados por fonte, e o erro da fonte que caiu);
   - `antes_falharam`, quando houve.
   - Sem nada baixável: `ok: false`, onde procurou e os mais perto com o motivo de terem ficado fora. O `proximo_passo` manda não inventar, tentar uma vez com outro nome e seguir a tarefa dizendo o que faltou.

Entregar ao Daniel continua sendo o `file_save` no caminho (com o portão dele).

## O que leva o cérebro até ela

- Descrição da tool: "use SEMPRE que precisar de um áudio como arquivo, inclusive no meio de uma tarefa, em vez de yt-dlp do YouTube".
- `web_search` `music` sem arquivo conferido: a `note` manda chamar `neo_audio_obter`.
- `neo_video_candidatos`: a descrição manda áudio para cá.
- **Trava do YouTube no sandbox** (`_youtube_no_sandbox` em `ai_service`):
  - `neo_bash` ou `neo_bash_background` com yt-dlp de link do YouTube (ou `ytsearch`) não roda na 1ª vez.
  - Se extrai áudio (`-x`, `--audio-format`, `bestaudio`), o aviso manda para `neo_audio_obter`. Se é vídeo, o aviso é o da máquina do Daniel.
  - A 2ª chamada igual roda.
  - `run_command` (Mac) e listagem (`--flat-playlist`) não são travados.

## Medido na VPS (01/12, sandbox de produção)

| Pedido | Saiu | Fonte | Tempo |
| --- | --- | --- | ---: |
| Marcha Real (+ Himno Nacional de España, Spanish national anthem) | MP3 1:02, US Navy Band, domínio público | Commons | 10,9 s |
| Hino Nacional Brasileiro | MP3 1:42, R.A.A.F. Central Band | Internet Archive | 11,0 s |
| Für Elise (ogg) | OGG 3:07 | Internet Archive | 11,9 s |
| Garota de Ipanema (+ The Girl from Ipanema) | MP3 4:17 | Internet Archive | 27,8 s |

Testes: `tests/test_audio_obter.py`.

## E2E numa tarefa maior (01/12, injetado pela rota do desktop)

Pedido: "Monte um áudio único com 15 segundos do hino da Espanha, do Brasil e da Argentina, nessa ordem, com 1 segundo de silêncio entre eles, e me entregue em MP3."

| Sessão | O que aconteceu | Conserto |
| --- | --- | --- |
| `3f90129b` | Entregou em 55 s, mas: (a) a Argentina era o cover da banda Tapones de Punta, que ganhou do instrumental só pelos downloads; (b) a montagem com `-c copy` juntou 48 kHz (Brasil) com 44,1 kHz, então o trecho saiu fora do tom, com erros de dts e 48,5 s | (a) `fidelidade` do título e penalidade de gravação histórica na nota (medido em 10 obras); (b) toda saída em `taxa_hz`/`canais` fixos, e o resultado avisa para reencodar ao juntar com outra origem |
| `39765b76` | Escolhas certas, mas o ffmpeg sem `-y` não sobrescreveu o `espanha.mp3` que sobrou da rodada anterior, a montagem nova não existiu, e o Neo **entregou o `hinos_selecoes.mp3` da conversa anterior** como "montado e salvo" | Trava `_arquivo_de_antes` no laço: `file_save` de arquivo modificado antes de o pedido começar (na continuação, antes de o job nascer) não roda na 1ª vez. Mais o aviso `_AVISO_FFMPEG_NAO_SOBRESCREVEU`. No corpus: 71 `file_save` em 21 dias, 64 com o caminho tocado no próprio turno |
| `c997a642` | Abriu um job com `then` e prometeu "te aviso"; o **anti-promessa pós-loop** chamou isso de mentira e forçou outra passada; o turno refez a montagem em paralelo com a continuação e saíram **dois arquivos** | O pós-loop não força quando o turno enfileirou job (`_turno_enfileirou_job`); a alegação de "pronto, pode baixar" sem `file_save` continua barrada |
| `036542f8` | **Ok.** 3 `neo_audio_obter` (US Navy Band, instrumental do Brasil, Argentina "Vocal"); a 1ª montagem bateu nas sobras, o aviso do `-y` apareceu e o Neo refez numa pasta só do pedido; 1 entrega, 47,2 s, 44,1 kHz, silêncio em 15,0–16,2 s e 31,1–32,6 s; 55 s no total | — |

## Limites

- Música comercial recente costuma não estar no Commons nem no Archive. O SoundCloud cobre parte; o que só existe no YouTube volta `ok: false` com o caminho do Mac (`run_command`, que pede aprovação).
- A nota não ouve o áudio: "instrumental" contra "cantado" só entra se estiver no título.
- `upload.wikimedia.org` dá 429 ao IP da VPS em rajada, e o `NEO_WIKIMEDIA_CONTACT` está vazio (D4). Nesse caso o download do Commons falha e o próximo candidato é tentado.
