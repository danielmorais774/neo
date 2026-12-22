// Testa a PLAYLIST AUTÔNOMA sem navegador: `node scripts/testar-playlist.mjs`
//
// O `background.js` roda de verdade (num VM) contra um navegador dublado que tem
// o que a playlist usa: guias que NAVEGAM (cada navegação troca o documento e
// mata o vigia de dentro dele), páginas do YouTube com um <video> que toca num
// relógio virtual, `chrome.storage` que serializa (como o de verdade) e a
// mensageria página ↔ worker, inclusive a resposta assíncrona.
//
// O vigia injetado e o `applyMediaAction` rodam DENTRO da página dublada — é a
// mesma função do background, serializada como o `executeScript` faz.
//
// O que ele NÃO cobre (só o navegador cobre): o DOM real do YouTube, a política
// de autoplay do Chrome, o ciclo de vida real do service worker e o `chip.js`
// (aqui só se confere que ele foi injetado, e onde).

import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import vm from "node:vm";

const aqui = dirname(fileURLToPath(import.meta.url));
const fonte = readFileSync(join(aqui, "..", "background.js"), "utf8");

let falhas = 0;
let passes = 0;
function ok(nome, cond, detalhe = "") {
  if (cond) {
    passes += 1;
    console.log(`  ok   ${nome}`);
  } else {
    falhas += 1;
    console.log(`  FALHA ${nome}${detalhe ? " — " + detalhe : ""}`);
  }
}
function eq(nome, got, esperado) {
  ok(nome, got === esperado, `esperado ${JSON.stringify(esperado)}, veio ${JSON.stringify(got)}`);
}

const DUR = 20; // segundos de cada faixa dublada: curto, para o teste andar rápido
const url = (id) => "https://www.youtube.com/watch?v=" + id;
const vid = (u) => {
  try {
    return new URL(u).searchParams.get("v") || "";
  } catch {
    return "";
  }
};
// ids de 11 caracteres, como os do YouTube
const A = "AAAAAAAAAAA";
const B = "BBBBBBBBBBB";
const C = "CCCCCCCCCCC";
const D = "DDDDDDDDDDD";
const E = "EEEEEEEEEEE";
const RUIM1 = "RUIM0000001";
const RUIM2 = "RUIM0000002";
const RUIM3 = "RUIM0000003";
const USUARIO = "USUARIO0001";

// ── relógio único para worker e páginas ────────────────────────────────────

function criarRelogio() {
  const r = { agora: 1e12, timers: [], seq: 0 };
  r.marcar = (dono, fn, ms, repete) => {
    const id = ++r.seq;
    const passo = Math.max(1, ms || 1);
    r.timers.push({ id, dono, fn, ms: passo, proximo: r.agora + passo, repete });
    return id;
  };
  r.clear = (id) => {
    r.timers = r.timers.filter((t) => t.id !== id);
  };
  r.matar = (dono) => {
    r.timers = r.timers.filter((t) => t.dono !== dono);
  };
  r.disparar = () => {
    for (const t of r.timers.slice()) {
      if (t.proximo > r.agora || !r.timers.includes(t)) continue;
      if (t.repete) t.proximo = r.agora + t.ms;
      else r.clear(t.id);
      try {
        t.fn();
      } catch (e) {
        console.log("  (timer explodiu:", e.message, ")");
      }
    }
  };
  return r;
}

// ── o navegador ────────────────────────────────────────────────────────────

