// Neo Music Bridge — MV3 service worker.
//
// Bridges the browser to the Neo Desktop app over a local WebSocket
// (ws://127.0.0.1:17872):
//   • reports open music tabs (YouTube/Spotify) → Neo reuses an existing tab
//     instead of opening a new one (fed to the core as media_context.browser_tabs);
//   • executes "play" commands from Neo (focus the tab + navigate to the videoId);
//   • enquanto o Neo toca uma FILA, instala um vigia DENTRO da aba que pausa a
//     faixa antes do fim (a trava de autoplay) e reporta o andamento dela.
//
// MV3 service workers are ephemeral. A chrome.alarms keepalive + reconnect-on-close
// keeps the bridge effectively persistent — e é por isso que o vigia de fila mora
// na página, não aqui (ver "Vigia de fila" abaixo). No own AI loop; o único script
// injetado é o vigia, e só enquanto uma fila está tocando.

const WS_BASE = "ws://127.0.0.1:17872";
// Compatibilidade: o popup ainda mostra a URL base.
const WS_URL = WS_BASE;
const RECONNECT_MIN_MS = 1000;
const RECONNECT_MAX_MS = 15000;
const REPORT_DEBOUNCE_MS = 400;

let ws = null;
let reconnectDelay = RECONNECT_MIN_MS;
let reportTimer = null;

// ── Credencial da ponte ──────────────────────────────────────────────────────
//
// A ponte do Neo Desktop passou a exigir `?token=` no handshake. Não é cerimônia:
// loopback não é fronteira de confiança — qualquer processo da máquina alcança a
// porta, e uma PÁGINA WEB consegue abrir WebSocket para 127.0.0.1. Como a ponte
// guarda uma conexão só, a conexão hostil DESLOCAVA esta extensão, passava a
// receber os comandos do Neo e a mandar títulos de aba (que entram no prompt dele).
//
// O token sai da aba Dispositivos do Neo Desktop e é colado no popup uma vez.
// `chrome.storage.local` porque o service worker MV3 é efêmero: variável em
// memória não sobrevive ao reciclo, e pedir o token de novo a cada reciclo seria
// insuportável.
let extToken = null;

async function carregarToken() {
  try {
    const { neoExtToken } = await chrome.storage.local.get("neoExtToken");
    extToken = typeof neoExtToken === "string" && neoExtToken ? neoExtToken : null;
  } catch {
    extToken = null;
  }
  return extToken;
}

// Motivo da última recusa, para o popup poder dizer o que fazer. O WebSocket do
// navegador NÃO expõe o status HTTP de um handshake recusado (vira só um close
// 1006), então isto é inferência honesta, não leitura do servidor.
let ultimoMotivo = null;


function isMusicUrl(url) {
  return (
    /:\/\/([^/]*\.)?youtube\.com\//.test(url) ||
    /:\/\/open\.spotify\.com\//.test(url)
  );
}

function siteOf(url) {
  if (/youtube\.com/.test(url)) return "youtube";
  if (/open\.spotify\.com/.test(url)) return "spotify";
  return "";
}

// Que TIPO de página do YouTube é esta, lido só da URL — de graça e confiável
// mesmo quando a injeção falha (aba descarregada, ainda carregando, bloqueada).
// É isto que separa "aba do YouTube" de "aba do YouTube com vídeo": a home
// (`youtube.com/`) é uma aba do YouTube que não tem vídeo nenhum pra controlar,
// e antes ela entrava no snapshot indistinguível de uma aba tocando.
function youtubeKind(url) {
  let u;
  try {
    u = new URL(url);
  } catch {
    return "other";
  }
  const path = u.pathname;
  if (/(^|\.)music\.youtube\.com$/.test(u.hostname)) {
    return path === "/" ? "music_home" : "music";
  }
  if (path === "/watch") return "watch";
  if (path === "/" || path === "") return "home";
  if (path.startsWith("/shorts/")) return "shorts";
  if (path.startsWith("/results")) return "search";
  if (path.startsWith("/playlist")) return "playlist";
  if (path.startsWith("/feed")) return "feed";
  if (path.startsWith("/channel/") || path.startsWith("/@") || path.startsWith("/c/")) {
    return "channel";
  }
  if (path.startsWith("/embed/")) return "embed";
  return "other";
}

function idsFromUrl(url) {
  try {
    const u = new URL(url);
    const shorts = u.pathname.startsWith("/shorts/")
      ? u.pathname.slice("/shorts/".length).split("/")[0]
      : "";
    return {
      videoId: u.searchParams.get("v") || shorts || "",
      listId: u.searchParams.get("list") || "",
    };
  } catch {
    return { videoId: "", listId: "" };
  }
}

// A URL CANÔNICA do vídeo — o link que se manda pra alguém. A URL da aba serve
// pra reusar a aba, não pra citar: ela vem com `list=`, `index=`, `t=`, `pp=` e,
// nos Shorts, num formato (`/shorts/<id>`) que não é o que se cola num chat.
// Vem da URL, não da sonda, de propósito: assim a aba descartada, a que ainda
// carrega e a que recusou a injeção também têm link.
function watchUrl(url) {
  const { videoId } = idsFromUrl(url);
  if (!videoId) return "";
  let host = "www.youtube.com";
  try {
    if (/(^|\.)music\.youtube\.com$/.test(new URL(url).hostname)) {
      host = "music.youtube.com";
    }
  } catch {
    /* URL impossível de parsear — vale o host padrão */
  }
  return "https://" + host + "/watch?v=" + encodeURIComponent(videoId);
}

// ── a sonda ────────────────────────────────────────────────────────────────
//
// Roda DENTRO da página do YouTube. Precisa ser autocontida (o executeScript
// serializa a função) e não pode lançar: qualquer erro aqui viraria uma aba
// ausente do snapshot, que é pior que uma aba sem detalhe.
//
// Injetada no mundo MAIN porque três das melhores fontes só existem lá:
// `ytInitialPlayerResponse` (a categoria que o próprio YouTube atribuiu ao
// vídeo), `navigator.mediaSession.metadata` (faixa/artista/álbum já
// normalizados pelo player) e o `<video>` com o estado real de play/pause. O
// mundo ISOLATED enxerga o DOM mas não os globais da página — dá pra cair nele,
// e aí sobram só os sinais de microdata.
function probeYoutube() {
  const out = {
    probe: "ok",
    hasMedia: false,
    paused: null,
    ended: false,
    adShowing: false,
    currentTime: null,
    duration: null,
    volume: null,
    playbackRate: null,
    pageMuted: null,
    contentType: "unknown",
    contentTypeSource: "",
    track: "",
    artist: "",
    album: "",
    channel: "",
    live: false,
  };
  try {
    // ── player ──
    // O <video> da home também existe (as prévias mudas do feed), então quem
    // decide se há mídia de verdade é a DURAÇÃO, não a presença do elemento.
    const vids = Array.from(document.querySelectorAll("video"));
    const v =
      vids.find((x) => x.duration > 0 && !x.paused) ||
      vids.find((x) => x.duration > 0) ||
      null;
    if (v) {
      out.hasMedia = true;
      out.paused = !!v.paused;
      out.ended = !!v.ended;
      out.currentTime = Math.round((v.currentTime || 0) * 10) / 10;
      out.duration = Number.isFinite(v.duration)
        ? Math.round(v.duration * 10) / 10
        : null;
      out.live = !Number.isFinite(v.duration) || v.duration === Infinity;
      out.volume = Math.round((v.volume ?? 0) * 100) / 100;
      out.pageMuted = !!v.muted;
      out.playbackRate = v.playbackRate ?? null;
    }
    // Anúncio: o player ganha `.ad-showing`. Sem isto, "está tocando" pode ser
    // o comercial, e o título/duração seriam os do anúncio, não os da música.
    const player = document.querySelector("#movie_player");
    out.adShowing = !!(player && player.classList.contains("ad-showing"));

    // ── faixa/artista ──
    // O próprio player já normaliza isso para o SO (é o que aparece no centro
    // de mídia do macOS/Windows); aproveitar é melhor que raspar o DOM.
    try {
      const md = navigator.mediaSession && navigator.mediaSession.metadata;
      if (md) {
        out.track = md.title || "";
        out.artist = md.artist || "";
        out.album = md.album || "";
      }
    } catch {
      /* mediaSession indisponível neste mundo/aba */
    }

    // ── canal ──
    // QUEM publicou. `videoDetails.author` é a resposta do próprio player e é a
    // única que continua certa depois da navegação por SPA; as demais existem
    // para o mundo ISOLATED (sem os globais da página), em ordem de confiança.
    // Não é a mesma coisa que `artist`: em vídeo comum o mediaSession não
    // publica artista nenhum, e em música o artista pode não ser o canal.
    try {
      const ipr = typeof window !== "undefined" ? window.ytInitialPlayerResponse : null;
      const det = ipr && ipr.videoDetails;
      const micro =
        ipr && ipr.microformat && ipr.microformat.playerMicroformatRenderer;
      const doDom = (sel, attr) => {
        const el = document.querySelector(sel);
        if (!el) return "";
        const txt = attr ? el.getAttribute(attr) : el.textContent;
        return (txt || "").trim();
      };
      out.channel = String(
        (det && det.author) ||
          (micro && micro.ownerChannelName) ||
          // Microdata do `<span itemprop="author">` — sobrevive ao ISOLATED.
          doDom('span[itemprop="author"] link[itemprop="name"]', "content") ||
          doDom('link[itemprop="name"]', "content") ||
          doDom("#owner #channel-name a") ||
          doDom("ytd-channel-name a") ||
          doDom(".ytp-title-channel-name") ||
          ""
      ).trim();
    } catch {
      /* mundo ISOLATED, DOM ainda não montado, ou página sem dono (home/feed) */
    }

    // ── música ou vídeo comum ──
    // Em ordem de confiança. O YouTube SABE a resposta: ele carimba uma
    // `category` no microformat de cada vídeo ("Music"/"Música"), que é a mesma
    // coisa mostrada como categoria na página.
    const host = location.hostname;
    if (/(^|\.)music\.youtube\.com$/.test(host)) {
      out.contentType = "music";
      out.contentTypeSource = "music.youtube.com";
    }
    if (out.contentType === "unknown") {
      try {
        const cat =
          window.ytInitialPlayerResponse &&
          window.ytInitialPlayerResponse.microformat &&
          window.ytInitialPlayerResponse.microformat.playerMicroformatRenderer &&
          window.ytInitialPlayerResponse.microformat.playerMicroformatRenderer
            .category;
        if (cat) {
          out.contentType = /^(music|música|musica)$/i.test(cat)
            ? "music"
            : "video";
          out.contentTypeSource = "microformat-category:" + cat;
        }
      } catch {
        /* mundo ISOLATED, ou o global ainda não existe */
      }
    }
    if (out.contentType === "unknown") {
      // Microdata do DOM — sobrevive ao mundo ISOLATED.
      const genre = document.querySelector('meta[itemprop="genre"]');
      const g = genre && genre.getAttribute("content");
      if (g) {
        out.contentType = /^(music|música|musica)$/i.test(g) ? "music" : "video";
        out.contentTypeSource = "meta-genre:" + g;
      }
    }
    if (out.contentType === "unknown") {
      // O painel "Música" que o YouTube abre sob a descrição de conteúdo
      // licenciado (faixa, artista, álbum). Só existe em vídeo musical.
      const sec = document.querySelector(
        "ytd-video-description-music-section-renderer, ytd-metadata-row-container-renderer ytd-metadata-row-renderer"
      );
      if (sec && /m[úu]sica|music/i.test(sec.textContent || "")) {
        out.contentType = "music";
        out.contentTypeSource = "description-music-section";
      }
    }
    if (out.contentType === "unknown" && out.hasMedia) {
      // Mix/rádio (`list=RD…`) é a fila automática de música do YouTube.
      const list = new URLSearchParams(location.search).get("list") || "";
      if (/^RD/.test(list)) {
        out.contentType = "music";
        out.contentTypeSource = "radio-mix";
      }
    }
  } catch (e) {
    out.probe = "error";
  }
  return out;
}

// Injeta a sonda numa aba. MAIN primeiro (onde estão os globais do YouTube),
// ISOLATED como rede de segurança — em navegador que não aceita `world`, a
// chamada rejeita inteira e sem o fallback a aba perderia TODO o detalhe.
async function probeTab(tabId) {
  for (const world of ["MAIN", "ISOLATED"]) {
    try {
      const res = await chrome.scripting.executeScript({
        target: { tabId },
        func: probeYoutube,
        world,
      });
      const r = res && res[0] && res[0].result;
      if (r) return { ...r, probeWorld: world };
    } catch (e) {
      if (world === "ISOLATED") {
        return { probe: "denied", probeError: e && e.message ? e.message : String(e) };
      }
    }
  }
  return { probe: "denied" };
}

// Quantas abas de mídia vale sondar num relatório. O snapshot sai a cada evento
// de aba (debounced) e a cada keepalive; sem teto, uma janela com 40 abas do
// YouTube pagaria 40 injeções por ciclo.
const MAX_PROBED_TABS = 12;

async function collectTabs() {
  const tabs = await chrome.tabs.query({});
  const alvos = tabs.filter((t) => t.url && isMusicUrl(t.url));
  // Quem tem som, quem está em foco e as páginas de vídeo primeiro: se o teto
  // cortar, corta o que menos importa.
  const ordem = alvos
    .map((t) => ({
      t,
      peso:
        (t.audible ? 8 : 0) +
        (t.active ? 4 : 0) +
        (youtubeKind(t.url) === "watch" || youtubeKind(t.url) === "music" ? 2 : 0),
    }))
    .sort((a, b) => b.peso - a.peso)
    .map((x) => x.t);

  const out = [];
  let sondadas = 0;
  for (const t of ordem) {
    const site = siteOf(t.url);
    const kind = site === "youtube" ? youtubeKind(t.url) : "";
    const { videoId, listId } = idsFromUrl(t.url);
    const base = {
      site,
      tabId: t.id,
      url: t.url,
      title: t.title || "",
      // Compatibilidade: `playing` sempre existiu e significava "a aba emite
      // som". Continua valendo como piso — a sonda refina abaixo, porque um
      // vídeo tocando MUDO não é audível e mesmo assim está tocando.
      playing: !!t.audible,
      audible: !!t.audible,
      muted: !!(t.mutedInfo && t.mutedInfo.muted),
      active: !!t.active,
      windowId: t.windowId ?? null,
      discarded: !!t.discarded,
      status: t.status || "",
      kind,
      videoId,
      listId,
      // O link pra citar/compartilhar, limpo dos parâmetros da sessão de quem
      // assiste (ver `watchUrl`). Vazio quando a aba não tem vídeo nenhum.
      videoUrl: site === "youtube" ? watchUrl(t.url) : "",
    };

    // Sondar só o que pode responder: aba do YouTube (é onde temos permissão de
    // host), carregada e não descartada.
    const sondavel =
      site === "youtube" &&
      !t.discarded &&
      t.status !== "loading" &&
      sondadas < MAX_PROBED_TABS;
    if (sondavel) {
      sondadas += 1;
      const det = await probeTab(t.id);
      Object.assign(base, det);
      if (det.paused === true) base.playing = false;
      if (det.paused === false && det.hasMedia) base.playing = true;
      if (base.duration && base.currentTime != null) {
        base.progress = Math.min(
          1,
          Math.round((base.currentTime / base.duration) * 1000) / 1000
        );
      }
    } else {
      // Por que NÃO sondou — silêncio aqui vira "não tem player" lá na frente.
      // Spotify cai em `skipped` por falta de permissão de host, não por não
      // ter o que tocar.
      base.probe = t.discarded
        ? "discarded"
        : t.status === "loading"
          ? "loading"
          : "skipped";
    }

    // A home NUNCA tem vídeo para controlar, mesmo que a prévia do feed tenha
    // criado um <video>. Dizer isso explicitamente é o ponto: o Neo pedia pause
    // para uma aba que não tinha o que pausar.
    if (kind === "home" || kind === "feed" || kind === "search" || kind === "channel") {
      base.hasMedia = base.hasMedia === true && base.duration ? true : false;
      if (!base.hasMedia) base.playing = false;
    }
    out.push(base);
  }
  // A guia da playlist autônoma leva o resumo dela: o Neo responde "o que está
  // tocando / o que vem depois" lendo o contexto, sem perguntar nada à extensão.
  try {
    const pl = await plLer();
    if (pl && pl.itens.length && pl.tabId != null) {
      const aba = out.find((t) => t.tabId === pl.tabId);
      if (aba) aba.playlist = plResumo(pl);
    }
  } catch {
    /* sem playlist legível: o snapshot vale sem ela */
  }
  return out;
}

