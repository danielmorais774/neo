# Plano — Playlist autônoma na extensão (neo-music-ext) + chip flutuante

> Status: **F0–F3 EM PROD (2026-11-23; commit em 24/11 na branch `playlist-ext`;
> extensão v1.5.0 — recarga manual no Edge)** · Autor: Claude + Daniel
>
> Falta: o E2E pelo chat.
>
> **F2/F3 como saíram** (depois da session-21a04c95, em que o Neo ainda usou a
> fila do Postgres: remontou a fila à mão, armou a vigia num vídeo e tocou outro,
> e um "próxima" pulou o vídeo que o usuário estava vendo):
> - Tool `playlist_youtube` (client-side, mesmo trilho do `player_noticias`):
>   ações `tocar · adicionar · proxima · anterior · pausar · continuar · faixa ·
>   tirar · mover · repetir · limpar · estado`. O modelo dá a ação e o NOME; a
>   lista sai do cadastro em `core/skills/music/playlist_ext.py`: link da música →
>   link da `fila` antiga pelo título → busca no YouTube (teto
>   `[musica].playlist_buscas_max`), e o link achado fica gravado na música. Com
>   uma playlist salva só, "a minha playlist" é ela. Falha de montagem volta ao
>   cérebro sem ida ao desktop.
> - Gating: só vai à mesa se o desktop anunciar em `client_tools` (ele anuncia
>   com a extensão conectada); a skill `playlists` a destrava (`tools:`) e
>   `_mesa_da_playlist` a põe na mesa sozinha quando o snapshot de abas traz uma
>   playlist (o "próxima" do turno seguinte). Prefixo `playlist_` é do cérebro (o
>   classificador não roteia para ela).
> - `tocar` encerra as inscrições de música da fila antiga: inscrição armada faz
>   o "pausa" seguinte sair com `observar`, e a vigia da fila PARAVA a playlist.
> - Desktop: `ext_bridge.send_playlist` repassa o pedido montado e devolve o
>   `result` inteiro; `ai_agent.rs` executa a tool. Sem lógica de playlist no Rust.
> - Extensão: "próxima/anterior" com playlist tocando vão SEMPRE para ela, mesmo
>   com o `tabId` apontando outra guia; o popup não mostra mais a lista (só "Ir
>   para a guia") — a lista é do chip.
> - Ensaio só-leitura contra o cadastro real: "Mix do YouTube" = 15 de 21 músicas
>   com vídeo pela fila antiga; as 6 restantes vão para a busca no 1º `tocar`.
> - **Links mortos (session-d4d4b105, "Lie to Me" = "Este vídeo não está mais
>   disponível").** Dois consertos:
>   - extensão: vídeo REMOVIDO não mostra `.ytp-error`; a página inteira de erro
>     põe `player-unavailable` no `ytd-watch-flexy` (medido no Chrome). A vigia
>     olha os dois e pula se durar 1,5 s sem `<video>` — no Chrome real, 7,4 s
>     até a próxima (antes, 90 s da rede de segurança);
>   - core: todo link é conferido antes de ir (`videos.list`, 1 unidade a cada 50;
>     removido/privado/bloqueado em `[musica].regiao` = morto) e tem de SER a
>     música (título no título do vídeo, artista no título ou canal). Morto ou
>     errado → busca, que agora pega o primeiro dos 5 resultados que bate (o 1º
>     resultado já foi um anime); o link novo sobrescreve o do cadastro. Na
>     "Mix do YouTube" real, 12 dos 21 links eram de vídeos que não existem mais.
> - **E2E session-292b3d0b** (tocar → "qual tá tocando?" → próxima → pausa): os
>   quatro pela tool, respostas a partir do estado real ("faixa 5 de 20"). 12 links
>   mortos trocados. Três sobras, consertadas depois:
>   - uma "reserva" usava o vídeo vivo que NÃO era a música quando a busca não
>     achava: "Still Worth Fighting For" foi um anime de 3 h. Saiu — não é a
>     música, não entra (e o Neo diz quais ficaram de fora);
>   - o `search.list` devolve títulos com entidades HTML (`It&#39;s`): "It's Not
>     Over" não batia com nenhum dos 5 resultados certos. `html.unescape` na
>     busca (de quebra some o `&quot;` das respostas de música avulsa);
>   - o chip piscava a cada faixa (~1,5 s sem chip na página nova). Com playlist,
>     o `chip.js` fica registrado em `document_start` (`registerContentScripts`)
>     e monta com a primeira pintura: 0 ms medido no Chrome. Sobra só a troca de
>     página do próprio navegador (tirar isso exigiria navegar por dentro do SPA
>     do YouTube).
>
> **Decisões da implementação** (as perguntas do §6 seguiram a recomendação):
> chip só na guia da playlist; fim da lista PARA; sem embaralhar na v1; navegador
> reiniciado = playlist parada, sem guia; a fila do Postgres continua até o E2E.
> E os desvios do texto abaixo:
> - `estado` é `ativa · parada · solta`. "Pausada" não é estado da playlist: é do
>   player, e o chip lê do `<video>` ao vivo.
> - Posições são **1-based** (`posicao`, `comecarEm`, `para`, `onde`); `indice`
>   (0-based), `item` (id) e `videoId` também valem.
> - A vigia da playlist é a MESMA da fila em modo `local` (fim na trava, tela de
>   erro, sem autonav, sem batida), com código `pl:<n>`. Cada dono só desarma a
>   vigia dele — o `unwatch` que o desktop manda a cada "pausa" matava a dela.
> - Outro dono tocando (fila do neo-core, "toca X" em outra guia) faz a playlist
>   PARAR E PAUSAR, não só soltar: senão tocavam duas músicas.
> - O chip é sempre escuro (como o painel do neo-browser-local); o popup ganhou a
>   seção "Playlist do Neo" só de leitura + "Testar playlist".
> - Teste: `neo-music-ext/scripts/testar-playlist.mjs` (98 checagens; as mutações
>   "sem separação de donos", "sem fim na trava", "navegação antes de gravar" e
>   "plPlayer com fallback" derrubam o teste). Os dublês de `testar-vigia` e
>   `testar-aba-da-fila` ganharam `chrome.storage` (quebravam desde a v1.3.0).
>
> Pedido: a extensão ganha um **controlador de playlist autônomo** para a(s) aba(s)
> do YouTube que o Neo abriu, com um **chip flutuante** na página (como o painel
> do neo-browser-local) que lista a playlist e mostra o tempo do vídeo ao vivo.
> **Sem LLM e sem ida ao servidor** para decidir nada: terminou a música, a
> extensão toca a próxima. O Neo só chama **métodos** (tocar, pausar, adicionar,
> remover, limpar…) e quem executa tudo é a extensão, no site.

---

## 1. Como é hoje (e por que muda)

| peça | onde mora | problema |
|---|---|---|
| a fila | tabela `fila` (Postgres, skill `playlists`) | cada faixa depende do neo-core estar de pé |
| "terminou, toca a próxima" | vigia na página → WS → `ext_bridge.rs` → HTTP `/api/v1/eventos/midia` → runner `proxima_da_fila` → desktop → WS → extensão | 4 saltos por faixa; Neo fechado = fila morre; falha de rede = vigia pausa e **ninguém emenda** |
| estado visível ao usuário | nenhum (só o Neo sabe a fila) | quem ouve não vê o que vem a seguir nem o tempo |

O que já existe e **fica** (README da extensão, "A vigia de fila"): a vigia na
página que pausa a ~0,9 s do fim e recua o playhead (trava de autoplay), o
`abaDaFila` (a fila toca numa guia só), o relógio `timeupdate` (não é
estrangulado em aba de fundo) e o desarme ao trocar de vídeo.

O que **muda**: a decisão "e agora?" sai do neo-core e vai para a extensão.

> Regra da casa: *decisão em código, não no LLM* — aqui nem o servidor decide.

---

## 2. Arquitetura

```
 Neo (core) ──método──▶ desktop (ext_bridge.rs, só repassa) ──WS──▶ background.js
                                                                      │  motor + estado
                                                                      │  (chrome.storage.local)
                       ┌───────── mensagens runtime ──────────────────┤
                       ▼                                              ▼
              vigia (página, já existe)                       chip (página, NOVO)
              pausa no fim, avisa 'terminando/terminou'        lista + tempo ao vivo + botões
```

Três responsabilidades, cada uma onde o MV3 aguenta:

1. **Estado da playlist** → `chrome.storage.local` (chave `neoPlaylist`). O
   service worker é descartável; o estado não pode morar em variável.
2. **Motor** (decide a próxima, navega a aba) → `background.js`. É acordado pela
   própria mensagem da vigia (`faixa_terminou`), então não precisa de timer nem
   de `chrome.alarms`.
3. **Relógio e UI** → página. O tempo vem do `<video>` (`timeupdate`) direto no
   chip, **sem mensagem a cada segundo**. O background só é acionado em
   transições (começou, terminou, comando do usuário no chip).

### 2.1 Modelo de dados (`neoPlaylist`)

```jsonc
{
  "id": "pl_k3x9",              // identifica a playlist (o Neo cita nos métodos)
  "nome": "Churrasco",          // opcional, vem do cadastro `playlists`
  "tabId": 123,                 // aba controlada (aprendida, como `abaDaFila`)
  "estado": "tocando",          // tocando | pausada | parada | solta
  "pos": 2,                     // índice da faixa atual
  "repetir": "nao",             // nao | tudo | uma   (v1: nao e tudo)
  "itens": [
    { "id": "i_a1", "videoId": "dQw4w9WgXcQ", "titulo": "…", "canal": "…",
      "dur": 213,               // segundos; vazio até a faixa tocar uma vez
      "estado": "tocada",       // pendente | tocando | tocada | pulada | erro
      "erro": null }
  ],
  "criadaEm": 1763900000000
}
```

Teto de 200 itens (cabe folgado no `storage.local`). Só `videoId` é obrigatório;
o motor aceita link e normaliza (mesmo parser do `idsFromUrl`).

**Uma playlist ativa por navegador** na v1. Carregar outra substitui (o Neo diz
`modo: "substituir" | "acrescentar"`).

### 2.2 O motor (background)

Máquina de estados pequena, uma função `avancar(motivo)`:

| gatilho | ação |
|---|---|
| `faixa_terminando` (−6 s) | pré-resolve a próxima (e marca `dur` da atual) |
| `faixa_terminou` | atual → `tocada`; vai para `pos+1`; **navega a aba** (`chrome.tabs.update`) e arma a vigia na nova faixa |
| fim da lista | `repetir=tudo` → volta ao 0; senão `estado=parada` e a vigia **solta** (mesma regra do `unwatch`: não devolve o fim ao autoplay) |
| faixa com erro (indisponível, restrita, sem `<video>` com duração em 15 s) | `erro` + pula; 3 erros seguidos → `parada` (não vira loop de falha) |
| usuário navega a aba para outro vídeo | `estado=solta` — **não briga** com o player (decisão que já vale hoje); o chip mostra "solta · retomar" |
| aba fechada | `parada`; a lista fica guardada; `play` abre aba nova |
| comercial | já ignorado pela vigia (duração do anúncio ≠ da faixa) |
| transmissão ao vivo (`duration=Infinity`) | sem fim: avança só por comando |

A **trava de autoplay** continua sendo da vigia (pausa +0,9 s, recua o playhead).
A mudança é só quem consome o aviso: hoje vai para o WS; passa a ter um modo
**local** — `startWatch(tabId, videoId, codigo, { local: true })`. No modo local
`receberDaVigia` entrega ao motor em vez de `enviarMediaEvent`. O caminho antigo
(fila no Postgres) continua funcionando enquanto a flag estiver desligada.

### 2.3 O chip (conteúdo injetado)

**Injeção só na aba controlada** (programática, `chrome.scripting`, igual à
vigia): o vídeo comum do usuário em outra guia nunca ganha chip. Reinjetado a cada
navegação completa por `tabs.onUpdated`; sobrevive a navegação SPA do YouTube.
Sem `content_scripts` novo no manifest (o README continua verdadeiro: "só a ponte"
fora de playlist).

Arquivo novo `neo-music-ext/chip.js` (+ CSS dentro, em shadow DOM **closed**, como
o `content-overlay.js` do neo-browser-local — host com id próprio, `all:initial`,
`pointer-events:none` no host e só o chip captura clique).

**Recolhido** (pílula, ~280 px):
`♪  Nome da faixa  01:12 / 03:33  ⏸  ⏭`

**Aberto** (lista rolável, máx. ~60% da altura):

```
♪ Churrasco · 3/12                     – ✕
 ✓ 1  Faixa tocada                    3:21
 ▶ 2  Faixa atual   ▓▓▓▓▓░░░░░  01:12 / 03:33
   3  Próxima                          --:--
   4  Outra                            4:02
   5  Indisponível            ⚠ pulada
 ─────────────────────────────────────────
 ⏮  ⏸/▶  ⏭   🔀?  ⟳   [limpar]
```

- **Tempo ao vivo**: `timeupdate` do `<video>` (~4×/s) → só atualiza o texto e a
  barra da faixa atual (1 nó). Nada de chamar o worker.
- Linhas não tocadas mostram `--:--` até a primeira reprodução gravar `dur`.
- **Clicar numa linha** toca; **✕ na linha** remove; **limpar** pede confirmação
  inline (dois cliques). Só evento `isTrusted` age (página não clica por nós —
  mesma regra do PARE do neo-browser-local).
- Arrastar o chip; posição e recolhido/aberto em `localStorage` do **chip**
  (por viewer, não é estado de verdade). Canto padrão: **inferior esquerdo**
  (o painel do neo-browser-local ocupa a lateral direita; não competem).
- Tema escuro/claro pelo `prefers-color-scheme`; acompanha o modo teatro do
  YouTube (z-index alto, sem empurrar layout: `position:fixed`).
- Chip e popup leem do mesmo `storage.onChanged`: o popup ganha uma seção
  "Playlist" só de leitura (v1) — barato e dá visão sem a aba aberta.

### 2.4 Protocolo (WS, JSON)

Desktop → Extensão (novo tipo, ao lado de `command`/`watch`):

```jsonc
{"type":"playlist","id":"<uuid>","op":"load","modo":"substituir",
 "nome":"Churrasco","itens":[{"url":"https://youtu.be/…","titulo":"…"}],
 "comecarEm":0,"tocar":true,"tabId":123,"novaAba":false}
```

| `op` | efeito |
|---|---|
| `load` | cria/substitui/acrescenta; `tocar:false` só monta a lista |
| `add` | `itens` + `onde`: `fim` (padrão) · `proxima` · índice |
| `remove` | por `item` (id) ou `indice`; se for a atual, avança |
| `clear` | esvazia; a faixa atual **termina** (não corta no meio) a menos que `parar:true` |
| `play` | `item`/`indice` — toca esta; sem argumento = retoma |
| `pause` / `resume` | player da aba (reusa `controlYoutube`) |
| `next` / `previous` | previous volta ao início se passou de 3 s |
| `move` | `item` + `para` (índice) |
| `repeat` | `nao` · `tudo` · `uma` |
| `status` | só devolve o estado |

Resposta: o `result` de sempre, **com o resumo do estado**
(`playlist:{id,estado,pos,total,atual:{titulo,t,dur},proximas:[…3]}`), conferido
como os demais controles (a extensão só diz sucesso se o estado mudou).

Extensão → Desktop: o snapshot `tabs` ganha, na aba controlada, o campo
`playlist` (o mesmo resumo). Assim `media_context.browser_tabs` já carrega "o que
está tocando e o que vem a seguir" **sem pergunta extra** — o Neo responde "o que
tá tocando?" lendo o contexto. Não há `media_event` novo: o servidor deixa de
precisar saber de fim de faixa.

### 2.5 Lado do neo-core / desktop

- `ext_bridge.rs`: repassa `playlist` (`send_command` já é genérico; só ganha o
  tipo de mensagem e propaga o resumo `playlist` do snapshot). **Sem lógica.**
- neo-core: **uma** tool nova `playlist_controle(op, …)` que vira a mensagem
  acima — actuação de música, mesmo caminho do `play`. Os mesmos números de
  teto/timeout vão para `config/neo.toml` (regra de constantes).
- Skill `playlists`: ganha a seção "tocar uma playlist" — `data_list` das
  `musicas` ordenadas → `playlist_controle(op="load", itens=[…])`. O cadastro
  `fila` + runner `proxima_da_fila` ficam **atrás da flag**
  `NEO_MUSIC_PLAYLIST_EXT` (desligada = caminho antigo; ligada = o novo). Depois
  do E2E e uma semana de uso, `fila`/runner entram em remoção (outro plano).

---

## 3. Fases

| fase | entrega | verificação |
|---|---|---|
| **F0** estado + motor local | `neoPlaylist`, `avancar()`, vigia em modo `local`, erros/saltos, `abaDaFila` | `scripts/testar-playlist.mjs` (VM, como `testar-vigia.mjs`): fim→próxima, última, erro×3, aba trocada, reinício do worker no meio |
| **F1** chip | `chip.js`, injeção só na aba controlada, tempo ao vivo, lista, botões (trusted) | print/headless (como `snapshot-lab`) + teste manual: aba de fundo, modo teatro, navegação SPA, recarregar a aba |
| **F2** protocolo | `type:"playlist"` + resposta com resumo + `playlist` no snapshot; `ext_bridge.rs` repassa; popup read-only | testes Rust do `ext_bridge` (estilo `result_do_play_carrega_a_aba_usada`) + console do worker |
| **F3** neo-core | tool `playlist_controle`, skill `playlists`, flag, constantes no `neo.toml` | pytest da tool + **E2E real** (roteiro §5) |
| **F4** robustez | live, restrito por idade, vídeo removido, 2 janelas, navegador reiniciado, Neo Desktop fechado no meio | cada caso do §4 com evidência |
| **F5** (opcional) | expandir `list=PL…` do YouTube em itens; comandos pela **superfície do core** (sem desktop) | decidir depois do F3 |

Entregáveis de código: `neo-music-ext/{background.js,chip.js,popup.*,manifest.json}`
(versão **1.5.0**; permissões **não mudam** — `scripting`, `tabs`, `storage` e
host do YouTube já cobrem), README da extensão (nova seção), `ext_bridge.rs`,
neo-core (tool + skill + flag).

---

## 4. Riscos e decisões que já tomei

- **Worker morre no meio**: estado em `storage.local`; o aviso da vigia acorda o
  worker; o motor sempre relê o estado antes de agir (idempotente por `item.id` +
  `videoId` — um `faixa_terminou` repetido não pula duas faixas).
- **Navegar a aba mata o content script**: reinstala vigia e chip no
  `tabs.onUpdated` (`status:"complete"`), como `manterVigia` já faz.
- **Pausar não segura o player** (medido em 2026-09-08): a regra "pausa + recua
  playhead" da vigia é mantida intacta; o motor **só navega depois** do aviso de
  fim.
- **Brigar com o usuário**: se ele mexer na aba, a playlist **solta**; nunca
  retoma sozinha. Retomar é botão do chip ou `play` do Neo.
- **Vídeo do usuário em outra guia**: nunca recebe vigia nem chip.
- **Segurança**: o chip só aceita clique `isTrusted`; o estado é escrito só pelo
  background (o canal da página não grava na playlist); título/canal vêm de dado
  da web → só `textContent`, nunca `innerHTML`. A ponte continua exigindo token.
- **Duração desconhecida** das faixas ainda não tocadas: aceito (`--:--`). Buscar
  duração antecipada exigiria carregar cada vídeo — fora de escopo.
- **Spotify**: fora. A playlist é YouTube / YouTube Music (a extensão só tem
  permissão de host no YouTube).

---

## 5. Roteiro de teste (E2E, F3)

Prompt para colar no Neo (precisa de ≥ 3 músicas salvas numa playlist):

> `toca a playlist Churrasco no youtube`

Depois, nesta ordem, conferindo no chip: (1) lista aparece com a 1ª tocando e o
tempo andando; (2) `adiciona <música> no fim da playlist`; (3) `tira a segunda`;
(4) pule para os últimos 15 s da 1ª e **sem falar nada** a 2ª tem que começar
(feche o Neo Desktop antes, para provar a autonomia); (5) `pausa` e `limpa a
playlist`. Mandar o **id da sessão** do chat.

---

## 6. Perguntas abertas

1. **Chip só na aba controlada** (recomendado) ou em toda aba do YouTube que tiver
   playlist ativa?
2. **Fim da lista**: parar (recomendado) ou repetir por padrão?
3. **Embaralhar** entra na v1 ou fica para depois? (o plano deixa `repeat`,
   adia `shuffle`)
4. A playlist **sobrevive ao reiniciar o navegador** (fica `parada` esperando um
   `play`) — ou prefere que morra junto?
5. Posso **aposentar** a fila do Postgres + runner depois do E2E, ou mantém os
   dois caminhos por mais tempo?