function criarNavegador() {
  const relogio = criarRelogio();
  const nav = {
    relogio,
    abas: new Map(),
    proximoId: 100,
    criadas: [],
    navegacoes: [],
    chips: [],
    // `videos[id]` = { indisponivel: true } para a tela de erro do player
    videos: {},
    storage: { neoExtToken: "teste" },
    seqPag: 0,
    // registrados pelo worker VIVO (trocados quando ele "morre")
    onUpdated: [],
    onRemoved: [],
    onStartup: [],
    listenerMsg: null,
  };

  const publica = (a) => ({
    id: a.id,
    url: a.url,
    title: a.title,
    windowId: 1,
    active: !!a.active,
    status: a.status,
    discarded: false,
    audible: !!(a.pagina && a.pagina.video && !a.pagina.video.paused),
    mutedInfo: { muted: false },
  });

  const disparaAtualizou = (aba, info) => {
    for (const f of nav.onUpdated.slice()) f(aba.id, info, publica(aba));
  };

  // Navegação de verdade: documento NOVO. O vigia e o chip do anterior morrem.
  nav.carregar = (aba, destino) => {
    if (aba.pagina) {
      aba.pagina.viva = false;
      relogio.matar(aba.pagina.dono);
    }
    aba.url = destino;
    aba.title = "Música " + vid(destino) + " - YouTube";
    aba.status = "loading";
    aba.pagina = criarPagina(nav, aba);
    // Como no Chrome: os eventos chegam DEPOIS de o `update` voltar.
    setImmediate(() => {
      disparaAtualizou(aba, { url: destino, status: "loading" });
      aba.status = "complete";
      disparaAtualizou(aba, { status: "complete" });
    });
  };

  // O usuário clica noutro vídeo DENTRO da página (SPA): mesma página, mesmo
  // <video> reaproveitado, URL nova.
  nav.navegarSpa = (tabId, videoId) => {
    const aba = nav.abas.get(tabId);
    aba.url = url(videoId);
    aba.title = "Vídeo " + videoId + " - YouTube";
    const p = aba.pagina;
    p.href = aba.url;
    if (p.video) {
      p.video.currentTime = 0;
      p.video.ended = false;
      p.video.paused = false;
    }
    setImmediate(() => disparaAtualizou(aba, { url: aba.url }));
  };

  nav.abrirAbaDoUsuario = (videoId) => {
    const aba = { id: ++nav.proximoId, active: false };
    nav.abas.set(aba.id, aba);
    nav.carregar(aba, url(videoId));
    return aba.id;
  };

  nav.fechar = (tabId) => {
    const aba = nav.abas.get(tabId);
    if (!aba) return;
    aba.pagina.viva = false;
    relogio.matar(aba.pagina.dono);
    nav.abas.delete(tabId);
    for (const f of nav.onRemoved.slice()) f(tabId, {});
  };

  const clone = (v) => (v === undefined ? undefined : JSON.parse(JSON.stringify(v)));

  nav.chrome = {
    tabs: {
      query: async (q) =>
        [...nav.abas.values()]
          .filter((a) => !q || !q.url || /youtube\.com/.test(a.url))
          .map(publica),
      get: async (id) => {
        const a = nav.abas.get(id);
        if (!a) throw new Error("No tab with id: " + id);
        return publica(a);
      },
      update: async (id, props) => {
        const a = nav.abas.get(id);
        if (!a) throw new Error("No tab with id: " + id);
        if (props && props.url) {
          nav.navegacoes.push({ id, url: props.url });
          nav.carregar(a, props.url);
        }
        if (props && props.active) a.active = true;
        return publica(a);
      },
      create: async (props) => {
        const a = { id: ++nav.proximoId, active: !!props.active };
        nav.abas.set(a.id, a);
        nav.criadas.push(a.id);
        nav.carregar(a, props.url);
        return publica(a);
      },
      onUpdated: { addListener: (f) => nav.onUpdated.push(f) },
      onRemoved: { addListener: (f) => nav.onRemoved.push(f) },
      onActivated: { addListener: () => {} },
      onCreated: { addListener: () => {} },
    },
    windows: { update: async () => {} },
    alarms: { create: () => {}, onAlarm: { addListener: () => {} } },
    storage: {
      local: {
        get: async (k) => {
          const chaves = k == null ? Object.keys(nav.storage) : Array.isArray(k) ? k : [k];
          const o = {};
          for (const x of chaves) if (x in nav.storage) o[x] = clone(nav.storage[x]);
          return o;
        },
        set: async (o) => {
          for (const [k, v] of Object.entries(o)) nav.storage[k] = clone(v);
        },
        remove: async (k) => {
          for (const x of [].concat(k)) delete nav.storage[x];
        },
      },
      onChanged: { addListener: () => {} },
    },
    runtime: {
      id: "abcdef",
      getManifest: () => ({ version: "teste" }),
      onMessage: { addListener: (f) => (nav.listenerMsg = f) },
      onStartup: { addListener: (f) => nav.onStartup.push(f) },
      onInstalled: { addListener: () => {} },
    },
    action: { setBadgeText: () => {}, setBadgeBackgroundColor: () => {}, setTitle: () => {} },
    scripting: {
      executeScript: async ({ target, func, args, files }) => {
        const aba = nav.abas.get(target.tabId);
        if (!aba) throw new Error("No tab with id: " + target.tabId);
        const p = aba.pagina;
        if (!p || !p.viva) throw new Error("Frame with ID 0 was removed.");
        if (files) {
          nav.chips.push(target.tabId);
          vm.runInContext("window.__neoChip = { vivo: () => true }", p.ctx);
          return [{ result: "montado" }];
        }
        const r = await p.rodar(func, args);
        return [{ result: r }];
      },
    },
  };
  return nav;
}

// ── a página do YouTube ────────────────────────────────────────────────────