function wsOpen() {
  return ws && ws.readyState === WebSocket.OPEN;
}

// Toolbar badge: verde = ponte conectada, cinza = não. Enquanto o Neo está
// dirigindo uma fila o badge vira ROXO com "▶" — dá para ver, sem abrir nada,
// que esta aba está sob controle do neo-core.
function setBadge(connected) {
  try {
    const playlist = !!(plCache && plCache.estado === "ativa");
    const controlado = !!watchState || playlist;
    chrome.action.setBadgeText({
      text: controlado ? "▶" : connected ? "●" : "○",
    });
    chrome.action.setBadgeBackgroundColor({
      color: controlado ? "#8b5cf6" : connected ? "#22c55e" : "#6b7280",
    });
    chrome.action.setTitle({
      title: watchState
        ? "Neo Music Bridge — fila do Neo tocando nesta janela"
        : playlist
          ? "Neo Music Bridge — playlist do Neo tocando"
          : "Neo Music Bridge",
    });
  } catch {
    /* action API may be briefly unavailable during worker spin-up */
  }
}

async function reportTabs() {
  // As duas pontas recebem o MESMO snapshot: o desktop (que o repassa no turno)
  // e o core (que passa a saber das abas mesmo sem turno e sem desktop).
  // Coletar uma vez e mandar aos dois evita duas varreduras de aba por ciclo.
  if (!wsOpen() && !superficieAberta()) return;
  try {
    const tabs = await collectTabs();
    if (wsOpen()) ws.send(JSON.stringify({ type: "tabs", tabs }));
    if (superficieAberta()) SURF.ws.send(JSON.stringify({ type: "tabs", tabs }));
  } catch (e) {
    console.warn("[neo-music] reportTabs failed", e);
  }
}

function scheduleReport() {
  if (reportTimer) clearTimeout(reportTimer);
  reportTimer = setTimeout(reportTabs, REPORT_DEBOUNCE_MS);
}

// ---------------------------------------------------------------------------
// Vigia de fila (docs/playlists-skill-plan.md §7)
// ---------------------------------------------------------------------------
// Quando o Neo está tocando uma FILA, ele manda `{type:"watch"}` com a aba, a
// faixa e o `codigo` do despacho. Daí em diante quem vigia a faixa é a PRÓPRIA
// PÁGINA: instalamos um vigia no mundo ISOLATED da aba, e é ele que
//
//   • dá PAUSE a ~0,9s do fim — a trava de autoplay;
//   • avisa `faixa_iniciou`, `faixa_terminando` (~6s do fim) e `faixa_terminou`;
//   • devolve em todo aviso o `codigo` que veio no `watch`.
//
// A vigia mora na PÁGINA porque o service worker do MV3 é descartável: o
// `setInterval` dele some junto, e o `chrome.alarms` tem piso de ~30s — não dá
// precisão de segundo. Um timer da página sobrevive à morte do worker, e o
// `chrome.runtime.sendMessage` do vigia ACORDA o worker de volta. O worker aqui
// só instala, encaminha e solta.
//
// Por que PAUSE, e não o toggle de autoplay: em vídeo de música o YouTube monta
// um mix/rádio (`list=RD…&start_radio=1`) e nem oferece o botão de desligar.
// Sem `ended` não há o que emendar — nem o autonav, nem o rádio. E o toggle é
// PREFERÊNCIA do usuário: desligar por baixo dos panos deixaria rastro depois do
// `unwatch`. (A versão anterior apostava nele, e era metade do motivo de o
// autoplay ter passado por cima da fila em 2026-09-08.)

// Faltando isto (segundos) para o fim, já pedimos a próxima ao neo-core. O
// evento certo é "está acabando", não "acabou": dá tempo de trocar antes de a
// faixa morrer, e não deixa buraco de silêncio entre as faixas.
const ENDING_WINDOW_S = 6;
// A que distância do fim damos PAUSE. Com o `timeupdate` como relógio (~4x/s), a
// pausa cai entre ~0,65s e ~0,9s do fim — dentro da janela que o Neo pede.
const PAUSE_BEFORE_END_S = 0.9;
// Para ONDE recuamos o playhead depois de pausar. Pausar sozinho NÃO segura o
// YouTube: medido no navegador em 2026-09-08 — com o <video> em `paused=true,
// ended=false` a 0,88s do fim, o player mesmo assim declarou
// `getPlayerState()===0` (ENDED) e o autonav emendou outro vídeo em ~6s. Com o
// playhead estacionado aqui, o player volta para 2 (PAUSED) e fica: não há mais
// fim nenhum para ele detectar. Como já estamos pausados, recuar é silencioso.
const PARK_BEFORE_END_S = 4;
// Relógio de reserva do vigia. O relógio BOM é o `timeupdate` do próprio
// <video>: ele vem do player, não da fila de timers, e por isso NÃO é
// estrangulado quando a aba está em segundo plano — que é exatamente onde a
// música fica. Este intervalo é manutenção (URL, batida, TTL) e, em aba
// escondida, o Chrome o segura em ~1x/s.
const GUARD_TICK_MS = 1000;
// De quanto em quanto o vigia cutuca o worker. Não é enfeite: manter o worker
// acordado mantém o WebSocket aberto, e o desktop DESARMA a vigia dele quando o
// socket cai (ext_bridge.rs, `clear_connection`) — socket caído no meio da
// faixa é fila interrompida.
const GUARD_HEARTBEAT_MS = 20000;
// Teto de vida do vigia numa página, se todo o resto falhar.
const GUARD_TTL_MS = 30 * 60 * 1000;
// Ritmo do laço que instala/reinstala o vigia (e, enquanto ele não pegou,
// mantém o snapshot rápido que é a via de reserva do desktop).
const WATCH_LOOP_MS = 2000;
// Quanto esperamos a aba realmente abrir a faixa que mandamos tocar.
const ARRIVAL_GRACE_MS = 30000;

// { tabId, videoId, codigo, fase, armada, confirmado, desde }
let watchState = null;

// A ABA DA FILA: onde a fila está tocando. Ela nasce no primeiro play da fila,
// vive enquanto a fila viver (o `stopWatch` a esquece) e é ELA — não o alvo que
// vem do servidor — que decide para onde vai a próxima faixa.
//
// Existe porque o alvo do servidor é um chute: o `event_subscribe` o adivinha
// pelo snapshot de ANTES de a fila começar, e no primeiro despacho ele vem vazio
// (log do desktop, 12/09 15:39:38: `watch armado: aba None`). Quando a faixa
// seguinte chegava com aquele id velho, a fila pulava para outra guia e deixava
// a anterior pausada na guia em que o usuário estava ouvindo.
let abaDaFila = null;

// Chamado em todo ponto onde alguém DESCOBRE a aba: o play que acabou de navegar,
// o vigia que mandou evento de dentro da página, a busca pela faixa.
function fixarAbaDaFila(tabId) {
  if (tabId == null) return;
  if (abaDaFila !== tabId) console.log("[neo-music] aba da fila:", tabId);
  abaDaFila = tabId;
  if (watchState) watchState.tabId = tabId;
}
let watchTimer = null;
// `codigo:evento:faixa` já enviados. O vigia da página já manda um de cada; isto
// é cinto de segurança para reinstalação e para o laço do worker.
let eventosEnviados = new Set();
// Eventos que chegaram com o socket fechado (worker recém-acordado): saem no
// `onopen`. Sem isto, o aviso que ACORDOU o worker seria justamente o perdido.
let eventosPendentes = [];

