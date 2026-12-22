# neo-desktop-tauri

O app do Neo no Mac. É o único cliente que **executa coisas na máquina**: comandos no terminal, arquivos locais, o navegador do usuário e o Claude Code. Também cuida da voz: wake word, modo live e o "notch" nativo.

## Como conversa com o resto

```mermaid
flowchart LR
    UI["React (chat, painéis)"] <-->|"comandos Tauri"| RS["Rust (Tauri 2)"]
    RS <-->|"gRPC bidirecional :50051"| CORE["neo-core"]
    RS <-->|"WebSocket /ws/devices/*"| CORE
    RS <-->|"host nativo · JSON-RPC"| EXT["neo-browser-local"]
    RS <-->|"WebSocket 127.0.0.1:17872"| MUS["neo-music-ext"]
    RS <-->|"STT · TTS na LAN"| VO["neo-voice"]
    RS --> CC["claude (CLI)"]
    RS <--> SW["Swift: notch"]
    RS <--> WK["sidecar: wake word"]
```

## Onde fica cada coisa

| Caminho | O que tem |
|---|---|
| `src/` | Interface em React: chat com streaming, planos, jobs, caderno, arquivos locais, ajustes de voz |
| `src-tauri/src/services/shell.rs`, `command_policy.rs` | Execução de comandos no Mac e a política de risco: o que roda sozinho e o que pede confirmação |
| `src-tauri/src/services/browser_local.rs` | Ponte com o navegador do usuário: snapshot da página, ações e conferência visual |
| `src-tauri/src/services/claude_cli.rs`, `claude_sessoes.rs` | Abre e acompanha sessões do Claude Code delegadas pelo core |
| `src-tauri/src/services/local_jobs.rs` | Comando lento vira tarefa local, com o resultado devolvido ao core no fim |
| `src-tauri/src/services/wake.rs`, `sidecar/wake/` | Wake word ("ei Neo") com openWakeWord, e o treino do modelo |
| `src-tauri/src/services/audio_route.rs` | Escolha de microfone e cancelamento de eco por rota de áudio |
| `src-tauri/macos/NeoNotchHost.swift` | O "notch": ilha nativa que mostra o estado do Neo e o modo live |
| `src-tauri/crates/neo-imagem/` | Marcações e recortes do print do navegador, numa crate separada para compilar otimizada em dev: de ~5 s para ~0,14 s por print Retina |

## Rodar e testar

```bash
npm install
npm start                          # compila o front e abre o tauri dev
cd src-tauri && cargo test         # 156 testes
```

O app espera o neo-core em `127.0.0.1:50051` (gRPC) e `:8000` (HTTP).

### Argus na busca local

O Neo Desktop inclui o Argus, Python `3.13.13` e ripgrep `15.2.0` como recursos. A CLI usa os componentes incluídos no app instalado.

### De onde vem o Argus

O Desktop **nunca compila o código do Argus**. Ele usa o release que o repositório do Argus publicou e promoveu a `latest` no canal local, `~/.argus/releases` (ou `$ARGUS_RELEASES_DIR`). Um trabalho em andamento no Argus só chega ao Neo depois de publicado. Cada release traz o wheel, as dependências com hash e um `manifest.json` com versão, commit e SHA-256 de cada arquivo.

Todo build do Desktop passa pelo `src-tauri/build.rs`, que roda `npm run argus:bundle` antes de copiar os recursos. Isso vale para `npm run start`, `npx tauri dev`, `tauri dev --config` com outro `beforeDevCommand`, `cargo build` e o build do instalador. O script:

1. lê o `latest.json` do canal e confere cada arquivo do release contra o manifesto;
2. termina na hora se o runtime montado em `src-tauri/argus-runtime` já for desse release;
3. se não for, monta o release novo numa pasta à parte, com Python, dependências, ripgrep e os extratores de PDF;
4. faz uma busca de verdade numa pasta temporária com o runtime novo;
5. só então troca o runtime antigo pelo novo.

Se o release novo falhar na montagem ou na busca, ou se o canal estiver ilegível, o runtime anterior continua e o build mostra um aviso `Argus: …`. O build só para quando não existe runtime nenhum para usar. Para compilar sem o Argus, use `NEO_ARGUS_OPCIONAL=1`. Nesse caso a busca por conteúdo fica indisponível.

O Desktop troca de versão no próximo build depois de um release ser promovido, porque o `build.rs` observa o `latest.json`. Um Desktop já aberto continua com o runtime que montou.

### Atualizar o Argus no Neo

No repositório do Argus, com tudo commitado:

```sh
uv run --no-project --python 3.13.13 python tools/local_release.py publish   # publica e promove a latest
uv run --no-project --python 3.13.13 python tools/local_release.py list      # * marca a latest
```

Depois, reinicie o Desktop, ou deixe o `tauri dev` recompilar. O build mostra `Staged Argus <versão> (<commit>)` quando troca de versão. O procedimento completo, as recusas do `publish` e o rollback estão em `docs/operations/release.md` do Argus.

- **Voltar a uma versão anterior:** `tools/local_release.py promote <versão>` no Argus.
- **Testar um release sem promovê-lo:** `NEO_ARGUS_RELEASE=<versão> npm run start` no Neo.

Para montar o runtime são necessários o uv `0.11.16` e o acesso ao download do ripgrep, que tem hash fixado. Em builders sem esse acesso, `NEO_ARGUS_RG_ARCHIVE` aceita o arquivo oficial da plataforma. Use um builder nativo para a arquitetura de destino.

No macOS, a busca local usa por padrão a Área de Trabalho, `~/Documents` e `~/Downloads`. A busca em `~/Documents` pula `projects` para evitar que os repositórios consumam o limite de varredura. Para buscar dentro de `projects`, indique a pasta no pedido. Para substituir o escopo padrão por raízes específicas, use `~/Library/Application Support/com.neo.desktop/argus-roots.toml`.

```toml
[[roots]]
id = "docs"
path = "/Users/usuario/Documents/pasta-aprovada"
deny = ["private"]
```

Use caminhos absolutos canônicos em subpastas da home. Uma busca com `pasta` exige a raiz exata cadastrada. Uma busca sem `pasta` usa os IDs cadastrados. `deny` contém caminhos literais relativos à raiz.

`enabled = false` seleciona a busca básica por nome, tipo e data nas raízes cadastradas. Pastas e bundles de apps são encontrados pela busca básica. O indicador **Argus**, com uma lupa, acompanha o uso da CLI no chat e em **Agentes e canais**.

Para comparar conteúdo com caixa e acentos exatos, use `conteudo_exato = true`. O Argus inclui PDF com camada de texto e DOCX nessa rota. O PDFKit acompanha o app com extratores individual e em lote. Para PDF e Word, os resultados incluem a página ou o parágrafo do trecho verificado. A busca exata do tipo `documento` explicita os formatos pesquisados. Na busca de PDF por valor, o Argus extrai o texto para localizar candidatos e o Desktop confere a quantia e as pistas no mesmo arquivo. Buscas por assunto e conteúdo documental tolerante usam a busca direta nas pastas autorizadas e sondam nomes relevantes em paralelo. A busca por valor em outros formatos usa a rota direta. [Plano e evidências](../neo-core/docs/argus-busca-local-plan.md)

```bash
npm run argus:bundle
cd src-tauri && cargo test --lib 'busca_arquivos::argus::tests' -- --include-ignored
```