function criarPagina(nav, aba) {
  const { relogio } = nav;
  const id = vid(aba.url);
  const conf = nav.videos[id] || {};
  // `indisponivel`: erro DENTRO do player (`.ytp-error`). `removido`: a página
  // inteira de "Este vídeo não está mais disponível" — sem `.ytp-error`, só o
  // `player-unavailable` no `ytd-watch-flexy` (medido no Chrome em 23/11).
  const indisponivel = !!conf.indisponivel;
  const removido = !!conf.removido;
  const dono = "pagina:" + ++nav.seqPag;
  const ouvintes = {};
  const disparar = (tipo) => {
    for (const f of (ouvintes[tipo] || []).slice()) {
      try {
        f();
      } catch (e) {
        console.log("  (ouvinte explodiu:", e.message, ")");
      }
    }
  };
  const p = {
    dono,
    viva: true,
    href: aba.url,
    pausas: [],
    terminou: false,
    inicioEm: relogio.agora + 300,
    iniciou: false,
    ouvintes,
  };
  p.video =
    indisponivel || removido || !id
      ? null
      : {
          duration: conf.dur || DUR,
          currentTime: 0,
          paused: true,
          ended: false,
          muted: false,
          volume: 1,
          playbackRate: 1,
          addEventListener(tipo, f) {
            (ouvintes[tipo] = ouvintes[tipo] || []).push(f);
          },
          removeEventListener(tipo, f) {
            ouvintes[tipo] = (ouvintes[tipo] || []).filter((x) => x !== f);
          },
          pause() {
            if (this.paused) return;
            this.paused = true;
            p.pausas.push(+(this.duration - this.currentTime).toFixed(3));
            disparar("pause");
          },
          play() {
            this.paused = false;
            disparar("play");
          },
        };

  // O player anda: começa ~300 ms depois de carregar e toca até o fim.
  p.tocar = (ms) => {
    if (!p.viva || !p.video) return;
    const v = p.video;
    if (!p.iniciou && relogio.agora >= p.inicioEm) {
      p.iniciou = true;
      v.play();
    }
    if (v.paused || v.ended) return;
    v.currentTime = Math.min(v.duration, v.currentTime + ms / 1000);
    disparar("timeupdate");
    if (v.currentTime >= v.duration) {
      v.ended = true;
      v.paused = true;
      p.terminou = true;
      disparar("ended");
    }
  };

  p.ctx = vm.createContext({
    window: {},
    document: {
      querySelectorAll: (sel) => (sel === "video" && p.video ? [p.video] : []),
      querySelector: (sel) => {
        if (sel === "#movie_player") return { classList: { contains: () => false } };
        if (sel === ".ytp-error") return indisponivel ? { offsetWidth: 640, offsetHeight: 360 } : null;
        if (sel === "ytd-watch-flexy[player-unavailable]") return removido ? {} : null;
        return null;
      },
    },
    location: {
      get href() {
        return p.href;
      },
      get hostname() {
        return new URL(p.href).hostname;
      },
      get search() {
        return new URL(p.href).search;
      },
      get pathname() {
        return new URL(p.href).pathname;
      },
    },
    navigator: { mediaSession: null },
    chrome: {
      runtime: {
        id: "abcdef",
        lastError: undefined,
        sendMessage: (msg, cb) => {
          if (!p.viva) return;
          let respondeu = false;
          const responder = (r) => {
            if (respondeu) return;
            respondeu = true;
            if (cb) cb(r);
          };
          const l = nav.listenerMsg;
          const ret = l ? l(msg, { tab: { id: aba.id } }, responder) : undefined;
          if (ret !== true && !respondeu && cb) cb(undefined);
        },
      },
    },
    Date: { now: () => relogio.agora },
    setInterval: (fn, ms) => relogio.marcar(dono, fn, ms, true),
    clearInterval: relogio.clear,
    setTimeout: (fn, ms) => relogio.marcar(dono, fn, ms, false),
    clearTimeout: relogio.clear,
    URL,
    URLSearchParams,
    console: { log: () => {}, warn: () => {} },
  });
  p.rodar = (fn, args) =>
    vm.runInContext(`(${fn.toString()}).apply(null, ${JSON.stringify(args || [])})`, p.ctx);
  p.temVigia = () => vm.runInContext("!!window.__neoVigia", p.ctx);
  return p;
}

// ── o service worker ───────────────────────────────────────────────────────