// O vigia, tal como roda DENTRO da página (mundo ISOLATED: precisa do <video> e
// do `chrome.runtime`, não dos globais do YouTube). Autocontido — o
// `executeScript` serializa a função, então tudo entra por `cfg`.
function vigiaDeFaixa(cfg) {
  const idDaUrl = () => {
    try {
      const u = new URL(location.href);
      const s = u.pathname.startsWith("/shorts/")
        ? u.pathname.slice("/shorts/".length).split("/")[0]
        : "";
      return u.searchParams.get("v") || s || "";
    } catch {
      return "";
    }
  };

  // `local` = vigia da PLAYLIST AUTÔNOMA (seção "Playlist autônoma" abaixo), não
  // da fila do neo-core. Muda quatro coisas, e só quatro:
  //   • o fim da faixa vira `faixa_terminou` NA HORA da trava (pausa + recuo):
  //     quem emenda a próxima é a extensão, e esperar um `ended` que a trava
  //     impede seria esperar para sempre;
  //   • avisa `faixa_erro` quando o YouTube mostra a tela de erro do player
  //     (vídeo removido, privado, bloqueado) — sem isso a playlist ficava parada
  //     numa faixa que nunca vai tocar;
  //   • não mexe no switch de autoplay: a aba navega para a próxima logo depois
  //     da trava, o documento some sem passar pelo `desarmar`, e o switch ficaria
  //     desligado para sempre na conta do usuário;
  //   • não manda batida: ninguém do lado de lá depende do socket para seguir.
  const local = !!cfg.local;
  try {
    // Documento errado: o `watch` chega ANTES do `play` (o desktop re-arma antes
    // de mandar tocar), então na primeira tentativa a aba ainda mostra a faixa
    // anterior. Armar aqui seria armar num documento prestes a ser substituído.
    const naUrl = idDaUrl();
    if (naUrl !== cfg.videoId) return "outra-faixa:" + (naUrl || "-");

    const velha = window.__neoVigia;
    if (velha && velha.codigo === cfg.codigo) return "ja-armada";
    if (velha && typeof velha.desarmar === "function") velha.desarmar();

    const g = {
      codigo: cfg.codigo,
      videoId: cfg.videoId,
      fase: "armada",
      nascida: Date.now(),
      batida: Date.now(),
      // `pausou` é a trava de UMA pausa por aproximação do fim (resetada quando o
      // playhead volta para longe). `travou` é definitivo: já seguramos o fim
      // desta faixa, o serviço está prestado.
      pausou: false,
      travou: false,
      estacionou: 0,
      // O switch de autoplay do próprio YouTube (segunda trava, a pedido do
      // Daniel). `tratado` = já decidimos uma vez; `desligamos` = fomos NÓS que
      // desligamos, então é nosso dever religar ao soltar.
      autonav: { tratado: false, desligamos: false },
      // "a fila acabou, mas esta faixa ainda é nossa": para de reportar e de
      // cutucar o worker, e fica só com a TRAVA até o fim desta faixa.
      solta: false,
      morta: false,
      errou: false,
      erroDesde: 0,
      timer: null,
      video: null,
    };

    // O MESMO critério da sonda e do controle: quem tem DURAÇÃO. O primeiro
    // <video> do DOM numa página do YouTube pode ser a prévia muda do feed —
    // vigiar ela é vigiar um vídeo que nunca toca.
    const achaVideo = () => {
      const vs = Array.prototype.slice.call(document.querySelectorAll("video"));
      return (
        vs.find((v) => v.duration > 0 && !v.paused) ||
        vs.find((v) => v.duration > 0) ||
        null
      );
    };

    const vivo = () => {
      try {
        return !!(chrome && chrome.runtime && chrome.runtime.id);
      } catch {
        return false;
      }
    };

    const desarmar = () => {
      g.morta = true;
      // Se fomos nós que desligamos o autoplay, religamos: a preferência é DELE.
      // Deixar desligado seria rastro nosso na conta do usuário depois que a
      // fila acabou — o mesmo motivo pelo qual isto não é a trava principal.
      if (g.autonav && g.autonav.desligamos) {
        g.autonav.desligamos = false;
        try {
          const botao = document.querySelector(".ytp-autonav-toggle-button");
          if (botao && botao.getAttribute("aria-checked") === "false") botao.click();
        } catch {
          /* documento indo embora: nada a restaurar */
        }
      }
      try {
        clearInterval(g.timer);
      } catch {
        /* nada a limpar */
      }
      try {
        if (g.video) {
          g.video.removeEventListener("timeupdate", passo);
          g.video.removeEventListener("ended", passo);
        }
      } catch {
        /* elemento já foi embora com o documento */
      }
      g.video = null;
      if (window.__neoVigia === g) delete window.__neoVigia;
    };

    // A fila acabou (`unwatch`), mas ESTA faixa foi o Neo que mandou tocar: quem
    // termina ela não pode ser o autoplay do YouTube. Some tudo que é de fila
    // (eventos, batida) e sobra a trava, até esta faixa acabar — aí o vigia
    // morre sozinho. Faixa diferente não é problema nosso: some na hora.
    //
    // Isto NÃO é preciosismo: o `faixa_terminando` sai 6s antes do fim, e quando
    // a faixa é a ÚLTIMA da fila o neo-core responde `desarmar` na mesma hora.
    // Soltar a trava ali devolvia o fim da música para o YouTube — que emendava
    // um vídeo aleatório. Acontecia no fim de TODA fila (medido 2026-09-09,
    // "Erase My Scars": watch armado 02:55:45, desarmado 02:56:27, autoplay em
    // seguida).
    const soltar = () => {
      if (g.morta) return;
      // Já seguramos o fim desta faixa: não há mais nada a fazer, some agora.
      // (`pausou` não serve aqui: ele volta a false no tique seguinte ao recuo,
      // e a vigia ficaria pendurada até o TTL, com um timer por segundo na
      // página do usuário, sem nenhuma função.)
      if (g.travou) return desarmar();
      g.solta = true;
    };

    const avisar = (evento, videoId) => {
      // Solta = calada. Um evento agora falaria de uma fila que já acabou.
      if (g.solta) return;
      if (!vivo()) return desarmar();
      // A duração vai junto (a playlist mostra o tempo de cada faixa já tocada);
      // a fila do neo-core ignora o campo.
      const dur =
        g.video && isFinite(g.video.duration) && g.video.duration > 0
          ? Math.round(g.video.duration)
          : null;
      try {
        chrome.runtime.sendMessage(
          {
            type: "neo-vigia",
            evento,
            videoId: videoId || g.videoId,
            codigo: g.codigo,
            dur,
          },
          (resp) => {
            // Worker dormindo/ocupado: ler o lastError é o que evita o barulho
            // de "message port closed" no console.
            void chrome.runtime.lastError;
            // O worker já está em OUTRO despacho: este vigia é passado.
            if (resp && resp.desarmar) desarmar();
          }
        );
      } catch {
        desarmar();
      }
    };

    const passo = () => {
      if (g.morta) return;
      // A extensão foi recarregada/atualizada: este vigia virou órfão. Sumir é
      // obrigatório — senão o vídeo do usuário passaria a pausar sozinho no fim,
      // para sempre, fora de qualquer fila.
      if (!vivo()) return desarmar();
      if (Date.now() - g.nascida > cfg.ttlMs) return desarmar();

      const atual = idDaUrl();
      if (atual !== g.videoId) {
        // Trocou de vídeo sem ser por nós (o usuário navegou, ou o autoplay
        // escapou). Reportamos o que ESTÁ tocando: o neo-core vê que não é a
        // faixa esperada e PAUSA a fila em vez de brigar pelo player. Sem vídeo
        // nenhum (home, busca) calamos — "terminou" ali seria lido como "pode
        // mandar a próxima".
        if (atual && g.fase !== "terminou") {
          g.fase = "terminou";
          avisar("faixa_terminou", atual);
        }
        return desarmar();
      }

      // A batida vem ANTES de qualquer outro `return`: comercial longo, vídeo
      // sem metadados e faixa pausada também precisam manter o worker acordado —
      // é o socket dele que segura a vigia do lado do desktop.
      if (!local && !g.solta && Date.now() - g.batida > cfg.batidaMs) {
        g.batida = Date.now();
        avisar("batida");
      }

      // Vídeo que não toca (removido, privado, bloqueado). Vem ANTES de procurar
      // o <video>: numa faixa assim não existe vídeo com duração, e o `return`
      // logo abaixo calaria o vigia para sempre.
      //
      // Dois jeitos de o YouTube dizer isso, medidos no Chrome em 23/11:
      //   • vídeo removido ("Este vídeo não está mais disponível", a página
      //     inteira): o `ytd-watch-flexy` ganha `player-unavailable` e o
      //     `.ytp-error` NÃO aparece — era só ele que esta guarda olhava, e a
      //     faixa morta ficava 90 s parada até a rede de segurança;
      //   • erro dentro do player: `.ytp-error` visível.
      // Só vale se continuar assim por 1,5 s e sem <video> com duração: um
      // atributo de passagem no carregamento não pula música boa.
      if (local && !g.errou && g.fase === "armada") {
        const visivel = (el) => !!el && (el.offsetWidth > 0 || el.offsetHeight > 0);
        const indisponivel =
          !!document.querySelector("ytd-watch-flexy[player-unavailable]") ||
          visivel(document.querySelector(".ytp-error"));
        if (indisponivel && !achaVideo()) {
          if (!g.erroDesde) g.erroDesde = Date.now();
          if (Date.now() - g.erroDesde >= 1500) {
            g.errou = true;
            avisar("faixa_erro");
            return;
          }
        } else {
          g.erroDesde = 0;
        }
      }

      const v = achaVideo();
      if (v !== g.video) {
        if (g.video) {
          g.video.removeEventListener("timeupdate", passo);
          g.video.removeEventListener("ended", passo);
        }
        g.video = v;
        // O relógio de verdade. Um listener por elemento, trocado junto com ele:
        // o YouTube reaproveita o mesmo <video> entre faixas, e listener
        // duplicado aqui viraria evento duplicado lá.
        if (v) {
          v.addEventListener("timeupdate", passo);
          v.addEventListener("ended", passo);
        }
      }
      if (!v) return;

      // Segunda trava: o switch de autoplay do próprio YouTube. Ele NÃO cobre o
      // caso que mais quebra (em mix/rádio o botão nem existe) e por isso não
      // substitui a pausa — mas quando existe, desligar é de graça e evita a
      // corrida no fim da faixa. Uma decisão só por vigia: se o usuário religar
      // no meio, ele ganha, não ficamos brigando com a UI dele.
      if (!local && !g.autonav.tratado && !g.solta) {
        const botao = document.querySelector(".ytp-autonav-toggle-button");
        if (botao) {
          g.autonav.tratado = true;
          if (botao.getAttribute("aria-checked") === "true") {
            try {
              botao.click();
              g.autonav.desligamos = true;
            } catch {
              /* UI recusou o clique: sobra a pausa, que é a trava de verdade */
            }
          }
        }
      }

      // Comercial: o <video> é o do anúncio, com OUTRA duração. Sem esta guarda
      // pausaríamos o fim do comercial (a faixa nunca começaria) e pediríamos a
      // próxima antes de a música tocar um segundo.
      const player = document.querySelector("#movie_player");
      if (player && player.classList.contains("ad-showing")) return;

      if (g.fase === "armada" && !v.paused && v.currentTime > 0) {
        g.fase = "tocando";
        avisar("faixa_iniciou");
      }

      const d = v.duration;
      if (!d || !isFinite(d)) return; // ao vivo, ou metadados ainda não vieram
      const falta = d - v.currentTime;

      if (falta <= cfg.fimS && (g.fase === "armada" || g.fase === "tocando")) {
        g.fase = "terminando";
        avisar("faixa_terminando");
      }

      // A TRAVA, em dois tempos.
      //
      // 1) PAUSE, para o som parar na hora certa.
      // 2) RECUAR o playhead alguns segundos. Só pausar não basta: o player do
      //    YouTube tem detecção de fim PRÓPRIA e, com o <video> parado a 0,88s
      //    do fim, ele declarou `getPlayerState()===0` (ENDED) e emendou o
      //    próximo vídeo mesmo assim (medido no navegador, 2026-09-08). Longe do
      //    fim ele volta para 2 (PAUSED) e não tem mais o que emendar — nem o
      //    autonav, nem o mix/rádio. Já estamos pausados: recuar não faz som.
      //
      // Estacionamos no máximo duas vezes: se o usuário insistir em tocar o
      // último segundo, quem ganha é ele (e o `ended` abaixo conta a história),
      // em vez de ficar preso num laço de 4s que ele não consegue vencer.
      if (falta > cfg.pausaS) {
        g.pausou = false;
      } else if (!g.pausou && !v.paused && !v.ended) {
        g.pausou = true;
        g.travou = true;
        try {
          v.pause();
        } catch {
          /* player recusou: o `ended` abaixo ainda reporta */
        }
        if (g.estacionou < 2) {
          g.estacionou += 1;
          try {
            v.currentTime = Math.max(0, d > cfg.recuoS ? d - cfg.recuoS : d / 2);
          } catch {
            /* seek recusado: fica só a pausa */
          }
        }
        // Vigia solto já fez o que tinha para fazer: segurou o fim da última
        // faixa. Some agora, sem esperar TTL nenhum.
        if (g.solta) return desarmar();
        // Playlist: a trava É o fim. O motor emenda a próxima a partir daqui;
        // o vigia fica de pé segurando o player até a aba navegar.
        if (local && g.fase !== "terminou") {
          g.fase = "terminou";
          avisar("faixa_terminou");
        }
      }

      if (v.ended && g.fase !== "terminou") {
        g.fase = "terminou";
        avisar("faixa_terminou");
        return desarmar();
      }

    };

    g.desarmar = desarmar;
    g.soltar = soltar;
    g.timer = setInterval(passo, cfg.tickMs);
    window.__neoVigia = g;
    passo();
    return "armada";
  } catch (e) {
    return "erro:" + (e && e.message ? e.message : String(e));
  }
}

// `alvo` é a vigia da fila do neo-core (`watchState`, o padrão) ou a da playlist
// autônoma (`{ codigo: "pl:…", videoId, local: true }`).
async function instalarVigia(tabId, alvo = watchState) {
  if (!alvo) return "sem-vigia";
  try {
    const res = await chrome.scripting.executeScript({
      target: { tabId },
      world: "ISOLATED",
      func: vigiaDeFaixa,
      args: [
        {
          codigo: alvo.codigo,
          videoId: alvo.videoId,
          local: !!alvo.local,
          pausaS: PAUSE_BEFORE_END_S,
          recuoS: PARK_BEFORE_END_S,
          fimS: ENDING_WINDOW_S,
          tickMs: GUARD_TICK_MS,
          batidaMs: GUARD_HEARTBEAT_MS,
          ttlMs: alvo.local ? PL_VIGIA_TTL_MS : GUARD_TTL_MS,
        },
      ],
    });
    return (res && res[0] && res[0].result) || "sem-resposta";
  } catch (e) {
    return "erro:" + (e && e.message ? e.message : String(e));
  }
}

// Tira o vigia de uma aba. Dois modos, e a diferença é o fim da faixa ATUAL:
//
//   `solta` (fim de fila / `unwatch`) — para de reportar, mas segura a trava até
//     esta faixa acabar. É o certo porque o `faixa_terminando` sai 6s antes do
//     fim: na última faixa da fila o neo-core responde `desarmar` ali, e largar
//     a trava nesse instante devolvia o fim da música ao autoplay do YouTube.
//   duro (default) — some agora. Para vigia de faixa passada, órfão, ou aba que
//     já trocou de vídeo: nesses casos não há faixa nossa tocando para proteger.
//
// Cada dono só mexe na vigia DELE (`playlist`: true = quem chama é a playlist
// autônoma). Não é zelo: o desktop manda `unwatch` a cada comando de música que
// não traz `observar` — um simples "pausa" — e esse `unwatch` vira
// `desarmarTodas`. Sem a separação, qualquer comando avulso matava a vigia da
// playlist, e a faixa seguinte nunca vinha.
async function desarmarVigia(tabId, { solta = false, playlist = false } = {}) {
  if (tabId == null) return;
  try {
    await chrome.scripting.executeScript({
      target: { tabId },
      world: "ISOLATED",
      args: [solta, playlist],
      func: (soltar, daPlaylist) => {
        const g = window.__neoVigia;
        if (!g) return "sem-vigia";
        const ehDaPlaylist = String(g.codigo || "").startsWith("pl:");
        if (ehDaPlaylist !== !!daPlaylist) return "de-outro-dono";
        if (soltar && typeof g.soltar === "function") {
          g.soltar();
          return "solta";
        }
        if (typeof g.desarmar === "function") g.desarmar();
        return "desarmada";
      },
    });
  } catch {
    /* aba fechada ou sem permissão: não há o que soltar */
  }
}

// Sem saber a aba (o worker pode ter sido reciclado desde o `watch`), soltamos o
// vigia de TODAS as abas do YouTube: onde não há vigia a injeção é no-op, e
// deixar um pendurado é o pior desfecho possível — vídeo do usuário pausando
// sozinho no fim, fora de qualquer fila.
async function desarmarTodas(opcoes) {
  try {
    const tabs = await chrome.tabs.query({ url: "*://*.youtube.com/*" });
    await Promise.all(tabs.map((t) => desarmarVigia(t.id, opcoes)));
  } catch {
    /* sem permissão de tabs: nada a fazer */
  }
}

function startWatch(tabId, videoId, codigo) {
  // A fila do neo-core vai tocar: a playlist autônoma sai de cena (e PAUSA).
  // Duas músicas tocando em guias diferentes é o pior desfecho.
  plCederPlayer("a fila do Neo assumiu o player");
  const anterior = watchState;
  let alvo = typeof tabId === "number" ? tabId : null;
  // A FILA NÃO TROCA DE GUIA NO MEIO: se ela já tem aba, é nela. O id que vem
  // no `watch` só vale para começar uma fila — depois disso quem sabe a aba é
  // este lado, que viu a música cair lá.
  if (abaDaFila != null && alvo !== abaDaFila) {
    if (alvo != null) {
      console.warn(
        "[neo-music] fila continua na aba",
        abaDaFila,
        "— o desktop mandou",
        alvo
      );
    }
    alvo = abaDaFila;
  }
  abaDaFila = alvo;
  // Re-armou o MESMO despacho: não reiniciamos nada — o vigia da página é
  // idempotente e continua valendo.
  if (anterior && anterior.codigo === codigo && anterior.videoId === videoId) {
    if (alvo != null) anterior.tabId = alvo;
    return;
  }
  // Fila mudou de aba: solta o vigia velho antes de armar o novo.
  if (anterior && anterior.tabId != null && anterior.tabId !== alvo) {
    desarmarVigia(anterior.tabId);
  }
  watchState = {
    tabId: alvo,
    videoId: videoId || "",
    codigo: codigo || "",
    fase: "armada",
    armada: false,
    // Já vimos a NOSSA faixa nesta aba? Enquanto não, um vídeo diferente ali
    // significa "a navegação ainda não chegou", não "o usuário trocou". Sem esta
    // distinção a vigia se auto-sabota: ela é armada no mesmo instante em que a
    // aba ainda mostra a música anterior, reporta "faixa inesperada" e a fila
    // pausa sozinha no primeiro segundo (visto em produção, 2026-09-08).
    confirmado: false,
    desde: Date.now(),
  };
  eventosEnviados = new Set();
  setBadge(wsOpen());
  if (watchTimer) clearInterval(watchTimer);
  watchTimer = setInterval(manterVigia, WATCH_LOOP_MS);
  manterVigia();
}

// `solta` = a fila acabou por decisão do neo-core (ou o usuário mandou parar):
// a vigia sai, mas o fim da faixa que ESTÁ tocando continua travado (ver
// `desarmarVigia`). Sem isso, toda última faixa de fila terminava em autoplay.
function stopWatch({ solta = false } = {}) {
  const alvo = watchState ? watchState.tabId : null;
  watchState = null;
  // A fila acabou (ou o usuário mandou parar): a próxima fila escolhe a aba dela
  // de novo. Segurar este id manteria a fila de amanhã presa na guia de hoje.
  abaDaFila = null;
  if (watchTimer) clearInterval(watchTimer);
  watchTimer = null;
  // `eventosEnviados` NÃO é limpo aqui de propósito: a troca de vídeo é vista
  // pelos dois lados (o vigia da página e o `vigiarNavegacao` do worker), e
  // quem chega primeiro chama este `stopWatch`. Limpar a marca agora deixaria o
  // segundo passar como se fosse novo — dois `faixa_terminou` para a mesma
  // faixa. A marca leva o código do despacho, então a próxima vigia não esbarra
  // nela; quem limpa é o `startWatch`.
  if (alvo != null) desarmarVigia(alvo, { solta });
  else desarmarTodas({ solta });
  setBadge(wsOpen());
}