function criarWorker(nav) {
  const { relogio } = nav;
  // Worker novo = listeners novos (os do morto não existem mais).
  nav.onUpdated = [];
  nav.onRemoved = [];
  nav.onStartup = [];
  nav.listenerMsg = null;
  const dono = "worker:" + ++nav.seqPag;
  const enviados = [];
  const avisos = [];
  let wsAtual = null;

  class FakeWS {
    constructor() {
      this.readyState = 0;
      wsAtual = this;
      setImmediate(() => {
        this.readyState = 1;
        if (this.onopen) this.onopen();
      });
    }
    send(txt) {
      enviados.push(JSON.parse(txt));
    }
    close() {
      this.readyState = 3;
    }
  }
  FakeWS.OPEN = 1;
  FakeWS.CONNECTING = 0;

  const ctx = vm.createContext({
    chrome: nav.chrome,
    WebSocket: FakeWS,
    console: { log: () => {}, warn: (...a) => avisos.push(a.map(String).join(" ")) },
    setTimeout: (fn, ms) => relogio.marcar(dono, fn, ms, false),
    clearTimeout: relogio.clear,
    setInterval: (fn, ms) => relogio.marcar(dono, fn, ms, true),
    clearInterval: relogio.clear,
    Date: { now: () => relogio.agora },
    URL,
    URLSearchParams,
    Promise,
  });
  vm.runInContext(fonte, ctx);

  return {
    ctx,
    enviados,
    avisos,
    receber: (msg) => wsAtual.onmessage({ data: JSON.stringify(msg) }),
    matar: () => {
      relogio.matar(dono);
      if (wsAtual) wsAtual.readyState = 3;
    },
  };
}

// ── o tempo andando ────────────────────────────────────────────────────────

async function passo(nav, ms = 25) {
  nav.relogio.agora += ms;
  for (const aba of nav.abas.values()) if (aba.pagina) aba.pagina.tocar(ms);
  nav.relogio.disparar();
  for (let i = 0; i < 6; i += 1) await new Promise((r) => setImmediate(r));
}

async function rodar(nav, ms) {
  for (let t = 0; t < ms; t += 25) await passo(nav);
}

async function ate(nav, cond, maxMs = 15000) {
  for (let t = 0; t <= maxMs; t += 25) {
    const v = cond();
    if (v) return v;
    await passo(nav);
  }
  return cond();
}

let seqCmd = 0;
async function op(nav, w, nome, args = {}) {
  const id = "pl" + ++seqCmd;
  w.receber({ type: "playlist", id, op: nome, ...args });
  return ate(nav, () => w.enviados.find((m) => m.type === "result" && m.id === id), 8000);
}

async function comando(nav, w, msg) {
  const id = "c" + ++seqCmd;
  w.receber({ type: "command", target: "youtube", id, ...msg });
  return ate(nav, () => w.enviados.find((m) => m.type === "result" && m.id === id), 8000);
}

const pl = (nav) => nav.storage.neoPlaylist || null;
const pagina = (nav, tabId) => nav.abas.get(tabId) && nav.abas.get(tabId).pagina;
const urlDa = (nav, tabId) => nav.abas.get(tabId) && nav.abas.get(tabId).url;
const estados = (nav) => (pl(nav) ? pl(nav).itens.map((i) => i.estado).join(",") : "");
const ids = (nav) => (pl(nav) ? pl(nav).itens.map((i) => i.videoId[0]).join("") : "");

async function montar(itens, extra = {}) {
  const nav = criarNavegador();
  const w = criarWorker(nav);
  await rodar(nav, 100);
  const r = await op(nav, w, "load", { itens, novaAba: true, ...extra });
  const tabId = r && r.tabId;
  return { nav, w, r, tabId };
}

// ── cenários ───────────────────────────────────────────────────────────────

async function tocaSozinha() {
  console.log("\ntoca a lista inteira sozinha, numa guia só");
  const { nav, w, r, tabId } = await montar([
    { url: "https://youtu.be/" + A, titulo: "Faixa A" },
    url(B),
    { videoId: C, titulo: "Faixa C" },
  ]);
  eq("load respondeu sucesso", r && r.success, true);
  eq("load traz o resumo: 3 faixas", r && r.playlist && r.playlist.total, 3);
  eq("começa na posição 1", r && r.playlist && r.playlist.posicao, 1);
  eq("abriu UMA guia nova", nav.criadas.length, 1);
  eq("a guia é a do result", nav.criadas[0], tabId);
  eq("guia nova nasce ativa (o Chrome adia mídia de guia de fundo)", nav.abas.get(tabId).active, true);
  eq("guia na faixa A", vid(urlDa(nav, tabId)), A);

  await ate(nav, () => nav.chips.includes(tabId));
  ok("chip injetado na guia da playlist", nav.chips.includes(tabId));
  await ate(nav, () => pagina(nav, tabId).temVigia());
  ok("vigia da playlist instalado na página", pagina(nav, tabId).temVigia());

  // o snapshot de abas leva o resumo na guia da playlist
  const snap = await ate(nav, () =>
    w.enviados.filter((m) => m.type === "tabs").reverse().find((m) => m.tabs.some((t) => t.playlist))
  );
  const daPl = snap && snap.tabs.find((t) => t.tabId === tabId);
  ok("snapshot: a guia da playlist leva `playlist`", !!(daPl && daPl.playlist), JSON.stringify(snap && snap.tabs));
  eq("snapshot: atual é a Faixa A", daPl && daPl.playlist && daPl.playlist.atual.titulo, "Faixa A");
  eq("snapshot: duas próximas", daPl && daPl.playlist && daPl.playlist.proximas.length, 2);

  const pagA = pagina(nav, tabId);
  await ate(nav, () => vid(urlDa(nav, tabId)) === B, 30000);
  eq("terminou A → a MESMA guia foi para B", vid(urlDa(nav, tabId)), B);
  ok("A foi pausada perto do fim (trava)", pagA.pausas.length >= 1 && pagA.pausas[0] <= 0.95, JSON.stringify(pagA.pausas));
  ok("A NUNCA chegou ao `ended` (nada para o autoplay emendar)", !pagA.terminou);
  eq("A ficou como tocada", pl(nav).itens[0].estado, "tocada");
  eq("A ganhou a duração", pl(nav).itens[0].dur, DUR);
  eq("B tocando", pl(nav).itens[1].estado, "tocando");
  await ate(nav, () => pl(nav).faixa && pl(nav).faixa.iniciou);
  eq("B ganhou o título da guia, sem o \" - YouTube\" (veio sem título)", pl(nav).itens[1].titulo, "Música " + B);

  await ate(nav, () => vid(urlDa(nav, tabId)) === C, 30000);
  eq("terminou B → C", vid(urlDa(nav, tabId)), C);
  const pagC = pagina(nav, tabId);
  await ate(nav, () => pl(nav).estado === "parada", 30000);
  eq("fim da lista → parada", pl(nav).estado, "parada");
  eq("motivo é o fim", pl(nav).motivo, "fim da playlist");
  eq("todas tocadas", estados(nav), "tocada,tocada,tocada");
  ok("C também pausou na trava, sem `ended`", pagC.pausas.length >= 1 && !pagC.terminou);
  eq("nenhuma guia a mais", nav.criadas.length, 1);
  eq("só duas navegações (A→B, B→C)", nav.navegacoes.length, 2);
  await rodar(nav, 3000);
  ok("vigia saiu da página no fim", !pagC.temVigia());
}

async function unwatchNaoMata() {
  console.log("\no `unwatch` do desktop não mata a vigia da playlist");
  const { nav, w, tabId } = await montar([A, B]);
  await ate(nav, () => pagina(nav, tabId).temVigia());
  // O desktop manda isto a cada comando de música sem `observar` — um "pausa".
  w.receber({ type: "unwatch" });
  await rodar(nav, 500);
  ok("vigia continua na página", pagina(nav, tabId).temVigia());
  await ate(nav, () => vid(urlDa(nav, tabId)) === B, 30000);
  eq("e a próxima veio", vid(urlDa(nav, tabId)), B);
}

async function usuarioAssume() {
  console.log("\no usuário troca o vídeo: a playlist solta e não briga");
  const { nav, w, tabId } = await montar([A, B]);
  await ate(nav, () => pl(nav).faixa && pl(nav).faixa.iniciou);
  nav.navegarSpa(tabId, USUARIO);
  await ate(nav, () => pl(nav).estado === "solta");
  eq("estado solta", pl(nav).estado, "solta");
  eq("a faixa interrompida volta a pendente", pl(nav).itens[0].estado, "pendente");
  const pag = pagina(nav, tabId);
  await rodar(nav, DUR * 1000 + 3000);
  eq("o vídeo do usuário segue na guia", vid(urlDa(nav, tabId)), USUARIO);
  eq("nenhuma navegação nossa", nav.navegacoes.length, 0);
  ok("o vídeo dele terminou sozinho (não pausamos)", pag.terminou, JSON.stringify(pag.pausas));

  const r = await op(nav, w, "play");
  eq("retomar responde sucesso", r && r.success, true);
  await ate(nav, () => vid(urlDa(nav, tabId)) === A);
  eq("retomar volta para a faixa A, na mesma guia", vid(urlDa(nav, tabId)), A);
  eq("estado ativa de novo", pl(nav).estado, "ativa");
}