// Acha a aba que a vigia deve olhar.
//
// Regra: se o `tabId` que veio com a vigia ainda existe, é ELE — mesmo que o
// vídeo de lá seja outro, porque "trocou de vídeo na minha aba" é justamente o
// sinal que o neo-core precisa receber (ele pausa a fila). A busca pelo vídeo é
// para o caso em que não temos aba: o `open_url` abre uma aba NOVA e o id que
// chegou junto com a vigia aponta para a aba velha.
async function findWatchTab() {
  if (!watchState) return null;
  if (watchState.tabId != null) {
    try {
      return await chrome.tabs.get(watchState.tabId);
    } catch {
      /* aba fechada — procura pelo vídeo abaixo */
    }
  }
  if (!watchState.videoId) return null;
  try {
    const tabs = await chrome.tabs.query({});
    const alvo = tabs.find(
      (t) => t.url && idsFromUrl(t.url).videoId === watchState.videoId
    );
    if (alvo) {
      fixarAbaDaFila(alvo.id);
      return alvo;
    }
  } catch {
    /* sem permissão de tabs: nada a fazer */
  }
  return null;
}

// O laço do worker. Ele NÃO decide nada sobre a faixa — só garante que o vigia
// da página exista (a instalação é idempotente e barata) e, enquanto ele não
// pegou, mantém o snapshot rápido que é a via de reserva do desktop.
async function manterVigia() {
  if (!watchState) {
    if (watchTimer) clearInterval(watchTimer);
    watchTimer = null;
    return;
  }
  const tab = await findWatchTab();
  const expirou = Date.now() - watchState.desde > ARRIVAL_GRACE_MS;
  if (!tab) {
    // Sem aba: ou a navegação ainda não chegou (esperamos o prazo), ou a aba foi
    // fechada de vez. Nos dois casos paramos CALADOS — inventar "terminou" aqui
    // faria a fila pular uma faixa que nunca tocou; a inscrição expira sozinha
    // no servidor.
    if (watchState.confirmado || expirou) stopWatch();
    return;
  }
  fixarAbaDaFila(tab.id);
  const atual = idsFromUrl(tab.url || "").videoId || "";
  if (!watchState.videoId || atual !== watchState.videoId) {
    // A aba ainda mostra a faixa anterior (o `watch` chega antes do `play`).
    if (expirou) stopWatch();
    else if (!watchState.confirmado) reportTabs();
    return;
  }
  watchState.confirmado = true;

  const status = await instalarVigia(tab.id);
  const armada = status === "armada" || status === "ja-armada";
  if (armada && !watchState.armada) {
    console.log(
      "[neo-music] vigia instalada na aba",
      tab.id,
      watchState.videoId,
      "código",
      watchState.codigo
    );
  }
  if (!armada && watchState.armada) {
    console.warn("[neo-music] vigia caiu, reinstalando:", status);
  }
  watchState.armada = armada;
  // Enquanto o vigia não pega (aba bloqueada, player que não montou), a fila não
  // fica órfã: sem `media_event` o desktop continua deduzindo o fim pelo
  // snapshot — que é o caminho antigo, e precisa de relatório frequente.
  if (!armada) reportTabs();
}

// O que o vigia da página manda de volta. É AQUI que o `codigo` fecha o
// círculo: ele veio no `watch`, ficou guardado na página e volta em todo aviso —
// mesmo que este worker tenha sido reciclado no meio e não lembre de nada.
function receberDaVigia(msg, sender) {
  const codigo = msg && msg.codigo ? String(msg.codigo) : "";
  const evento = msg && msg.evento ? String(msg.evento) : "";
  const tabId = sender && sender.tab ? sender.tab.id : null;

  // Vigia da PLAYLIST AUTÔNOMA: quem decide é o motor daqui, não o neo-core.
  // Nada disto vai para o socket. Volta uma Promise (o motor lê o estado
  // guardado — o worker pode ter acabado de acordar justamente por este aviso).
  if (codigo.startsWith(PL_PREFIXO)) return plDaVigia(msg, tabId);

  // Vigia de uma faixa VELHA (o worker já está em outro despacho): mandamos ela
  // sumir em vez de deixar um evento fora de hora mexer na fila.
  if (watchState && codigo && watchState.codigo !== codigo) {
    return { ok: false, desarmar: true };
  }
  if (evento === "batida") {
    // Só ter chegado já fez o trabalho: o worker acordou. Se o socket tinha
    // caído, reconecta.
    if (!wsOpen()) connect();
    return { ok: true };
  }
  if (!evento) return { ok: false };

  if (watchState) {
    // O vigia mora na página: o `sender.tab.id` dele é a aba onde a música está
    // tocando de verdade. Não há informante melhor.
    if (tabId != null) fixarAbaDaFila(tabId);
    watchState.armada = true;
    watchState.confirmado = true;
    watchState.fase =
      evento === "faixa_iniciou"
        ? "tocando"
        : evento === "faixa_terminando"
          ? "terminando"
          : "terminou";
    setBadge(wsOpen());
  }
  enviarMediaEvent(evento, msg.videoId || "", codigo, tabId);
  return { ok: true };
}

function enviarMediaEvent(evento, videoId, codigo, tabId) {
  const marca = codigo + ":" + evento + ":" + videoId;
  if (eventosEnviados.has(marca)) return;
  eventosEnviados.add(marca);
  const payload = {
    type: "media_event",
    event: evento,
    videoId,
    codigo,
    tabId,
  };
  console.log("[neo-music] media_event", evento, videoId, "código", codigo);
  if (wsOpen()) {
    ws.send(JSON.stringify(payload));
    return;
  }
  // Socket fechado (worker recém-acordado pelo próprio aviso): guarda e manda no
  // `onopen`. Perder justamente o evento que acordou o worker seria o pior caso.
  eventosPendentes.push({ payload, em: Date.now() });
  if (eventosPendentes.length > 8) eventosPendentes.shift();
  connect();
}

function drenarPendentes() {
  const fila = eventosPendentes;
  eventosPendentes = [];
  for (const p of fila) {
    // Velho demais: a fila do outro lado já seguiu, e um "está acabando"
    // atrasado pularia uma faixa.
    if (Date.now() - p.em > 15000) continue;
    try {
      ws.send(JSON.stringify(p.payload));
    } catch {
      /* socket caiu de novo: o próximo aviso do vigia refaz */
    }
  }
}

// Além do vigia da página, o worker olha a navegação da aba observada: quando o
// DOCUMENTO é trocado (recarregar, voltar, um link que não é SPA) o vigia morre
// junto e não teria como avisar. Só vale depois de a nossa faixa ter aparecido
// ali — antes disso, "outro vídeo nesta aba" é a faixa anterior, não uma troca.
function vigiarNavegacao(tabId, changeInfo) {
  if (!watchState || tabId !== watchState.tabId) return;
  if (!changeInfo || !changeInfo.url) return;
  const atual = idsFromUrl(changeInfo.url).videoId || "";
  if (watchState.confirmado && atual && atual !== watchState.videoId) {
    watchState.fase = "terminou";
    enviarMediaEvent("faixa_terminou", atual, watchState.codigo, tabId);
    stopWatch();
    return;
  }
  // Mesma faixa, documento novo: reinstala o vigia na hora, sem esperar o laço.
  manterVigia();
}
// `tabId` volta de propósito: só a extensão sabe em que aba o play realmente
// caiu (pode ter sido uma aba nova). É por este campo que o desktop corrige o
// alvo da vigia — e, pelo evento seguinte, o neo-core corrige o da inscrição.
function reply(id, success, error, tabId = null) {
  if (wsOpen()) {
    ws.send(
      JSON.stringify({ type: "result", id, success, error: error || "", tabId })
    );
  }
}

// Pick the tab to act on, em três degraus — e a ORDEM é o conserto de 12/09.
//
//   1. **A aba da fila**, quando há fila tocando. Ela ganha até do `tabId` que
//      vem do servidor: o alvo gravado na inscrição pode ser de ANTES de a fila
//      começar (o `event_subscribe` o adivinha pelo snapshot do turno), e era
//      esse id velho que jogava a faixa seguinte em outra guia — deixando a
//      anterior pausada na guia onde o usuário estava ouvindo.
//   2. **O pin do neo-core** (`tabId`): ele decidiu o reuso sobre o snapshot que
//      nós reportamos, então numa tocada avulsa a escolha é dele. Re-escolher
//      aqui por conta própria já foi bug: com duas abas do YouTube abertas, o
//      `find` caía numa aba diferente daquela sobre a qual a decisão foi tomada.
//   3. **A primeira aba do YouTube** — só para tocada avulsa sem pin. Fila NUNCA
//      chega aqui: ela abre a sua própria aba em vez de tomar uma que ninguém
//      escolheu (é a mesma regra do `pick_reuse_tab` no neo-core, que se recusa
//      a tomar aba de vídeo do usuário).
async function resolveYoutubeTab(tabId, { fila = false, novaAba = false } = {}) {
  if (fila && watchState) {
    const daFila = await findWatchTab();
    if (daFila) {
      if (tabId != null && tabId !== daFila.id) {
        console.warn(
          "[neo-music] fila fica na aba",
          daFila.id,
          "— o desktop apontou",
          tabId
        );
      }
      return daFila;
    }
  }
  if (tabId !== null && tabId !== undefined) {
    try {
      const pinned = await chrome.tabs.get(tabId);
      if (pinned && pinned.url && /youtube\.com/.test(pinned.url)) return pinned;
    } catch {
      /* aba fechada/navegada desde o snapshot — cai no fallback */
    }
  }
  if (fila || novaAba) return null;
  const tabs = await chrome.tabs.query({});
  return tabs.find((t) => t.url && /youtube\.com/.test(t.url)) || null;
}

// Play a videoId: reuse an open YouTube tab (navigate it) or open a new one.
// Returns { reused, tabId }; throws on failure. Shared by the desktop command
// (handleCommand) and the popup self-test (testPlay) so both exercise the SAME path.
//
// `fila` = este play é de uma fila (há vigia armada): a aba é a da fila, e ela
// fica GRUDADA aqui — é o id que o vigia observa, que volta no `result` para o
// desktop e, por ele, chega ao neo-core. `novaAba` = o neo-core decidiu não
// reusar nada (não achou aba sem dono): abrir a nossa é melhor do que tomar a do
// usuário.
async function playYoutube(videoId, activate = true, tabId = null, opcoes = {}) {
  const { fila = false, novaAba = false } = opcoes;
  const url = "https://www.youtube.com/watch?v=" + encodeURIComponent(videoId);
  const yt = await resolveYoutubeTab(tabId, { fila, novaAba });
  let alvo;
  if (yt) {
    // Focus is desired for the real play (bring music to front). But the popup
    // self-test must NOT steal focus — doing so closes the popup before it reads
    // the response ("message port closed"). So the test navigates in background.
    await chrome.tabs.update(yt.id, activate ? { active: true, url } : { url });
    if (activate && yt.windowId != null) {
      await chrome.windows.update(yt.windowId, { focused: true });
    }
    alvo = { reused: true, tabId: yt.id };
  } else {
    const nova = await chrome.tabs.create({ active: activate, url });
    alvo = { reused: false, tabId: nova && nova.id != null ? nova.id : null };
  }
  if (fila && watchState && alvo.tabId != null && watchState.tabId !== alvo.tabId) {
    // A fila mudou de aba de verdade (a anterior foi fechada, ou esta é a
    // primeira faixa e a aba acabou de nascer): o vigia velho sai, e daqui para
    // frente esta é A aba da fila.
    if (watchState.tabId != null) desarmarVigia(watchState.tabId);
  }
  if (fila) fixarAbaDaFila(alvo.tabId);
  return alvo;
}

// Roda DENTRO da página, como a sonda: autocontida (o executeScript serializa) e
// ASSÍNCRONA de propósito — o player leva alguns ms para aplicar, e é a
// CONFERÊNCIA depois de aplicar que separa "mandei" de "aconteceu".
//
// Duas correções em cima da versão que dizia sucesso sem fazer nada (sessão
// 7687b737, "muta essa aba" → `media_command success=True` e o som continuou):
//   1. escolhe o MESMO <video> que a sonda escolhe (o que tem DURAÇÃO). O
//      `querySelector("video")` antigo pegava o PRIMEIRO do DOM, que numa
//      página do YouTube pode ser a prévia muda — mutar ela é um no-op perfeito;
//   2. usa a API do player (`#movie_player`) quando existe. Ela é quem manda no
//      som de verdade, sincroniza o slider da UI e — o que o `.ytp-*-button` não
//      fazia — funciona também no YouTube Music, que tem outra barra de controle.
async function applyMediaAction(action) {
  const espera = (ms) => new Promise((r) => setTimeout(r, ms));
  // A API só existe no mundo MAIN; no ISOLATED sobra o <video>, que ainda
  // resolve pause/volume/mudo.
  const el = document.querySelector("#movie_player");
  const api = el && typeof el.getPlayerState === "function" ? el : null;
  const vids = Array.from(document.querySelectorAll("video"));
  const v =
    vids.find((x) => x.duration > 0 && !x.paused) ||
    vids.find((x) => x.duration > 0) ||
    null;
  if (!v && !api) return { ok: false, error: "não achei o player na aba" };

  const mudo = () =>
    api && typeof api.isMuted === "function" ? !!api.isMuted() : v ? !!v.muted : null;
  const volume = () =>
    api && typeof api.getVolume === "function"
      ? Math.round(api.getVolume())
      : v
        ? Math.round((v.volume || 0) * 100)
        : null;
  const pausado = () => (v ? !!v.paused : null);
  const estado = (ok, extra) => ({
    ok,
    action,
    muted: mudo(),
    paused: pausado(),
    volume: volume(),
    source: api ? "player-api" : "element",
    ...(extra || {}),
  });

  switch (action) {
    case "pause":
    case "stop": {
      if (api && typeof api.pauseVideo === "function") api.pauseVideo();
      else v.pause();
      await espera(150);
      return estado(pausado() === true);
    }
    case "resume": {
      if (api && typeof api.playVideo === "function") api.playVideo();
      else v.play();
      await espera(150);
      return estado(pausado() === false);
    }
    case "mute": {
      // Alterna, e diz qual dos dois aconteceu — o lado do Neo usa isto para
      // não anunciar "Mutei" quando na verdade desmutou.
      const antes = mudo();
      const alvo = !antes;
      if (api && typeof api.mute === "function" && typeof api.unMute === "function") {
        if (alvo) api.mute();
        else api.unMute();
      }
      // O elemento vai junto: é ele que faz som. Mexer só na API deixaria o
      // caso "ícone mudo na UI, áudio saindo".
      if (v) v.muted = alvo;
      await espera(150);
      return estado(mudo() === alvo, { era: antes, virou: alvo });
    }
    case "volume_up":
    case "volume_down": {
      const passo = action === "volume_up" ? 20 : -20;
      const antes = volume();
      const alvo = Math.max(0, Math.min(100, (antes === null ? 0 : antes) + passo));
      if (passo > 0) {
        // Subir volume no mudo não faz som nenhum.
        if (api && typeof api.unMute === "function") api.unMute();
        if (v) v.muted = false;
      }
      if (api && typeof api.setVolume === "function") api.setVolume(alvo);
      if (v) v.volume = alvo / 100;
      await espera(150);
      const agora = volume();
      // Tolerância: a API guarda inteiro, o elemento guarda float.
      return estado(agora !== null && Math.abs(agora - alvo) <= 2, { de: antes, para: alvo });
    }
    // Só a playlist usa estas duas: "anterior" com a faixa já andando volta ao
    // começo dela (como todo player), e para decidir precisa saber o tempo.
    case "tempo": {
      const t = v
        ? v.currentTime
        : api && typeof api.getCurrentTime === "function"
          ? api.getCurrentTime()
          : null;
      return estado(t !== null, { tempo: t });
    }
    case "restart": {
      if (api && typeof api.seekTo === "function") api.seekTo(0, true);
      else if (v) v.currentTime = 0;
      if (api && typeof api.playVideo === "function") api.playVideo();
      else if (v) v.play();
      await espera(150);
      const t = v ? v.currentTime : 0;
      return estado(t < 3, { tempo: t });
    }
    case "next":
    case "previous": {
      const metodo = action === "next" ? "nextVideo" : "previousVideo";
      if (api && typeof api[metodo] === "function") {
        api[metodo]();
        return estado(true, { via: "player-api" });
      }
      // Fallback por botão. `.ytp-*` é o player padrão do youtube.com; os dois
      // seguintes são a barra do YouTube Music, onde o `.ytp-` não existe.
      const seletores =
        action === "next"
          ? [".ytp-next-button", "tp-yt-paper-icon-button.next-button", ".next-button"]
          : [".ytp-prev-button", "tp-yt-paper-icon-button.previous-button", ".previous-button"];
      for (const sel of seletores) {
        const b = document.querySelector(sel);
        if (b) {
          b.click();
          return estado(true, { via: sel });
        }
      }
      return { ok: false, error: "não achei o botão de " + action + " nesta página" };
    }
    default:
      return { ok: false, error: "ação desconhecida: " + action };
  }
}