async function erros() {
  console.log("\nfaixa que não toca é pulada; três seguidas param");
  {
    const nav = criarNavegador();
    nav.videos[RUIM1] = { indisponivel: true };
    const w = criarWorker(nav);
    await rodar(nav, 100);
    const r = await op(nav, w, "load", { itens: [RUIM1, A], novaAba: true });
    await ate(nav, () => vid(urlDa(nav, r.tabId)) === A);
    eq("pulou a indisponível", vid(urlDa(nav, r.tabId)), A);
    eq("ela ficou como erro", pl(nav).itens[0].estado, "erro");
    ok("com o motivo", /não tocou/.test(pl(nav).itens[0].erro || ""), pl(nav).itens[0].erro);
    await ate(nav, () => pl(nav).faixa && pl(nav).faixa.iniciou);
    eq("contador de erros zera quando uma toca", pl(nav).erros, 0);
  }
  {
    // O caso da session-d4d4b105: "Lie to Me" (Hh6XlEik1S0) foi removido do YouTube.
    const nav = criarNavegador();
    nav.videos[RUIM1] = { removido: true };
    const w = criarWorker(nav);
    await rodar(nav, 100);
    const r = await op(nav, w, "load", { itens: [RUIM1, A], novaAba: true });
    const t0 = nav.relogio.agora;
    await ate(nav, () => vid(urlDa(nav, r.tabId)) === A, 20000);
    eq("vídeo REMOVIDO (página inteira de erro) também é pulado", vid(urlDa(nav, r.tabId)), A);
    ok("…em segundos, não pela rede de segurança de 90 s", nav.relogio.agora - t0 < 10000,
      ((nav.relogio.agora - t0) / 1000).toFixed(1) + " s");
    eq("…e fica como erro", pl(nav).itens[0].estado, "erro");
  }
  {
    const nav = criarNavegador();
    for (const x of [RUIM1, RUIM2, RUIM3]) nav.videos[x] = { indisponivel: true };
    const w = criarWorker(nav);
    await rodar(nav, 100);
    await op(nav, w, "load", { itens: [RUIM1, RUIM2, RUIM3, A], novaAba: true });
    await ate(nav, () => pl(nav).estado === "parada");
    eq("três seguidas → parada", pl(nav).estado, "parada");
    ok("motivo diz por quê", /não tocaram/.test(pl(nav).motivo), pl(nav).motivo);
    ok("A nunca foi aberta", !nav.navegacoes.some((n) => vid(n.url) === A));
  }
  {
    const r0 = await montar(["isto não é link", A]);
    eq("item inválido é descartado (load segue)", r0.r && r0.r.success, true);
    eq("e contado na resposta", r0.r && r0.r.invalidos, 1);
    const nav = criarNavegador();
    const w = criarWorker(nav);
    await rodar(nav, 100);
    const r = await op(nav, w, "load", { itens: ["nada", "https://example.com"] });
    eq("lista sem nenhum válido é recusada", r && r.success, false);
  }
}