// Executa a ação na aba escolhida. MAIN primeiro (é onde vive a API do player),
// ISOLATED só quando o navegador RECUSA a injeção no MAIN — os dois enxergam o
// mesmo DOM, então repetir depois de um "não confirmou" seria só perder tempo.
async function controlYoutube(action, tabId = null) {
  // Com fila tocando, "pausa/mudo/próxima" é sobre a aba DA FILA. O segundo
  // `resolve` é a rede: fila armada mas aba já fechada ainda pode controlar a
  // aba que existir (melhor que recusar).
  const yt =
    (await resolveYoutubeTab(tabId, { fila: !!watchState })) ||
    (await resolveYoutubeTab(tabId));
  if (!yt) throw new Error("nenhuma aba do YouTube aberta");
  return aplicarNaAba(yt.id, action);
}

// A injeção + conferência, numa guia já escolhida.
async function aplicarNaAba(tabId, action) {
  let resultado = null;
  for (const world of ["MAIN", "ISOLATED"]) {
    try {
      const res = await chrome.scripting.executeScript({
        target: { tabId },
        func: applyMediaAction,
        args: [action],
        world,
      });
      resultado = res && res[0] ? res[0].result : null;
      break;
    } catch (e) {
      if (world === "ISOLATED") {
        throw new Error(
          "não consegui injetar na aba: " + (e && e.message ? e.message : String(e))
        );
      }
    }
  }
  if (!resultado || resultado.ok !== true) {
    // Mentir aqui é o pior desfecho possível: o Neo anuncia "Mutei" e o som
    // continua. Sem confirmação, isto vira erro no round-trip.
    throw new Error(
      (resultado && resultado.error) || "o player não confirmou a ação"
    );
  }
  return { ...resultado, tabId };
}

async function handleCommand(msg) {
  const { id, action, target, videoId, tabId } = msg;
  try {
    if (target !== "youtube") throw new Error("alvo não suportado");
    if (action === "play") {
      if (!videoId) throw new Error("videoId ausente");
      // Fila = existe vigia armada. O desktop arma o `watch` ANTES de mandar
      // tocar justamente para que este play saiba que é de fila e vá para a aba
      // dela. `novaAba` chega quando o neo-core não achou aba reusável.
      const fila = !!watchState;
      const r = await playYoutube(videoId, true, tabId, {
        fila,
        novaAba: msg.novaAba === true || msg.reuseTab === false,
      });
      // Pedido avulso ("toca X") com a playlist tocando: se caiu em OUTRA
      // guia, a playlist pausa e sai de cena; se caiu na guia dela, a
      // navegação já a solta (`plAoAtualizarAba`).
      if (!fila) plAposPlayAvulso(r.tabId);
      reply(id, true, "", r.tabId);
      return;
    }
    // Com a playlist autônoma tocando, "próxima/anterior" é a próxima DA
    // PLAYLIST — o `nextVideo` do player pularia para o que o YouTube sugere.
    // E controle sem alvo vai para a guia dela, não para a primeira do YouTube.
    //
    // "Próxima/anterior" vai para a playlist MESMO com o Neo apontando outra
    // guia: na session-21a04c95 o `next` saiu com o `tabId` do vídeo que o
    // usuário estava vendo e pulou o vídeo DELE. Com playlist tocando, não há
    // outra leitura de "próxima".
    const pl = await plLer();
    const plAtiva = !watchState && pl && pl.estado === "ativa" && pl.tabId != null;
    if (plAtiva && (action === "next" || action === "previous")) {
      const rp = await plOp(action);
      reply(id, true, "", rp.tabId);
      return;
    }
    if (plAtiva && (tabId == null || tabId === pl.tabId)) {
      const rc = await controlYoutube(action, pl.tabId);
      reply(id, true, "", rc && rc.tabId != null ? rc.tabId : null);
      return;
    }
    const r = await controlYoutube(action, tabId);
    reply(id, true, "", r && r.tabId != null ? r.tabId : null);
  } catch (e) {
    reply(id, false, e && e.message ? e.message : String(e));
  }
}

// ===========================================================================
// PLAYLIST AUTÔNOMA (neo-core/docs/musica-playlist-ext-plan.md)
// ===========================================================================
//
// A fila do neo-core faz QUATRO saltos por faixa (página → desktop → core →
// desktop → extensão) e morre com o Neo fechado. Aqui a extensão recebe a lista
// inteira e toca sozinha: terminou a faixa, ela mesma navega a guia para a
// próxima. Sem LLM, sem servidor. O Neo só chama MÉTODOS (`plOp`: load, add,
// remove, clear, play, pause, resume, next, previous, move, repeat, status).
//
// Onde mora cada coisa, e por quê:
//   • o ESTADO em `chrome.storage.local` (`neoPlaylist`): o worker do MV3 morre
//     a qualquer hora e leva as variáveis junto;
//   • o MOTOR aqui, acordado pelo próprio aviso do vigia da página (que já é o
//     mesmo da fila do neo-core, em modo `local`);
//   • o RELÓGIO e o CHIP na página (`chip.js`), lendo o `<video>` direto — o
//     tempo ao vivo não passa por mensagem nenhuma.
//
// Só o worker ESCREVE a playlist; o chip lê do storage e pede ações por
// mensagem (validada: só vale vindo da guia da playlist).
//
// Posições para o Neo são 1-based (`posicao`); `indice` (0-based) e `item` (id)
// também valem.

const PL_KEY = "neoPlaylist";
const PL_PREFIXO = "pl:";
// Teto de itens (cabe folgado no storage.local).
const PL_MAX_ITENS = 200;
// Ritmo do laço que (re)instala vigia e chip e confere a guia.
const PL_LOOP_MS = 2000;
// Faixas seguidas sem tocar antes de desistir — senão uma lista de links
// quebrados vira um laço de navegação.
const PL_ERROS_SEGUIDOS_MAX = 3;
// Rede de segurança: navegou e a faixa não COMEÇOU (sem tela de erro, sem nada).
// Generoso de propósito — dois comerciais seguidos passam de 30 s.
const PL_SEM_INICIO_MS = 90000;
// "Anterior" com a faixa passada disto volta ao começo dela.
const PL_ANTERIOR_REINICIA_S = 3;
// A vigia da playlist vive o quanto a faixa durar (mix de 1 h é comum); o laço
// reinstala se ela expirar.
const PL_VIGIA_TTL_MS = 6 * 60 * 60 * 1000;
const PL_PROXIMAS_NO_RESUMO = 3;

// Espelho do storage. `undefined` = ainda não lido neste worker; `null` = não há.
let plCache = undefined;
// As operações são SERIALIZADAS: aviso do vigia, clique no chip e comando do Neo
// chegam juntos, e duas leituras-escritas cruzadas pulariam duas faixas.
// ⚠️ Função que roda DENTRO de `comPlaylist` não chama `comPlaylist` (trava).
let plTrava = Promise.resolve();
let plTimer = null;

async function plLer() {
  if (plCache !== undefined) return plCache;
  try {
    const g = await chrome.storage.local.get(PL_KEY);
    const pl = g && g[PL_KEY];
    plCache = pl && Array.isArray(pl.itens) ? pl : null;
  } catch {
    plCache = null;
  }
  return plCache;
}

async function plGravar(pl) {
  if (pl) {
    pl.rev = (pl.rev || 0) + 1;
    pl.atualizadaEm = Date.now();
  }
  plCache = pl;
  try {
    if (pl) await chrome.storage.local.set({ [PL_KEY]: pl });
    else await chrome.storage.local.remove(PL_KEY);
  } catch (e) {
    console.warn("[neo-music] playlist: não consegui gravar", e);
  }
  setBadge(wsOpen());
  scheduleReport();
  plChipNoInicio(!!(pl && pl.itens.length && pl.tabId != null));
}

// O chip PISCAVA a cada faixa: trocar de faixa é navegar a guia, o documento
// velho morre com o chip, e o novo só o recebia quando a página terminava de
// carregar ou no giro seguinte do laço (~1,5 s medido no Chrome). Enquanto há
// playlist, o `chip.js` fica registrado como content script em `document_start`
// das páginas de vídeo: ele monta com a primeira pintura da página nova. Numa
// guia que não é a da playlist ele pergunta "quem sou eu", vê que não é e some
// sem desenhar nada. Sem playlist, o registro sai.
const PL_CHIP_SCRIPT = "neo-playlist-chip";
let plChipRegistrado = null; // null = ainda não conferido neste worker

async function plChipNoInicio(ligar) {
  if (plChipRegistrado === ligar) return;
  try {
    const ja = await chrome.scripting.getRegisteredContentScripts({ ids: [PL_CHIP_SCRIPT] });
    if (ligar && !ja.length) {
      await chrome.scripting.registerContentScripts([
        {
          id: PL_CHIP_SCRIPT,
          matches: ["*://*.youtube.com/watch*"],
          js: ["chip.js"],
          runAt: "document_start",
          persistAcrossSessions: false,
        },
      ]);
    } else if (!ligar && ja.length) {
      await chrome.scripting.unregisterContentScripts({ ids: [PL_CHIP_SCRIPT] });
    }
    plChipRegistrado = ligar;
  } catch (e) {
    // Sem a API (navegador velho, teste): o laço continua injetando como antes.
    plChipRegistrado = null;
  }
}

function comPlaylist(fn) {
  const p = plTrava.then(async () => fn(await plLer()));
  plTrava = p.catch(() => {});
  return p;
}

const PL_ID_VIDEO = /^[A-Za-z0-9_-]{11}$/;

function plNovoId(prefixo) {
  return prefixo + Math.random().toString(36).slice(2, 8) + (Date.now() % 1296).toString(36);
}

function plTexto(v, max) {
  return typeof v === "string" ? v.replace(/\s+/g, " ").trim().slice(0, max) : "";
}

// Aceita id puro, watch?v=, youtu.be/, /shorts/, /embed/, /live/ e music.youtube.
function plVideoIdDe(raw) {
  const s = String(raw || "").trim();
  if (!s) return "";
  if (PL_ID_VIDEO.test(s)) return s;
  let u;
  try {
    u = new URL(s);
  } catch {
    return "";
  }
  let id = "";
  if (/(^|\.)youtu\.be$/.test(u.hostname)) id = u.pathname.slice(1).split("/")[0];
  else if (/(^|\.)youtube\.com$/.test(u.hostname)) {
    id = idsFromUrl(s).videoId;
    const m = u.pathname.match(/^\/(?:embed|live|v)\/([^/?#]+)/);
    if (!id && m) id = m[1];
  }
  return PL_ID_VIDEO.test(id) ? id : "";
}

function plItem(raw) {
  if (typeof raw === "string") raw = { url: raw };
  if (!raw || typeof raw !== "object") return null;
  const videoId = plVideoIdDe(raw.videoId || raw.url || raw.link || "");
  if (!videoId) return null;
  const dur = Number(raw.dur);
  return {
    id: plNovoId("i_"),
    videoId,
    titulo: plTexto(raw.titulo || raw.title, 200),
    canal: plTexto(raw.canal || raw.artista || raw.channel, 120),
    dur: Number.isFinite(dur) && dur > 0 ? Math.round(dur) : null,
    estado: "pendente",
    erro: null,
  };
}

// Converte a lista que veio do Neo. Item inválido é DESCARTADO e contado — a
// resposta diz quantos, para o Neo não anunciar 12 músicas quando entraram 10.
function plItens(lista) {
  const brutos = Array.isArray(lista) ? lista : [];
  const itens = [];
  for (const b of brutos) {
    const it = plItem(b);
    if (it) itens.push(it);
  }
  if (!itens.length) throw new Error("nenhum item válido (preciso de um link ou id de vídeo do YouTube)");
  return { itens, invalidos: brutos.length - itens.length };
}

function plRepetir(v) {
  return v === "tudo" || v === "uma" || v === "nao" ? v : null;
}

// `item` (id) > `posicao` (1-based) > `indice` (0-based) > `videoId`.
// `null` quando nada foi pedido; erro quando foi pedido algo que não existe.
function plAcharIndice(pl, args) {
  const n = pl.itens.length;
  let i = null;
  if (args.item != null && args.item !== "") {
    i = pl.itens.findIndex((x) => x.id === args.item);
    if (i < 0) throw new Error("esse item não está na playlist");
    return i;
  }
  if (args.posicao != null && args.posicao !== "") i = Number(args.posicao) - 1;
  else if (args.indice != null && args.indice !== "") i = Number(args.indice);
  else if (args.videoId) {
    const id = plVideoIdDe(args.videoId);
    i = pl.itens.findIndex((x) => x.videoId === id);
    if (i < 0) throw new Error("esse vídeo não está na playlist");
    return i;
  } else return null;
  if (!Number.isInteger(i) || i < 0 || i >= n) {
    throw new Error(n ? "posição fora da playlist (1 a " + n + ")" : "a playlist está vazia");
  }
  return i;
}

function plProximas(pl) {
  const out = [];
  for (let i = pl.pos + 1; i < pl.itens.length && out.length < PL_PROXIMAS_NO_RESUMO; i += 1) {
    if (pl.itens[i].estado !== "erro") out.push(pl.itens[i]);
  }
  return out;
}

// O que o Neo lê (no `result` e no snapshot de abas). `completo` traz a lista.
function plResumo(pl, completo = false) {
  if (!pl) return null;
  const atual = pl.itens[pl.pos] || null;
  const r = {
    id: pl.id,
    nome: pl.nome || "",
    estado: pl.estado,
    motivo: pl.motivo || "",
    posicao: atual ? pl.pos + 1 : 0,
    total: pl.itens.length,
    repetir: pl.repetir,
    tabId: pl.tabId == null ? null : pl.tabId,
    atual: atual
      ? {
          id: atual.id,
          titulo: atual.titulo,
          videoId: atual.videoId,
          dur: atual.dur,
          estado: atual.estado,
        }
      : null,
    proximas: plProximas(pl).map((i) => ({ titulo: i.titulo, videoId: i.videoId })),
  };
  if (completo) {
    r.itens = pl.itens.map((i, n) => ({
      posicao: n + 1,
      id: i.id,
      titulo: i.titulo,
      canal: i.canal,
      videoId: i.videoId,
      dur: i.dur,
      estado: i.estado,
      erro: i.erro || null,
    }));
  }
  return r;
}

async function plAbaViva(pl) {
  if (!pl || pl.tabId == null) return null;
  try {
    return await chrome.tabs.get(pl.tabId);
  } catch {
    return null;
  }
}

// A guia da playlist é UMA SÓ, como a da fila: a que ela já tem; senão o pin que
// veio do Neo (se for do YouTube); senão uma guia NOVA. Nunca a primeira guia do
// YouTube que aparecer — pode ser o vídeo que o usuário está vendo.
async function plEscolherAba(pl, { tabId = null, novaAba = false } = {}) {
  const viva = await plAbaViva(pl);
  if (viva) return viva;
  if (!novaAba && tabId != null) {
    try {
      const t = await chrome.tabs.get(tabId);
      if (t && /youtube\.com/.test(t.url || "")) return t;
    } catch {
      /* pin velho: abre guia nova */
    }
  }
  return null;
}

function plTituloLimpo(titulo) {
  return plTexto(String(titulo || "").replace(/^\(\d+\)\s*/, "").replace(/\s*-\s*YouTube( Music)?$/, ""), 200);
}

// Executa uma ação do player NA GUIA DA PLAYLIST, e só nela. Não usa o
// `controlYoutube`: o fallback dele (a primeira guia do YouTube) pausaria o
// vídeo do usuário quando a guia da playlist já foi fechada.
async function plPlayer(tabId, acao) {
  if (tabId == null) throw new Error("a playlist não tem guia aberta");
  try {
    await chrome.tabs.get(tabId);
  } catch {
    throw new Error("a guia da playlist foi fechada");
  }
  return aplicarNaAba(tabId, acao);
}

// Toca o item `idx`: marca, GRAVA e só então navega. A ordem importa: o
// `tabs.onUpdated` da navegação chega a qualquer momento e precisa encontrar a
// faixa nova — senão seria lido como "o usuário trocou de vídeo".
async function plTocar(pl, idx, { ativar = false, tabId = null, novaAba = false } = {}) {
  const item = pl.itens[idx];
  if (!item) throw new Error("posição fora da playlist");
  pl.despacho = (pl.despacho || 0) + 1;
  pl.pos = idx;
  pl.estado = "ativa";
  pl.motivo = "";
  item.estado = "tocando";
  item.erro = null;
  pl.faixa = {
    codigo: PL_PREFIXO + pl.despacho,
    itemId: item.id,
    videoId: item.videoId,
    desde: Date.now(),
    iniciou: false,
    confirmada: false,
  };
  const url = "https://www.youtube.com/watch?v=" + encodeURIComponent(item.videoId);
  const aba = await plEscolherAba(pl, { tabId, novaAba });
  if (aba) pl.tabId = aba.id;
  await plGravar(pl);
  if (aba) {
    await chrome.tabs.update(aba.id, ativar ? { active: true, url } : { url });
    if (ativar && aba.windowId != null) {
      try {
        await chrome.windows.update(aba.windowId, { focused: true });
      } catch {
        /* janela sumiu: a guia já foi navegada */
      }
    }
  } else {
    // Guia nova nasce ATIVA: o Chrome adia a mídia de uma guia de fundo que
    // nunca foi exibida, e a faixa não começaria.
    const nova = await chrome.tabs.create({ active: true, url });
    pl.tabId = nova && nova.id != null ? nova.id : null;
    await plGravar(pl);
  }
  plLigarLaco();
  return pl.tabId;
}

function plProximoIndice(pl, motivo) {
  const n = pl.itens.length;
  if (!n) return null;
  if (pl.repetir === "uma" && motivo === "fim" && pl.itens[pl.pos]) return pl.pos;
  for (let k = 1; k <= n; k += 1) {
    let i = pl.pos + k;
    if (i >= n) {
      if (pl.repetir !== "tudo") return null;
      i -= n;
    }
    if (pl.itens[i].estado !== "erro") return i;
  }
  return null;
}

// `motivo`: "fim" (acabou), "pular" (próxima) ou "erro".
async function plAvancar(pl, motivo) {
  const atual = pl.itens[pl.pos];
  if (atual && atual.estado === "tocando") {
    atual.estado = motivo === "fim" ? "tocada" : motivo === "erro" ? "erro" : "pulada";
  }
  const prox = plProximoIndice(pl, motivo);
  if (prox == null) {
    // A trava já pausou no fim; "próxima" na última pausa aqui.
    await plParar(pl, "fim da playlist", { pausar: motivo !== "fim" });
    return pl.tabId;
  }
  return plTocar(pl, prox);
}

async function plParar(pl, motivo, { pausar = false, solta = false } = {}) {
  const atual = pl.itens[pl.pos];
  // Interrompida no meio (guia fechada, parar): ela volta a ser a próxima.
  if (atual && atual.estado === "tocando") atual.estado = "pendente";
  const estavaAtiva = pl.estado === "ativa";
  pl.estado = "parada";
  pl.motivo = motivo;
  pl.faixa = null;
  await plGravar(pl);
  plDesligarLaco();
  if (estavaAtiva && pl.tabId != null) {
    if (pausar) {
      try {
        await plPlayer(pl.tabId, "pause");
      } catch {
        /* sem player para pausar (guia fechada, página sem vídeo) */
      }
    }
    // `solta` segura a trava até esta faixa acabar (o "limpar" não corta a
    // música no meio, mas também não a entrega ao autoplay).
    desarmarVigia(pl.tabId, { solta, playlist: true });
  }
}

// O usuário (ou outro dono) assumiu a guia: a playlist larga o player e NÃO
// briga por ele. Volta por "Retomar" no chip ou `play` do Neo.
async function plSoltar(pl, motivo) {
  const atual = pl.itens[pl.pos];
  if (atual && atual.estado === "tocando") atual.estado = "pendente";
  pl.estado = "solta";
  pl.motivo = motivo;
  pl.faixa = null;
  await plGravar(pl);
  plDesligarLaco();
  if (pl.tabId != null) desarmarVigia(pl.tabId, { playlist: true });
}

async function plErro(pl, motivo) {
  const atual = pl.itens[pl.pos];
  if (atual) {
    atual.estado = "erro";
    atual.erro = motivo;
  }
  pl.erros = (pl.erros || 0) + 1;
  console.warn("[neo-music] playlist: faixa", pl.pos + 1, "não tocou —", motivo);
  if (pl.erros >= PL_ERROS_SEGUIDOS_MAX) {
    await plParar(pl, PL_ERROS_SEGUIDOS_MAX + " faixas seguidas não tocaram", { pausar: true });
    return pl.tabId;
  }
  return plAvancar(pl, "erro");
}

// De onde "tocar" sem argumento retoma: a atual se ainda não terminou; senão a
// primeira pendente adiante; senão do começo (tudo tocado = tocar de novo).
function plIndiceParaRetomar(pl) {
  const n = pl.itens.length;
  const tocavel = (i) => pl.itens[i] && (pl.itens[i].estado === "pendente" || pl.itens[i].estado === "tocando");
  if (tocavel(pl.pos)) return pl.pos;
  for (let i = pl.pos + 1; i < n; i += 1) if (tocavel(i)) return i;
  for (let i = 0; i < n; i += 1) if (tocavel(i)) return i;
  for (const it of pl.itens) if (it.estado !== "erro") it.estado = "pendente";
  const primeira = pl.itens.findIndex((it) => it.estado !== "erro");
  return primeira >= 0 ? primeira : 0;
}

// ── o laço ──────────────────────────────────────────────────────────────────

function plLigarLaco() {
  if (plTimer) return;
  plTimer = setInterval(() => {
    plManter().catch((e) => console.warn("[neo-music] playlist: laço", e));
  }, PL_LOOP_MS);
}

function plDesligarLaco() {
  if (plTimer) clearInterval(plTimer);
  plTimer = null;
}

// Confere a guia, (re)instala vigia e chip, e pega a faixa que não abriu. Não
// decide o fim da faixa: isso é o aviso do vigia (`plDaVigia`).
function plManter() {
  return comPlaylist(async (pl) => {
    if (!pl || pl.estado !== "ativa" || !pl.faixa) {
      plDesligarLaco();
      return;
    }
    if (watchState) {
      await plParar(pl, "a fila do Neo assumiu o player");
      return;
    }
    const aba = await plAbaViva(pl);
    if (!aba) {
      await plParar(pl, "a guia da playlist foi fechada");
      return;
    }
    const f = pl.faixa;
    const atual = idsFromUrl(aba.url || "").videoId || "";
    if (atual !== f.videoId) {
      if (f.confirmada) await plSoltar(pl, "você trocou o vídeo");
      else if (Date.now() - f.desde > ARRIVAL_GRACE_MS) await plErro(pl, "a faixa não abriu");
      return;
    }
    if (!f.confirmada) {
      f.confirmada = true;
      await plGravar(pl);
    }
    await instalarVigia(aba.id, { codigo: f.codigo, videoId: f.videoId, local: true });
    plGarantirChip(aba.id);
    if (!f.iniciou && Date.now() - f.desde > PL_SEM_INICIO_MS) {
      await plErro(pl, "a faixa não começou a tocar");
    }
  });
}

// O chip é injetado SÓ na guia da playlist, e uma vez por documento.
async function plGarantirChip(tabId) {
  try {
    const res = await chrome.scripting.executeScript({
      target: { tabId },
      func: () => !!(window.__neoChip && window.__neoChip.vivo()),
    });
    if (res && res[0] && res[0].result === true) return;
    await chrome.scripting.executeScript({ target: { tabId }, files: ["chip.js"] });
  } catch {
    /* guia carregando ou sem permissão: o laço tenta de novo */
  }
}

// ── avisos do vigia ─────────────────────────────────────────────────────────

function plDaVigia(msg, tabId) {
  return comPlaylist(async (pl) => {
    const f = pl && pl.faixa;
    // Vigia de um despacho velho (a playlist já seguiu, parou ou foi trocada).
    if (!pl || pl.estado !== "ativa" || !f || f.codigo !== msg.codigo) {
      return { ok: false, desarmar: true };
    }
    if (tabId != null && pl.tabId !== tabId) return { ok: false, desarmar: true };
    const item = pl.itens[pl.pos];
    const dur = Number(msg.dur);
    let mudou = false;
    if (item && Number.isFinite(dur) && dur > 0 && item.dur !== Math.round(dur)) {
      item.dur = Math.round(dur);
      mudou = true;
    }
    switch (msg.evento) {
      case "faixa_iniciou": {
        f.iniciou = true;
        f.confirmada = true;
        pl.erros = 0;
        if (item && !item.titulo && tabId != null) {
          try {
            item.titulo = plTituloLimpo((await chrome.tabs.get(tabId)).title);
          } catch {
            /* sem título: o chip mostra o id */
          }
        }
        await plGravar(pl);
        return { ok: true };
      }
      case "faixa_terminou": {
        // Outro vídeo nesta guia: alguém trocou. Larga, não briga.
        if (msg.videoId && msg.videoId !== f.videoId) {
          await plSoltar(pl, "você trocou o vídeo");
          return { ok: true };
        }
        await plAvancar(pl, "fim");
        return { ok: true };
      }
      case "faixa_erro":
        await plErro(pl, "o YouTube não tocou esta faixa");
        return { ok: true };
      default:
        if (mudou) await plGravar(pl);
        return { ok: true };
    }
  });
}

// ── a guia ──────────────────────────────────────────────────────────────────

function plAoAtualizarAba(tabId, changeInfo) {
  if (plCache === undefined) {
    plLer().then(() => plAoAtualizarAba(tabId, changeInfo));
    return;
  }
  const pl = plCache;
  if (!pl || pl.tabId !== tabId || !changeInfo) return;
  if (changeInfo.url && pl.estado === "ativa") {
    comPlaylist(async (p) => {
      // Relido DENTRO da trava: um avanço enfileirado antes pode ter trocado a
      // faixa — e a navegação dele não é "o usuário trocou".
      const f = p && p.faixa;
      if (!p || p.estado !== "ativa" || !f || p.tabId !== tabId) return;
      const atual = idsFromUrl(changeInfo.url).videoId || "";
      if (atual === f.videoId) {
        if (!f.confirmada) {
          f.confirmada = true;
          await plGravar(p);
        }
        return;
      }
      if (f.confirmada) await plSoltar(p, "você trocou o vídeo");
    });
  }
  if (changeInfo.status === "complete" && pl.itens.length) {
    plGarantirChip(tabId);
    if (pl.estado === "ativa") plManter();
  }
}

function plAoFecharAba(tabId) {
  if (plCache === undefined) {
    plLer().then(() => plAoFecharAba(tabId));
    return;
  }
  if (!plCache || plCache.tabId !== tabId) return;
  comPlaylist(async (p) => {
    if (!p || p.tabId !== tabId) return;
    if (p.estado === "ativa") await plParar(p, "a guia da playlist foi fechada");
    p.tabId = null;
    await plGravar(p);
  });
}

// Outro dono vai tocar (a fila do neo-core): a playlist para e PAUSA.
function plCederPlayer(motivo) {
  if (!plCache || plCache.estado !== "ativa") return;
  comPlaylist(async (p) => {
    if (p && p.estado === "ativa") await plParar(p, motivo, { pausar: true });
  });
}

// "Toca X" avulso caiu em outra guia: a playlist para e pausa. Na guia dela,
// quem resolve é a navegação (`plAoAtualizarAba` → solta).
function plAposPlayAvulso(tabIdUsado) {
  comPlaylist(async (p) => {
    if (!p || p.estado !== "ativa" || p.tabId == null || p.tabId === tabIdUsado) return;
    await plParar(p, "o Neo tocou outra música", { pausar: true });
  });
}

// Worker recém-acordado: se a playlist estava tocando, o laço volta.
function plRetomarLaco() {
  plLer().then((pl) => {
    if (pl && pl.estado === "ativa") plLigarLaco();
    plChipNoInicio(!!(pl && pl.itens.length && pl.tabId != null));
  });
}

// ── os métodos ──────────────────────────────────────────────────────────────

const PL_OPS = {
  async load(pl, a) {
    const { itens, invalidos } = plItens(a.itens);
    const tocar = a.tocar !== false;
    if (a.modo === "acrescentar" && pl && pl.itens.length) {
      const cabem = Math.max(0, PL_MAX_ITENS - pl.itens.length);
      const novos = itens.slice(0, cabem);
      const primeiro = pl.itens.length;
      pl.itens.push(...novos);
      let tabId = pl.tabId;
      if (tocar && pl.estado !== "ativa" && novos.length) tabId = await plTocar(pl, primeiro, a);
      else await plGravar(pl);
      return { pl, tabId, extra: { adicionados: novos.length, invalidos, cortados: itens.length - novos.length } };
    }
    // Substituir: a playlist velha sai — mas a GUIA fica (uma guia só).
    const velha = pl;
    const nova = {
      v: 1,
      id: plNovoId("pl_"),
      nome: plTexto(a.nome, 120),
      tabId: velha ? velha.tabId : null,
      estado: "parada",
      motivo: "",
      pos: 0,
      repetir: plRepetir(a.repetir) || "nao",
      itens: itens.slice(0, PL_MAX_ITENS),
      faixa: null,
      erros: 0,
      despacho: velha ? velha.despacho || 0 : 0,
      criadaEm: Date.now(),
    };
    const comeco = plAcharIndice(nova, { posicao: a.comecarEm }) ?? 0;
    let tabId = nova.tabId;
    if (tocar) {
      tabId = await plTocar(nova, comeco, {
        ativar: a.ativar !== false,
        tabId: a.tabId,
        novaAba: !!a.novaAba,
      });
    } else {
      nova.pos = comeco;
      // Montar sem tocar não deixa a faixa velha órfã no fim.
      if (velha && velha.estado === "ativa" && velha.tabId != null) {
        desarmarVigia(velha.tabId, { solta: true, playlist: true });
      }
      await plGravar(nova);
      plDesligarLaco();
    }
    return {
      pl: nova,
      tabId,
      extra: { adicionados: nova.itens.length, invalidos, cortados: itens.length - nova.itens.length },
    };
  },

  async add(pl, a) {
    // Sem playlist (ou vazia): "adiciona X" vira "toca X" — e a guia de antes
    // continua sendo a da playlist.
    if (!pl || (!pl.itens.length && pl.estado !== "ativa")) {
      return PL_OPS.load(pl, { ...a, modo: "substituir", tocar: a.tocar !== false });
    }
    const { itens, invalidos } = plItens(a.itens);
    const cabem = Math.max(0, PL_MAX_ITENS - pl.itens.length);
    const novos = itens.slice(0, cabem);
    let em = pl.itens.length;
    if (a.onde === "proxima") em = Math.min(pl.pos + 1, pl.itens.length);
    else if (a.onde != null && a.onde !== "fim") {
      const p = Number(a.onde);
      if (!Number.isInteger(p) || p < 1) throw new Error("`onde` é fim, proxima ou uma posição (1…)");
      em = Math.min(p - 1, pl.itens.length);
    }
    pl.itens.splice(em, 0, ...novos);
    if (em <= pl.pos && pl.itens.length > novos.length) pl.pos += novos.length;
    let tabId = pl.tabId;
    if (a.tocar === true && novos.length) tabId = await plTocar(pl, em, a);
    else await plGravar(pl);
    return { pl, tabId, extra: { adicionados: novos.length, invalidos, cortados: itens.length - novos.length } };
  },

  async remove(pl, a) {
    if (!pl || !pl.itens.length) throw new Error("não há playlist");
    const idx = plAcharIndice(pl, a);
    if (idx == null) throw new Error("diga qual item tirar (item, posicao ou indice)");
    const eraAtual = idx === pl.pos;
    const [removido] = pl.itens.splice(idx, 1);
    if (idx < pl.pos) pl.pos -= 1;
    const tocando = eraAtual && pl.estado === "ativa";
    if (!pl.itens.length) {
      pl.pos = 0;
      if (tocando) await plParar(pl, "playlist vazia", { pausar: true });
      else await plGravar(pl);
      return { pl, tabId: pl.tabId, extra: { removido: removido.titulo || removido.videoId } };
    }
    if (tocando) {
      // A que estava tocando saiu: toca a que ficou no lugar dela.
      pl.pos = idx - 1;
      const prox = plProximoIndice(pl, "pular");
      pl.pos = Math.max(0, Math.min(idx, pl.itens.length - 1));
      if (prox == null) await plParar(pl, "fim da playlist", { pausar: true });
      else await plTocar(pl, prox);
    } else {
      pl.pos = Math.max(0, Math.min(pl.pos, pl.itens.length - 1));
      await plGravar(pl);
    }
    return { pl, tabId: pl.tabId, extra: { removido: removido.titulo || removido.videoId } };
  },

  async clear(pl, a) {
    if (!pl) return { pl: null, tabId: null };
    if (pl.estado === "ativa") await plParar(pl, "playlist limpa", { pausar: a.parar === true, solta: a.parar !== true });
    pl.itens = [];
    pl.pos = 0;
    pl.estado = "parada";
    pl.motivo = "playlist limpa";
    pl.faixa = null;
    await plGravar(pl);
    return { pl, tabId: pl.tabId };
  },

  async play(pl, a) {
    if (!pl || !pl.itens.length) throw new Error("não há playlist para tocar");
    let idx = plAcharIndice(pl, a);
    if (idx == null) {
      if (pl.estado === "ativa") {
        const r = await plPlayer(pl.tabId, "resume");
        return { pl, tabId: r.tabId };
      }
      idx = plIndiceParaRetomar(pl);
    }
    const atual = pl.itens[pl.pos];
    if (atual && atual.estado === "tocando" && idx !== pl.pos) atual.estado = "pulada";
    const tabId = await plTocar(pl, idx, { ativar: a.ativar === true, tabId: a.tabId, novaAba: !!a.novaAba });
    return { pl, tabId };
  },

  async pause(pl) {
    if (!pl || pl.estado !== "ativa") throw new Error("a playlist não está tocando");
    const r = await plPlayer(pl.tabId, "pause");
    return { pl, tabId: r.tabId };
  },

  async resume(pl, a) {
    if (!pl || !pl.itens.length) throw new Error("não há playlist para retomar");
    if (pl.estado !== "ativa") return PL_OPS.play(pl, {});
    const r = await plPlayer(pl.tabId, "resume");
    return { pl, tabId: r.tabId };
  },

  async next(pl) {
    if (!pl || !pl.itens.length) throw new Error("não há playlist");
    if (pl.estado !== "ativa") {
      const prox = plProximoIndice(pl, "pular");
      if (prox == null) throw new Error("não há próxima na playlist");
      const tabId = await plTocar(pl, prox);
      return { pl, tabId };
    }
    const tabId = await plAvancar(pl, "pular");
    return { pl, tabId };
  },

  async previous(pl) {
    if (!pl || !pl.itens.length) throw new Error("não há playlist");
    if (pl.estado === "ativa") {
      let tempo = 0;
      try {
        tempo = (await plPlayer(pl.tabId, "tempo")).tempo || 0;
      } catch {
        /* sem leitura de tempo: vai para a anterior */
      }
      if (tempo > PL_ANTERIOR_REINICIA_S) {
        const r = await plPlayer(pl.tabId, "restart");
        return { pl, tabId: r.tabId };
      }
    }
    const atual = pl.itens[pl.pos];
    if (atual && atual.estado === "tocando") atual.estado = "pendente";
    const tabId = await plTocar(pl, Math.max(0, pl.pos - 1));
    return { pl, tabId };
  },

  async move(pl, a) {
    if (!pl || !pl.itens.length) throw new Error("não há playlist");
    const de = plAcharIndice(pl, a);
    if (de == null) throw new Error("diga qual item mover");
    const para = Number(a.para) - 1;
    if (!Number.isInteger(para) || para < 0 || para >= pl.itens.length) {
      throw new Error("`para` é a posição nova (1 a " + pl.itens.length + ")");
    }
    const atualId = pl.itens[pl.pos] && pl.itens[pl.pos].id;
    const [it] = pl.itens.splice(de, 1);
    pl.itens.splice(para, 0, it);
    pl.pos = Math.max(0, pl.itens.findIndex((x) => x.id === atualId));
    await plGravar(pl);
    return { pl, tabId: pl.tabId };
  },

  async repeat(pl, a) {
    if (!pl) throw new Error("não há playlist");
    const modo = plRepetir(a.modo);
    if (!modo) throw new Error("repetir: nao, tudo ou uma");
    pl.repetir = modo;
    await plGravar(pl);
    return { pl, tabId: pl.tabId };
  },

  async status(pl) {
    return { pl, tabId: pl ? pl.tabId : null };
  },
};

// Porta única dos métodos: WS (Neo), chip, popup e console do worker.
async function plOp(op, args = {}) {
  const fn = Object.prototype.hasOwnProperty.call(PL_OPS, op) ? PL_OPS[op] : null;
  if (!fn) throw new Error("operação de playlist desconhecida: " + op);
  return comPlaylist(async (pl) => {
    const r = await fn(pl, args || {});
    const final = r.pl === undefined ? plCache : r.pl;
    return {
      tabId: r.tabId == null ? null : r.tabId,
      playlist: plResumo(final, op === "status" || args.completo === true),
      ...(r.extra || {}),
    };
  });
}

// Atalho para o console do service worker:
//   playlist("load", { itens: ["dQw4w9WgXcQ", "https://youtu.be/kJQP7kiw5Fk"] })
//   playlist("next") · playlist("status")
function playlist(op, args) {
  return plOp(op, args).then(
    (r) => {
      console.log("[neo-music] playlist", op, r);
      return r;
    },
    (e) => {
      console.warn("[neo-music] playlist", op, "falhou:", e.message);
      throw e;
    }
  );
}

// `{"type":"playlist","id":…,"op":…}` vindo do Neo Desktop. A resposta é o
// `result` de sempre, com o resumo da playlist junto.
async function handlePlaylist(msg) {
  const { id } = msg;
  let r = null;
  let erro = "";
  try {
    r = await plOp(String(msg.op || ""), msg);
  } catch (e) {
    erro = e && e.message ? e.message : String(e);
  }
  if (!wsOpen()) return;
  ws.send(
    JSON.stringify({
      type: "result",
      id,
      success: !erro,
      error: erro,
      tabId: r ? r.tabId : null,
      playlist: r ? r.playlist : null,
      ...(r && r.adicionados != null ? { adicionados: r.adicionados, invalidos: r.invalidos, cortados: r.cortados } : {}),
    })
  );
}

// Pedidos do chip. Só valem vindos da GUIA da playlist — o chip só existe lá, e
// nenhuma outra guia tem por que mandar nisso.
const PL_OPS_DO_CHIP = new Set(["play", "pause", "resume", "next", "previous", "remove", "clear", "repeat", "move"]);

async function plDoChip(msg, sender) {
  const tabId = sender && sender.tab ? sender.tab.id : null;
  if (msg.op === "quem") return { ok: true, tabId };
  const pl = await plLer();
  if (!pl || tabId == null || pl.tabId !== tabId) {
    return { ok: false, error: "esta guia não é a da playlist" };
  }
  if (!PL_OPS_DO_CHIP.has(msg.op)) return { ok: false, error: "operação não permitida" };
  const r = await plOp(msg.op, {
    item: typeof msg.item === "string" ? msg.item : undefined,
    para: msg.para,
    modo: msg.modo,
    parar: msg.parar === true,
  });
  return { ok: true, playlist: r.playlist };
}

async function connect() {
  if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) {
    return;
  }
  if (!extToken) await carregarToken();
  if (!extToken) {
    // Sem credencial não adianta tentar: o handshake seria recusado e o
    // backoff esconderia o motivo real atrás de "desconectado".
    ultimoMotivo = "sem_token";
    console.warn(
      "[neo-music] sem token da ponte — abra o popup e cole o token que aparece " +
        "na aba Dispositivos do Neo Desktop",
    );
    setBadge(false);
    scheduleReconnect();
    return;
  }
  try {
    ws = new WebSocket(WS_BASE + "?token=" + encodeURIComponent(extToken));
  } catch (e) {
    scheduleReconnect();
    return;
  }
  ws.onopen = () => {
    // A VERSÃO no log de conexão: o deploy desta extensão é manual (recarregar
    // em chrome://extensions), e sem isto não há como saber, olhando o console,
    // se o navegador está com o código novo ou com o de duas semanas atrás.
    let versao = "?";
    try {
      versao = chrome.runtime.getManifest().version;
    } catch {
      /* manifest indisponível: o log vale do mesmo jeito */
    }
    console.log("[neo-music] connected to Neo Desktop — extensão v" + versao);
    ultimoMotivo = null;
    reconnectDelay = RECONNECT_MIN_MS;
    setBadge(true);
    // Primeiro os avisos que ficaram na mão (ver `enviarMediaEvent`): a fila
    // está esperando por eles, o snapshot não.
    drenarPendentes();
    reportTabs();
  };
  ws.onmessage = (ev) => {
    let msg;
    try {
      msg = JSON.parse(ev.data);
    } catch {
      return;
    }
    if (msg && msg.type === "command") handleCommand(msg);
    else if (msg && msg.type === "playlist") handlePlaylist(msg);
    else if (msg && msg.type === "watch") startWatch(msg.tabId, msg.videoId, msg.codigo);
    else if (msg && msg.type === "unwatch") stopWatch({ solta: true });
    else if (msg && msg.type === "pair_code") redimirCodigo(msg);
    else if (msg && msg.type === "pair_denied") {
      SURF.ultimoErro = msg.reason || "pareamento não autorizado";
      console.warn("[neo-surface] pareamento recusado:", SURF.ultimoErro);
    }
  };
  ws.onclose = (ev) => {
    ws = null;
    setBadge(false);
    // Handshake recusado chega como close anormal SEM ter aberto. O navegador não
    // entrega o status HTTP, então o mais honesto que dá para dizer é "o token
    // pode estar errado" — e só quando nunca abriu.
    if (ultimoMotivo !== "sem_token" && ev && ev.code === 1006) {
      ultimoMotivo = "recusado";
    }
    scheduleReconnect();
  };
  ws.onerror = () => {
    try {
      ws.close();
    } catch {
      /* noop */
    }
  };
}

// ===========================================================================
// SUPERFÍCIE DO NEO-CORE (neo-core/docs/browser-surface-plan.md)
// ===========================================================================
//
// Além de ser a ponte do desktop, esta extensão pode ser um **dispositivo
// pareado do neo-core**: um segundo canal, direto, que continua de pé com o
// Neo Desktop FECHADO.
//
// Por que isso importa: hoje, pedido que não vem do desktop (painel, celular)
// cai no navegador do SERVIDOR — IP de datacenter, que loja brasileira bloqueia.
// Com esta conexão, o core sabe quais abas estão abertas aqui e pode dirigir
// este navegador de qualquer canal.
//
// O que declaramos saber fazer, hoje, é só `tabs` — ler abas. Ação de navegação
// (`click`, `fill`, …) é o vocabulário `browser.*`, que continua sendo executado
// pelo Neo Desktop; o core sabe disso pela declaração e recusa com mensagem
// própria em vez de tentar e falhar. Ver §13.3 do plano.
//
// O pareamento é de UM CLIQUE e o consentimento é um DIÁLOGO NATIVO do desktop:
// pedimos pela ponte (`pair_request`), você autoriza na janela do app, e o
// desktop devolve um código estampado com a máquina dele (`pair_code`). Não
// existe endpoint local que emita credencial — se existisse, qualquer aba
// alcançaria.

const SURF = {
  ws: null,
  reconnectDelay: RECONNECT_MIN_MS,
  ultimoErro: null,
};

async function surfaceState() {
  try {
    const g = await chrome.storage.local.get([
      "neoSurfaceToken",
      "neoSurfaceDeviceId",
      "neoCoreUrl",
    ]);
    return {
      token: typeof g.neoSurfaceToken === "string" ? g.neoSurfaceToken : "",
      deviceId: typeof g.neoSurfaceDeviceId === "string" ? g.neoSurfaceDeviceId : "",
      // O core mora atrás do TÚNEL na máquina dele. Configurável desde o dia um
      // para que apontar para uma entrada pública (quando existir) seja config,
      // não reescrita.
      coreUrl: typeof g.neoCoreUrl === "string" && g.neoCoreUrl ? g.neoCoreUrl : "http://127.0.0.1:8000",
    };
  } catch {
    return { token: "", deviceId: "", coreUrl: "http://127.0.0.1:8000" };
  }
}

function nomeDoNavegador() {
  const ua = navigator.userAgent || "";
  if (/Edg\//.test(ua)) return "Edge";
  if (/OPR\//.test(ua)) return "Opera";
  if (/Brave/.test(ua)) return "Brave";
  if (/Firefox\//.test(ua)) return "Firefox";
  if (/Chrome\//.test(ua)) return "Chrome";
  return "Navegador";
}

/** Pede o pareamento ao desktop pela ponte. O desktop mostra o diálogo. */
function pedirPareamento() {
  if (!wsOpen()) {
    SURF.ultimoErro = "o Neo Desktop precisa estar aberto para autorizar";
    return false;
  }
  ws.send(JSON.stringify({ type: "pair_request", browser: nomeDoNavegador() }));
  SURF.ultimoErro = null;
  return true;
}

/** Troca o código por um token de device e guarda. */
async function redimirCodigo(msg) {
  const coreUrl = (msg.core_url || "").replace(/\/$/, "") || "http://127.0.0.1:8000";
  const { deviceId: existente } = await surfaceState();
  // Um device_id estável por perfil de navegador, como o desktop guarda o dele
  // em disco. Reusar o mesmo em re-pareamento ROTACIONA o token no core em vez
  // de criar uma linha nova a cada vez.
  const deviceId = existente || crypto.randomUUID();

  const corpo = {
    code: String(msg.code || ""),
    device_id: deviceId,
    device_type: "neo-browser-ext",
    model: nomeDoNavegador(),
    os_platform: navigator.platform || "unknown",
    os_version: "",
    client_version: chrome.runtime.getManifest().version,
    display_name: msg.sugestao_nome || nomeDoNavegador(),
    // O que esta superfície sabe fazer. Declarar MENOS é o erro barato: o core
    // trata quem não declara como a mais pobre, e prometer o que não se faz é o
    // modo de falha que a declaração existe para matar.
    capabilities: {
      browser_local: true,
      browser_headless: false,
      primitives: { tabs: true, eval: false, cdp: false },
    },
  };

  try {
    const res = await fetch(`${coreUrl}/api/v1/devices/pair`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(corpo),
    });
    if (!res.ok) {
      SURF.ultimoErro = `o neo-core recusou o pareamento (${res.status})`;
      return;
    }
    const data = await res.json();
    await chrome.storage.local.set({
      neoSurfaceToken: data.device_token || "",
      neoSurfaceDeviceId: data.device_id || deviceId,
      neoCoreUrl: coreUrl,
    });
    console.log(
      "[neo-surface] pareada como",
      data.display_name || corpo.display_name,
      "- host:",
      data.host_device_id || "(sem vínculo)",
    );
    SURF.ultimoErro = null;
    conectarSuperficie();
  } catch (e) {
    SURF.ultimoErro = `não alcancei o neo-core: ${e && e.message ? e.message : e}`;
  }
}

/** Abre (ou reabre) o canal de controle com o core. */
async function conectarSuperficie() {
  if (SURF.ws && (SURF.ws.readyState === WebSocket.OPEN || SURF.ws.readyState === WebSocket.CONNECTING)) {
    return;
  }
  const { token, deviceId, coreUrl } = await surfaceState();
  if (!token || !deviceId) return; // não pareada: silêncio, não erro

  const base = coreUrl.replace(/^http/, "ws").replace(/\/$/, "");
  const url =
    `${base}/api/v1/ws/devices/control/${encodeURIComponent(deviceId)}` +
    `?token=${encodeURIComponent(token)}`;
  try {
    SURF.ws = new WebSocket(url);
  } catch (e) {
    agendarReconexaoSuperficie();
    return;
  }

  SURF.ws.onopen = () => {
    console.log("[neo-surface] canal aberto com o neo-core");
    SURF.reconnectDelay = RECONNECT_MIN_MS;
    SURF.ultimoErro = null;
    // `hello` primeiro: é ele que diz ao core o que esta superfície sabe fazer.
    SURF.ws.send(
      JSON.stringify({
        type: "hello",
        surface: {
          provider: "extension",
          engine: nomeDoNavegador(),
          primitives: { tabs: true, eval: false, cdp: false, screenshot: false },
        },
      }),
    );
    empurrarAbas();
  };

  SURF.ws.onmessage = async (ev) => {
    let msg;
    try {
      msg = JSON.parse(ev.data);
    } catch {
      return;
    }
    // O envelope do canal é {id, action, args}. Nada do vocabulário `browser.*`
    // é implementado aqui ainda: responder `ok:false` com o motivo é honesto e
    // é o que o core espera — ele já recusa antes de chegar aqui, pela
    // declaração, mas a rede de segurança vale.
    if (msg && msg.id) {
      SURF.ws.send(
        JSON.stringify({
          id: msg.id,
          ok: false,
          error:
            "esta superfície só reporta abas; ação de navegação precisa do Neo Desktop aberto nesta máquina",
        }),
      );
    }
  };

  SURF.ws.onclose = (ev) => {
    SURF.ws = null;
    // 4401 = o core não reconhece mais este token (device removido). Insistir
    // seria o ciclo de reconexão infinita; apagar o token local é o certo.
    if (ev && ev.code === 4401) {
      console.warn("[neo-surface] token recusado — despareando");
      chrome.storage.local.remove(["neoSurfaceToken", "neoSurfaceDeviceId"]);
      SURF.ultimoErro = "o Neo removeu este navegador — pareie de novo";
      return;
    }
    agendarReconexaoSuperficie();
  };

  SURF.ws.onerror = () => {
    try {
      SURF.ws.close();
    } catch {
      /* noop */
    }
  };
}

function agendarReconexaoSuperficie() {
  setTimeout(conectarSuperficie, SURF.reconnectDelay);
  SURF.reconnectDelay = Math.min(SURF.reconnectDelay * 2, RECONNECT_MAX_MS);
}

function superficieAberta() {
  return !!SURF.ws && SURF.ws.readyState === WebSocket.OPEN;
}

/** Empurra o snapshot de abas para o core (§7 do plano). */
async function empurrarAbas() {
  if (!superficieAberta()) return;
  try {
    const tabs = await collectTabs();
    SURF.ws.send(JSON.stringify({ type: "tabs", tabs }));
  } catch (e) {
    console.warn("[neo-surface] empurrarAbas falhou", e);
  }
}

function scheduleReconnect() {
  setTimeout(connect, reconnectDelay);
  reconnectDelay = Math.min(reconnectDelay * 2, RECONNECT_MAX_MS);
}

// Re-report when the set of tabs changes (debounced).
chrome.tabs.onUpdated.addListener(scheduleReport);
// A aba observada navegou: reinstala o vigia (documento novo) ou reporta que a
// faixa trocou sem ser por nós. Ver `vigiarNavegacao`.
chrome.tabs.onUpdated.addListener(vigiarNavegacao);
// A guia da playlist: navegou (solta / reinstala chip e vigia) ou fechou (para).
chrome.tabs.onUpdated.addListener(plAoAtualizarAba);
chrome.tabs.onRemoved.addListener(plAoFecharAba);
chrome.tabs.onActivated.addListener(scheduleReport);
chrome.tabs.onRemoved.addListener(scheduleReport);
chrome.tabs.onCreated.addListener(scheduleReport);

// Keepalive: periodically wake the worker and ensure the socket is up.
chrome.alarms.create("neo-music-keepalive", { periodInMinutes: 0.4 });
chrome.alarms.onAlarm.addListener((a) => {
  if (a.name !== "neo-music-keepalive") return;
  if (!wsOpen()) connect();
  else reportTabs();
  // O canal do core tem o MESMO problema do service worker efêmero: ele morre no
  // reciclo. Mesmo keepalive, mesma razão.
  if (!superficieAberta()) conectarSuperficie();
  else empurrarAbas();
  // O worker pode ter sido reciclado desde o `watch` e levado o `setInterval`
  // junto: re-arma o laço da vigia. (O vigia da PÁGINA continua lá — é ele que
  // segura o autoplay enquanto isto aqui não existe.)
  if (watchState && !watchTimer) {
    watchTimer = setInterval(manterVigia, WATCH_LOOP_MS);
    manterVigia();
  }
  // Mesma coisa para a playlist autônoma.
  if (!plTimer) plRetomarLaco();
});

// Status API for the popup UI.
chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  // O vigia da página. Resposta SÍNCRONA de propósito: é ela que manda um vigia
  // órfão se desarmar.
  if (msg && msg.type === "neo-vigia") {
    const r = receberDaVigia(msg, sender);
    // Vigia da playlist: o motor responde depois de ler o estado guardado.
    if (r && typeof r.then === "function") {
      r.then(sendResponse, () => sendResponse({ ok: false }));
      return true;
    }
    sendResponse(r);
    return;
  }
  // O chip da playlist (chip.js), de dentro da guia dela.
  if (msg && msg.type === "neo-chip") {
    plDoChip(msg, sender).then(sendResponse, (e) =>
      sendResponse({ ok: false, error: e && e.message ? e.message : String(e) })
    );
    return true;
  }
  // Popup: os mesmos métodos que o Neo usa (o "Testar playlist" e os botões).
  if (msg && msg.type === "playlistOp") {
    plOp(String(msg.op || ""), msg.args || {}).then(
      (r) => sendResponse({ ok: true, ...r }),
      (e) => sendResponse({ ok: false, error: e && e.message ? e.message : String(e) })
    );
    return true;
  }
  if (msg && msg.type === "getStatus") {
    Promise.all([collectTabs(), plLer()]).then(([tabs, pl]) => {
      sendResponse({
        playlist: plResumo(pl),
        connected: wsOpen(),
        connecting: !!ws && ws.readyState === WebSocket.CONNECTING,
        wsUrl: WS_URL,
        hasToken: !!extToken,
        motivo: wsOpen() ? null : ultimoMotivo,
        tabs,
        // Quando existe, esta aba está sendo dirigida pelo neo-core (fila).
        watch: watchState
          ? {
              tabId: watchState.tabId,
              videoId: watchState.videoId,
              codigo: watchState.codigo,
              fase: watchState.fase,
            }
          : null,
      });
    });
    return true; // keep the message channel open for the async response
  }
  if (msg && msg.type === "surfaceStatus") {
    surfaceState().then((s) =>
      sendResponse({
        pareada: !!s.token,
        conectada: superficieAberta(),
        coreUrl: s.coreUrl,
        erro: SURF.ultimoErro,
      }),
    );
    return true; // async
  }
  if (msg && msg.type === "surfacePair") {
    const ok = pedirPareamento();
    sendResponse({ ok, erro: SURF.ultimoErro });
    return;
  }
  if (msg && msg.type === "surfaceUnpair") {
    chrome.storage.local.remove(["neoSurfaceToken", "neoSurfaceDeviceId"]).then(() => {
      try {
        if (SURF.ws) SURF.ws.close();
      } catch {
        /* noop */
      }
      SURF.ws = null;
      SURF.ultimoErro = null;
      sendResponse({ ok: true });
    });
    return true; // async
  }
  if (msg && msg.type === "reconnect") {
    try {
      if (ws) ws.close();
    } catch {
      /* noop */
    }
    ws = null;
    reconnectDelay = RECONNECT_MIN_MS;
    connect();
    sendResponse({ ok: true });
  }
  // Colar o token vindo do Neo Desktop. Guarda, limpa o motivo antigo e reconecta
  // na hora — sem isso o usuário cola e fica olhando "desconectado" até o próximo
  // backoff, que chega a 15s.
  if (msg && msg.type === "setToken") {
    const valor = typeof msg.token === "string" ? msg.token.trim() : "";
    chrome.storage.local
      .set({ neoExtToken: valor })
      .then(() => {
        extToken = valor || null;
        ultimoMotivo = null;
        try {
          if (ws) ws.close();
        } catch {
          /* noop */
        }
        ws = null;
        reconnectDelay = RECONNECT_MIN_MS;
        connect();
        sendResponse({ ok: true, hasToken: !!extToken });
      })
      .catch((e) => sendResponse({ ok: false, error: String(e) }));
    return true; // async response
  }

  if (msg && msg.type === "testPlay") {
    // Self-test: run the play path directly (bypasses neo-core/desktop) to prove
    // the extension can put a video in the YouTube tab on its own.
    playYoutube(msg.videoId || "dQw4w9WgXcQ", false)
      .then((r) => sendResponse({ ok: true, reused: r.reused }))
      .catch((e) =>
        sendResponse({ ok: false, error: e && e.message ? e.message : String(e) })
      );
    return true; // async response
  }
});

chrome.runtime.onStartup.addListener(connect);
chrome.runtime.onInstalled.addListener(connect);
// Navegador reaberto com a playlist "tocando": a guia dela não existe mais (ids
// de guia não sobrevivem ao reinício). Ela fica PARADA, esperando um "toca".
chrome.runtime.onStartup.addListener(() => {
  comPlaylist(async (p) => {
    if (!p) return;
    if (p.estado === "ativa") await plParar(p, "o navegador foi reiniciado");
    p.tabId = null;
    await plGravar(p);
  });
});

// Connect as soon as the worker spins up.
setBadge(false);
connect();
// O canal do core é independente da ponte: ele sobe mesmo com o Neo Desktop
// fechado, que é o ponto inteiro dele.
conectarSuperficie();
// A playlist não depende de nenhum dos dois: com o worker de pé, ela segue.
plRetomarLaco();