async function metodos() {
  console.log("\nos métodos que o Neo chama");
  const { nav, w, tabId } = await montar([A, B, C, D]);
  await ate(nav, () => pl(nav).faixa && pl(nav).faixa.iniciou);

  let r = await op(nav, w, "add", { itens: [E], onde: "proxima" });
  eq("add proxima entra logo depois da atual", ids(nav), "AEBCD");
  eq("add responde quantos entraram", r.adicionados, 1);
  eq("a atual não mudou", pl(nav).pos, 0);

  r = await op(nav, w, "remove", { posicao: 2 });
  eq("remove posicao 2", ids(nav), "ABCD");

  r = await op(nav, w, "move", { posicao: 4, para: 2 });
  eq("move 4 → 2", ids(nav), "ADBC");
  eq("a atual continua sendo A", pl(nav).itens[pl(nav).pos].videoId, A);

  r = await op(nav, w, "remove", { posicao: 99 });
  eq("posição inexistente → erro", r.success, false);
  ok("com mensagem que diz o intervalo", /1 a 4/.test(r.error), r.error);

  r = await op(nav, w, "next");
  await ate(nav, () => vid(urlDa(nav, tabId)) === D);
  eq("next → D, na mesma guia", vid(urlDa(nav, tabId)), D);
  eq("A ficou pulada", pl(nav).itens[0].estado, "pulada");

  // "anterior" logo no começo da faixa: volta para a anterior.
  await ate(nav, () => pl(nav).faixa && pl(nav).faixa.iniciou);
  r = await op(nav, w, "previous");
  await ate(nav, () => vid(urlDa(nav, tabId)) === A);
  eq("previous no começo → faixa anterior", vid(urlDa(nav, tabId)), A);
  eq("D volta a pendente", pl(nav).itens[1].estado, "pendente");

  // "anterior" com a faixa andando: volta ao começo DELA.
  await ate(nav, () => pl(nav).faixa && pl(nav).faixa.iniciou);
  await rodar(nav, 5000);
  const navs = nav.navegacoes.length;
  r = await op(nav, w, "previous");
  eq("previous depois de 3 s responde sucesso", r.success, true);
  ok("…e volta ao começo da mesma faixa", pagina(nav, tabId).video.currentTime < 3, String(pagina(nav, tabId).video.currentTime));
  eq("…sem navegar", nav.navegacoes.length, navs);

  r = await op(nav, w, "pause");
  eq("pause", r.success, true);
  ok("player pausado de verdade", pagina(nav, tabId).video.paused);
  r = await op(nav, w, "resume");
  ok("resume toca de novo", !pagina(nav, tabId).video.paused);

  r = await op(nav, w, "remove", { posicao: 1 });
  await ate(nav, () => vid(urlDa(nav, tabId)) === D);
  eq("remover a ATUAL toca a que ficou no lugar", vid(urlDa(nav, tabId)), D);
  eq("lista sem A", ids(nav), "DBC");

  r = await op(nav, w, "repeat", { modo: "talvez" });
  eq("repeat inválido → erro", r.success, false);
  r = await op(nav, w, "status");
  eq("status traz a lista completa", r.playlist && r.playlist.itens && r.playlist.itens.length, 3);
  eq("status com posições 1-based", r.playlist.itens[0].posicao, 1);

  // comando ANTIGO (media_command) de próxima: vai para a playlist, não para o
  // `nextVideo` do YouTube.
  const rc = await comando(nav, w, { action: "next" });
  eq("comando antigo `next` responde sucesso", rc && rc.success, true);
  await ate(nav, () => vid(urlDa(nav, tabId)) === B);
  eq("…e avança a PLAYLIST", vid(urlDa(nav, tabId)), B);

  r = await op(nav, w, "next");
  await ate(nav, () => vid(urlDa(nav, tabId)) === C);
  r = await op(nav, w, "next");
  await ate(nav, () => pl(nav).estado === "parada");
  eq("next na última → parada", pl(nav).estado, "parada");
  ok("…e pausa o player", pagina(nav, tabId).video.paused);

  r = await op(nav, w, "clear");
  eq("clear responde sucesso", r.success, true);
  eq("lista vazia", pl(nav).itens.length, 0);
  r = await op(nav, w, "play");
  eq("play sem playlist → erro", r.success, false);

  // add sem playlist vira "toca isto", na MESMA guia de antes
  r = await op(nav, w, "add", { itens: [E] });
  await ate(nav, () => vid(urlDa(nav, tabId)) === E);
  eq("add com a lista vazia toca na guia de antes", vid(urlDa(nav, tabId)), E);
  eq("sem guia nova", nav.criadas.length, 1);
}

async function repetirTudo() {
  console.log("\nrepetir tudo volta ao começo");
  const { nav, tabId } = await montar([A, B], { repetir: "tudo" });
  await ate(nav, () => vid(urlDa(nav, tabId)) === B, 30000);
  await ate(nav, () => vid(urlDa(nav, tabId)) === A && pl(nav).pos === 0, 30000);
  eq("depois da última, a primeira de novo", pl(nav).pos, 0);
  eq("e ela está tocando", pl(nav).itens[0].estado, "tocando");
}

async function workerMorre() {
  console.log("\no service worker morre no meio da faixa");
  const { nav, w, tabId } = await montar([A, B]);
  await ate(nav, () => pagina(nav, tabId).temVigia());
  w.matar();
  const w2 = criarWorker(nav);
  void w2;
  await ate(nav, () => vid(urlDa(nav, tabId)) === B, 30000);
  eq("o worker novo, acordado pelo vigia, emendou a próxima", vid(urlDa(nav, tabId)), B);
}

async function outrosDonos() {
  console.log("\noutro dono vai tocar: a playlist para e pausa");
  {
    const { nav, w, tabId } = await montar([A, B]);
    await ate(nav, () => pl(nav).faixa && pl(nav).faixa.iniciou);
    const outra = nav.abrirAbaDoUsuario(USUARIO);
    w.receber({ type: "watch", tabId: outra, videoId: USUARIO, codigo: "ab12" });
    await ate(nav, () => pl(nav).estado === "parada");
    eq("fila do neo-core assumiu → parada", pl(nav).estado, "parada");
    ok("…e a playlist pausou", pagina(nav, tabId).video.paused);
  }
  {
    const nav = criarNavegador();
    const w = criarWorker(nav);
    await rodar(nav, 100);
    const doUsuario = nav.abrirAbaDoUsuario(USUARIO);
    const r = await op(nav, w, "load", { itens: [A, B], novaAba: true });
    eq("novaAba não toma a guia do usuário", r.tabId !== doUsuario, true);
    await ate(nav, () => pl(nav).faixa && pl(nav).faixa.iniciou);
    const rc = await comando(nav, w, { action: "play", videoId: E, tabId: doUsuario });
    eq("play avulso na outra guia", rc && rc.success, true);
    await ate(nav, () => pl(nav).estado === "parada");
    eq("a playlist para", pl(nav).estado, "parada");
    ok("…e pausa", pagina(nav, r.tabId).video.paused);
  }
}

async function proximaNaGuiaErrada() {
  console.log("\n\"próxima\" com o tabId do vídeo do usuário (session-21a04c95)");
  const nav = criarNavegador();
  const w = criarWorker(nav);
  await rodar(nav, 100);
  const doUsuario = nav.abrirAbaDoUsuario(USUARIO);
  const r = await op(nav, w, "load", { itens: [A, B], novaAba: true });
  await ate(nav, () => pl(nav).faixa && pl(nav).faixa.iniciou);
  const navs = nav.navegacoes.length;
  const rc = await comando(nav, w, { action: "next", tabId: doUsuario });
  eq("responde sucesso", rc && rc.success, true);
  await ate(nav, () => vid(urlDa(nav, r.tabId)) === B);
  eq("a PLAYLIST avançou", vid(urlDa(nav, r.tabId)), B);
  eq("a guia do usuário ficou como estava", vid(urlDa(nav, doUsuario)), USUARIO);
  ok("…e não foi navegada", !nav.navegacoes.slice(navs).some((n) => n.id === doUsuario));
}

async function chipSoNaGuia() {
  console.log("\no chip: só a guia da playlist manda");
  const { nav, tabId } = await montar([A, B, C]);
  await ate(nav, () => pl(nav).faixa && pl(nav).faixa.iniciou);
  const outra = nav.abrirAbaDoUsuario(USUARIO);
  await rodar(nav, 200);
  const pedir = (deTab, msg) =>
    new Promise((res) => {
      const ret = nav.listenerMsg(msg, { tab: { id: deTab } }, res);
      if (ret !== true) res(undefined);
    });
  const quem = await pedir(tabId, { type: "neo-chip", op: "quem" });
  eq("`quem` devolve o id da guia", quem && quem.tabId, tabId);
  const deFora = await pedir(outra, { type: "neo-chip", op: "next" });
  eq("pedido de OUTRA guia é recusado", deFora && deFora.ok, false);
  const proibido = await pedir(tabId, { type: "neo-chip", op: "load", itens: [E] });
  eq("o chip não carrega playlist", proibido && proibido.ok, false);
  const p = pedir(tabId, { type: "neo-chip", op: "play", item: pl(nav).itens[2].id });
  const resp = await (async () => {
    let v;
    p.then((x) => (v = x));
    await ate(nav, () => v);
    return v;
  })();
  eq("clicar numa linha toca ela", resp && resp.ok, true);
  await ate(nav, () => vid(urlDa(nav, tabId)) === C);
  eq("…na guia da playlist", vid(urlDa(nav, tabId)), C);
}

async function guiaFechada() {
  console.log("\na guia é fechada; o navegador reinicia");
  const { nav, w, tabId } = await montar([A, B]);
  await ate(nav, () => pl(nav).faixa && pl(nav).faixa.iniciou);
  nav.fechar(tabId);
  await ate(nav, () => pl(nav).estado === "parada");
  eq("guia fechada → parada", pl(nav).estado, "parada");
  eq("a faixa interrompida volta a pendente", pl(nav).itens[0].estado, "pendente");
  const r = await op(nav, w, "play");
  eq("play depois disso abre guia nova", nav.criadas.length, 2);
  await ate(nav, () => vid(urlDa(nav, r.tabId)) === A);
  eq("…e retoma da faixa interrompida", vid(urlDa(nav, r.tabId)), A);

  for (const f of nav.onStartup) f();
  await ate(nav, () => pl(nav).tabId == null);
  eq("navegador reiniciado → parada, sem guia", pl(nav).estado + ":" + pl(nav).tabId, "parada:null");
}

async function main() {
  await tocaSozinha();
  await unwatchNaoMata();
  await usuarioAssume();
  await erros();
  await metodos();
  await repetirTudo();
  await workerMorre();
  await outrosDonos();
  await proximaNaGuiaErrada();
  await chipSoNaGuia();
  await guiaFechada();
  console.log(`\n${passes} ok, ${falhas} falha(s)`);
  if (falhas) process.exit(1);
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});
