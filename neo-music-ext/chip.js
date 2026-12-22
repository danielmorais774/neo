// Chip da playlist do Neo — o controle flutuante na guia que a playlist toca.
// Ver neo-core/docs/musica-playlist-ext-plan.md §2.3.
//
// Injetado pelo background SÓ na guia da playlist (nunca num vídeo do usuário
// em outra guia), uma vez por documento: o YouTube navega por SPA e o script
// sobrevive; numa navegação de verdade o background injeta de novo.
//
// O que ele NÃO faz: escrever a playlist. Quem escreve é o service worker; o
// chip LÊ do `chrome.storage.local` (que avisa a cada mudança) e PEDE ações por
// mensagem. O tempo ao vivo vem do `<video>` da própria página — nada de
// mensagem a cada segundo.
//
// Só clique de verdade (`isTrusted`) age: script da página não aperta botão
// aqui. Texto vindo da web (título, canal) entra só por `textContent`.
//
// ⚠️ O id do host (`neo-music-chip`) é o que o background procura para não
// injetar duas vezes; `window.__neoChip` é o mesmo papel no mundo isolado.

(() => {
  const vivo = () => {
    try {
      return !!(chrome && chrome.runtime && chrome.runtime.id);
    } catch {
      return false;
    }
  };
  const antigo = window.__neoChip;
  if (antigo && antigo.vivo()) return "ja";
  if (antigo) {
    try {
      antigo.destruir();
    } catch {
      /* chip de uma versão anterior da extensão: some de qualquer jeito */
    }
  }

  const HOST_ID = "neo-music-chip";
  const PL_KEY = "neoPlaylist";
  const UI_KEY = "neoChipUi";
  const MARGEM = 16;
  const CONFIRMA_LIMPAR_MS = 3000;

  const SVG = {
    tocar: '<svg viewBox="0 0 16 16"><path d="M4.5 2.6v10.8L13 8z"/></svg>',
    pausar: '<svg viewBox="0 0 16 16"><path d="M4 2.5h3v11H4zM9 2.5h3v11H9z"/></svg>',
    ant: '<svg viewBox="0 0 16 16"><path d="M3 2.5h2v11H3zM13.5 2.6v10.8L6 8z"/></svg>',
    prox: '<svg viewBox="0 0 16 16"><path d="M11 2.5h2v11h-2zM2.5 2.6v10.8L10 8z"/></svg>',
    abrir: '<svg viewBox="0 0 16 16"><path d="M3.5 10l4.5-4.5L12.5 10" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  };

  // Escuro sempre, como o painel do neo-browser-local: o chip flutua sobre o
  // YouTube claro ou escuro, e o tema do YouTube não segue o do sistema.
  const CSS = `
    .chip {
      pointer-events:auto; position:fixed; left:16px; bottom:16px;
      width:min(340px, calc(100vw - 32px)); box-sizing:border-box;
      display:flex; flex-direction:column; overflow:hidden;
      font:500 12.5px/1.35 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;
      color:#e6edf7; background:#0d111c;
      border:1px solid #2a2f45; border-radius:14px;
      box-shadow:0 10px 30px rgba(0,0,0,.45);
      -webkit-user-select:none; user-select:none;
    }
    .chip[hidden] { display:none; }
    .barra { display:flex; align-items:center; gap:4px; padding:7px 7px 7px 10px; cursor:grab; touch-action:none; }
    .barra.arrastando { cursor:grabbing; }
    .eq { display:flex; align-items:flex-end; gap:2px; width:13px; height:14px; flex:0 0 auto; margin-right:4px; }
    .eq i { display:block; width:3px; height:35%; background:#a78bfa; border-radius:1px; }
    .tocando .eq i { animation:eq .9s ease-in-out infinite; }
    .eq i:nth-child(2) { animation-delay:-.3s; }
    .eq i:nth-child(3) { animation-delay:-.6s; }
    @keyframes eq { 0%,100% { height:25%; } 50% { height:100%; } }
    .inativa .eq i { background:#64748b; }
    .info { flex:1 1 auto; min-width:0; padding-right:2px; }
    .tit { font-weight:600; color:#f1f5ff; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
    .linha2 { display:flex; gap:8px; margin-top:1px; font-size:11px; color:#8b93a7; font-variant-numeric:tabular-nums; white-space:nowrap; }
    .est { overflow:hidden; text-overflow:ellipsis; }
    .est.erro { color:#fca5a5; }
    .b, .x, .retomar, .rep, .limpar { all:unset; box-sizing:border-box; cursor:pointer; }
    .b { width:28px; height:28px; display:grid; place-items:center; flex:0 0 auto; border-radius:8px; color:#cbd5e1; }
    .b:hover { background:#1e2235; color:#fff; }
    .b svg { width:15px; height:15px; fill:currentColor; }
    .tocar { background:#7c3aed; color:#fff; }
    .tocar:hover { background:#6d28d9; }
    .abrir svg { transition:transform .15s; }
    .aberto .abrir svg { transform:rotate(180deg); }
    .b:focus-visible, .x:focus-visible, .retomar:focus-visible, .rep:focus-visible, .limpar:focus-visible, .it:focus-visible {
      outline:2px solid #8b5cf6; outline-offset:1px;
    }
    .prog { height:2px; background:#1e2235; }
    .prog i { display:block; height:100%; width:0; background:#a78bfa; }
    .corpo { display:flex; flex-direction:column; max-height:min(60vh, var(--alto, 420px)); border-top:1px solid #1e2235; }
    .corpo[hidden] { display:none; }
    .aviso { display:flex; align-items:center; gap:8px; padding:8px 10px; font-size:12px; color:#c4b5fd; background:rgba(139,92,246,.12); }
    .aviso[hidden] { display:none; }
    .aviso-txt { flex:1 1 auto; }
    .retomar { padding:4px 10px; border-radius:7px; font-size:11.5px; font-weight:600; color:#fff; background:#7c3aed; white-space:nowrap; }
    .retomar:hover { background:#6d28d9; }
    .lista { list-style:none; margin:0; padding:4px 0; overflow-y:auto; overscroll-behavior:contain;
             scrollbar-width:thin; scrollbar-color:#2a2f45 transparent; }
    .it { display:grid; grid-template-columns:22px minmax(0,1fr) auto 22px; align-items:center; gap:6px;
          padding:5px 8px 5px 8px; cursor:pointer; }
    .it:hover { background:#161a28; }
    .it .n { text-align:center; font-size:11px; color:#64748b; font-variant-numeric:tabular-nums; }
    .it .meio { min-width:0; }
    .it .t { color:#cbd5e1; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
    .it .c { font-size:10.5px; color:#64748b; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
    .it .d { font-size:11px; color:#64748b; font-variant-numeric:tabular-nums; }
    .it .x { width:22px; height:22px; display:grid; place-items:center; border-radius:6px; font-size:15px; color:#64748b; opacity:0; }
    .it:hover .x, .it:focus-within .x { opacity:1; }
    .it .x:hover { background:#2a1f2f; color:#f87171; }
    .it.atual { background:rgba(139,92,246,.14); }
    .it.atual .t { color:#fff; font-weight:600; }
    .it.atual .n, .it.atual .d { color:#c4b5fd; }
    .it.e-tocada .t, .it.e-pulada .t { color:#7c8599; }
    .it.e-erro .t { color:#f87171; text-decoration:line-through; }
    .it.e-erro .c { color:#fca5a5; }
    .it .bar { height:2px; margin-top:4px; border-radius:2px; background:#2a2f45; }
    .it .bar i { display:block; height:100%; width:0; border-radius:2px; background:#a78bfa; }
    .pe { display:flex; align-items:center; gap:6px; padding:6px 8px 8px 10px; border-top:1px solid #1e2235; }
    .nome { flex:1 1 auto; font-size:11px; color:#8b93a7; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
    .rep, .limpar { padding:4px 9px; border-radius:7px; font-size:11.5px; font-weight:600; white-space:nowrap; }
    .rep { color:#cbd5e1; background:#1e2235; }
    .rep.on { color:#ddd6fe; background:rgba(139,92,246,.22); }
    .limpar { color:#fca5a5; background:#2a1f2f; }
    .limpar.confirma { color:#fff; background:#b91c1c; }
    @media (prefers-reduced-motion: reduce) {
      .tocando .eq i { animation:none; height:70%; }
      .abrir svg { transition:none; }
    }
  `;

  const REPETIR = { nao: "Repetir: não", tudo: "Repetir: tudo", uma: "Repetir: esta" };
  const PROX_REPETIR = { nao: "tudo", tudo: "uma", uma: "nao" };

  let meuTab = null;
  let pl = null;
  let carregou = false;
  let ui = { aberto: false, x: MARGEM, b: MARGEM };
  let host = null;
  let el = {};
  let video = null;
  let linhaAtual = null;
  let relogio = null;
  let morto = false;
  let confirmaLimpar = 0;
  let ultimoTocando = null;
  let ultimaPosRolada = -1;
  let avisoTimer = null;

  const chip = {
    vivo: () => !morto && vivo() && !!host && host.isConnected,
    destruir,
  };
  window.__neoChip = chip;

  // ── utilidades ────────────────────────────────────────────────────────────

  function mmss(s) {
    if (typeof s !== "number" || !isFinite(s) || s < 0) return "--:--";
    const t = Math.floor(s);
    const h = Math.floor(t / 3600);
    const m = Math.floor((t % 3600) / 60);
    const x = t % 60;
    return (h ? h + ":" + String(m).padStart(2, "0") : String(m)) + ":" + String(x).padStart(2, "0");
  }

  function idDaUrl() {
    try {
      const u = new URL(location.href);
      const s = u.pathname.startsWith("/shorts/") ? u.pathname.slice(8).split("/")[0] : "";
      return u.searchParams.get("v") || s || "";
    } catch {
      return "";
    }
  }

  // O MESMO critério da sonda e da vigia: o <video> que tem duração (o primeiro
  // do DOM pode ser a prévia muda do feed).
  function acharVideo() {
    const vs = Array.prototype.slice.call(document.querySelectorAll("video"));
    return vs.find((v) => v.duration > 0 && !v.paused) || vs.find((v) => v.duration > 0) || null;
  }

  function q(sel) {
    return el.raiz.querySelector(sel);
  }

  function pedir(op, extra) {
    if (!vivo()) return destruir();
    try {
      chrome.runtime.sendMessage({ type: "neo-chip", op, ...(extra || {}) }, (r) => {
        void chrome.runtime.lastError;
        if (r && r.ok === false && r.error) avisar(r.error);
      });
    } catch {
      destruir();
    }
  }

  // Mensagem curta no lugar do estado (erro de um pedido, por exemplo).
  function avisar(txt) {
    if (!el.est) return;
    el.est.textContent = txt;
    el.est.classList.add("erro");
    clearTimeout(avisoTimer);
    avisoTimer = setTimeout(() => {
      if (el.est) el.est.classList.remove("erro");
      render();
    }, 3500);
  }

  // ── montagem ──────────────────────────────────────────────────────────────

  function montar() {
    host = document.createElement("div");
    host.id = HOST_ID;
    // Um ponto fixo de 0×0 sem clique: só o chip captura ponteiro. Um abaixo do
    // painel do neo-browser-local, que fica por cima quando os dois aparecem.
    host.style.cssText = [
      "all:initial",
      "position:fixed",
      "left:0",
      "top:0",
      "width:0",
      "height:0",
      "z-index:2147483646",
      "pointer-events:none",
    ].join(";");
    const sombra = host.attachShadow({ mode: "closed" });
    const style = document.createElement("style");
    style.textContent = CSS;
    const raiz = document.createElement("div");
    raiz.className = "chip";
    raiz.hidden = true;
    raiz.setAttribute("role", "region");
    raiz.setAttribute("aria-label", "Playlist do Neo");
    raiz.innerHTML = `
      <div class="barra" title="Clique para ver a playlist · arraste para mover">
        <span class="eq" aria-hidden="true"><i></i><i></i><i></i></span>
        <div class="info">
          <div class="tit"></div>
          <div class="linha2"><span class="tempo"></span><span class="est"></span></div>
        </div>
        <button class="b ant" title="Anterior" aria-label="Anterior">${SVG.ant}</button>
        <button class="b tocar" title="Tocar / pausar" aria-label="Tocar ou pausar">${SVG.tocar}</button>
        <button class="b prox" title="Próxima" aria-label="Próxima">${SVG.prox}</button>
        <button class="b abrir" title="Ver a playlist" aria-label="Ver a playlist">${SVG.abrir}</button>
      </div>
      <div class="prog"><i></i></div>
      <div class="corpo" hidden>
        <div class="aviso" hidden><span class="aviso-txt"></span><button class="retomar">Retomar</button></div>
        <ol class="lista"></ol>
        <div class="pe">
          <span class="nome"></span>
          <button class="rep" title="Repetir"></button>
          <button class="limpar" title="Esvazia a playlist (a faixa atual termina)">Limpar</button>
        </div>
      </div>`;
    sombra.append(style, raiz);
    el.raiz = raiz;
    el.barra = q(".barra");
    el.tit = q(".tit");
    el.tempo = q(".tempo");
    el.est = q(".est");
    el.ant = q(".ant");
    el.tocar = q(".tocar");
    el.prox = q(".prox");
    el.abrir = q(".abrir");
    el.prog = q(".prog i");
    el.corpo = q(".corpo");
    el.aviso = q(".aviso");
    el.avisoTxt = q(".aviso-txt");
    el.retomar = q(".retomar");
    el.lista = q(".lista");
    el.nome = q(".nome");
    el.rep = q(".rep");
    el.limpar = q(".limpar");
    document.documentElement.appendChild(host);
    ligarEventos();
  }

  // ── eventos ───────────────────────────────────────────────────────────────

  function clique(alvo, fn) {
    alvo.addEventListener("click", (e) => {
      e.stopPropagation();
      if (!e.isTrusted) return;
      fn(e);
    });
  }

  function ligarEventos() {
    // Tecla e clique dentro do chip não chegam ao YouTube: o espaço num botão
    // daqui, por exemplo, também dispararia o play/pause do atalho dele.
    for (const tipo of ["keydown", "keyup", "keypress", "click", "dblclick", "mousedown", "pointerdown", "wheel"]) {
      el.raiz.addEventListener(tipo, (e) => e.stopPropagation());
    }

    clique(el.ant, () => pedir("previous"));
    clique(el.prox, () => pedir("next"));
    clique(el.tocar, () => {
      if (!pl || pl.estado !== "ativa") return pedir("play");
      const v = acharVideo();
      if (!v) return pedir("resume");
      // Direto no <video>: é a mesma guia, e sem ida ao worker o botão responde
      // na hora. O YouTube acompanha (ele escuta o elemento).
      if (v.paused) v.play();
      else v.pause();
    });
    clique(el.abrir, () => alternarAberto());
    clique(el.retomar, () => pedir("play"));
    clique(el.rep, () => pedir("repeat", { modo: PROX_REPETIR[(pl && pl.repetir) || "nao"] }));
    clique(el.limpar, () => {
      if (Date.now() - confirmaLimpar < CONFIRMA_LIMPAR_MS) {
        confirmaLimpar = 0;
        pedir("clear");
        return;
      }
      confirmaLimpar = Date.now();
      el.limpar.textContent = "Confirmar?";
      el.limpar.classList.add("confirma");
      setTimeout(() => {
        if (!el.limpar) return;
        el.limpar.textContent = "Limpar";
        el.limpar.classList.remove("confirma");
      }, CONFIRMA_LIMPAR_MS);
    });

    clique(el.lista, (e) => {
      const li = e.target.closest("li[data-id]");
      if (!li) return;
      if (e.target.closest(".x")) pedir("remove", { item: li.dataset.id });
      else pedir("play", { item: li.dataset.id });
    });
    el.lista.addEventListener("keydown", (e) => {
      if (!e.isTrusted || (e.key !== "Enter" && e.key !== " ")) return;
      const li = e.target.closest("li[data-id]");
      if (!li || e.target.closest(".x")) return;
      e.preventDefault();
      pedir("play", { item: li.dataset.id });
    });

    // Arrastar pela barra; um toque sem arrasto abre/fecha a lista.
    let arrasto = null;
    el.barra.addEventListener("pointerdown", (e) => {
      if (!e.isTrusted || e.button !== 0 || e.target.closest("button")) return;
      arrasto = { px: e.clientX, py: e.clientY, x: ui.x, b: ui.b, moveu: false };
      el.barra.setPointerCapture(e.pointerId);
    });
    el.barra.addEventListener("pointermove", (e) => {
      if (!arrasto) return;
      const dx = e.clientX - arrasto.px;
      const dy = e.clientY - arrasto.py;
      if (!arrasto.moveu && Math.abs(dx) + Math.abs(dy) < 4) return;
      arrasto.moveu = true;
      el.barra.classList.add("arrastando");
      ui.x = arrasto.x + dx;
      ui.b = arrasto.b - dy;
      aplicarPosicao();
    });
    const soltar = (e) => {
      if (!arrasto) return;
      const moveu = arrasto.moveu;
      arrasto = null;
      el.barra.classList.remove("arrastando");
      try {
        el.barra.releasePointerCapture(e.pointerId);
      } catch {
        /* captura já solta */
      }
      if (moveu) guardarUi();
      else if (e.type === "pointerup") alternarAberto();
    };
    el.barra.addEventListener("pointerup", soltar);
    el.barra.addEventListener("pointercancel", soltar);

    window.addEventListener("resize", aplicarPosicao);
    chrome.storage.onChanged.addListener(aoMudarStorage);
  }

  function alternarAberto() {
    ui.aberto = !ui.aberto;
    guardarUi();
    render();
  }

  function guardarUi() {
    try {
      chrome.storage.local.set({ [UI_KEY]: { aberto: ui.aberto, x: ui.x, b: ui.b } });
    } catch {
      /* extensão recarregada: o chip morre no próximo tique */
    }
  }

  // Ancorado por BAIXO: aberto, a lista cresce para cima, sem sair da tela.
  function aplicarPosicao() {
    if (!el.raiz) return;
    const larg = el.raiz.offsetWidth || 340;
    const alt = el.barra ? el.barra.offsetHeight + 2 : 48;
    const maxX = Math.max(8, window.innerWidth - larg - 8);
    const maxB = Math.max(8, window.innerHeight - alt - 8);
    ui.x = Math.min(Math.max(8, Number(ui.x) || MARGEM), maxX);
    ui.b = Math.min(Math.max(8, Number(ui.b) || MARGEM), maxB);
    el.raiz.style.left = ui.x + "px";
    el.raiz.style.bottom = ui.b + "px";
    el.raiz.style.setProperty("--alto", Math.max(160, window.innerHeight - ui.b - 72) + "px");
  }

  function aoMudarStorage(changes, area) {
    if (area !== "local") return;
    if (changes[PL_KEY]) {
      pl = changes[PL_KEY].newValue || null;
      carregou = true;
      avaliar();
    }
  }

  // Este documento ainda é da playlist? Senão o chip some (o background
  // injeta de novo se ela voltar para esta guia).
  function avaliar() {
    if (morto) return;
    if (!vivo()) return destruir();
    // Espera as DUAS respostas (quem sou eu + a playlist guardada): decidir com
    // uma só apagaria o chip por achar que não há playlist.
    if (meuTab == null || !carregou) return;
    if (!pl || !Array.isArray(pl.itens) || !pl.itens.length || pl.tabId !== meuTab) {
      return destruir();
    }
    el.raiz.hidden = false;
    render();
  }

  // ── desenho ───────────────────────────────────────────────────────────────

  function textoEstado() {
    if (!pl) return "";
    const total = pl.itens.length;
    if (pl.estado === "ativa") return pl.pos + 1 + " de " + total;
    if (pl.estado === "solta") return "solta";
    return "parada";
  }

  function render() {
    if (!pl || !el.raiz) return;
    const ativa = pl.estado === "ativa";
    const item = pl.itens[pl.pos] || null;
    el.raiz.classList.toggle("aberto", !!ui.aberto);
    el.raiz.classList.toggle("inativa", !ativa);
    el.corpo.hidden = !ui.aberto;
    el.abrir.setAttribute("aria-expanded", ui.aberto ? "true" : "false");

    el.tit.textContent = item ? item.titulo || item.videoId : "Playlist do Neo";
    el.tit.title = el.tit.textContent;
    if (!el.est.classList.contains("erro")) el.est.textContent = textoEstado();

    // Fora de "ativa" o chip diz por quê, e oferece voltar.
    el.aviso.hidden = ativa;
    if (!ativa) {
      el.avisoTxt.textContent =
        pl.estado === "solta"
          ? "Você assumiu o player — a playlist parou de mandar."
          : pl.motivo
            ? capital(pl.motivo) + "."
            : "Playlist parada.";
      el.retomar.textContent = pl.motivo === "fim da playlist" ? "Tocar de novo" : "Retomar";
    }

    el.rep.textContent = REPETIR[pl.repetir] || REPETIR.nao;
    el.rep.classList.toggle("on", !!pl.repetir && pl.repetir !== "nao");
    el.nome.textContent = (pl.nome || "Playlist do Neo") + " · " + pl.itens.length + (pl.itens.length === 1 ? " faixa" : " faixas");

    desenharLista();
    aplicarPosicao();
    atualizarTempo(true);
  }

  function capital(s) {
    return s ? s.charAt(0).toUpperCase() + s.slice(1) : s;
  }

  const MARCA = { tocada: "✓", pulada: "↷", erro: "!" };

  function desenharLista() {
    linhaAtual = null;
    if (!ui.aberto) return;
    const frag = document.createDocumentFragment();
    pl.itens.forEach((it, i) => {
      const atual = i === pl.pos;
      const li = document.createElement("li");
      li.className = "it e-" + it.estado + (atual ? " atual" : "");
      li.dataset.id = it.id;
      li.tabIndex = 0;
      li.title = (it.titulo || it.videoId) + (it.erro ? " — " + it.erro : "");

      const n = document.createElement("span");
      n.className = "n";
      n.textContent = atual && pl.estado === "ativa" ? "▶" : MARCA[it.estado] || String(i + 1);

      const meio = document.createElement("div");
      meio.className = "meio";
      const t = document.createElement("div");
      t.className = "t";
      t.textContent = it.titulo || it.videoId;
      meio.appendChild(t);
      const sub = it.estado === "erro" ? it.erro : it.canal;
      if (sub) {
        const c = document.createElement("div");
        c.className = "c";
        c.textContent = sub;
        meio.appendChild(c);
      }

      const d = document.createElement("span");
      d.className = "d";
      d.textContent = it.dur ? mmss(it.dur) : "--:--";

      if (atual && pl.estado === "ativa") {
        const bar = document.createElement("div");
        bar.className = "bar";
        const fill = document.createElement("i");
        bar.appendChild(fill);
        meio.appendChild(bar);
        linhaAtual = { tempo: d, barra: fill };
      }

      const x = document.createElement("button");
      x.className = "x";
      x.title = "Tirar da playlist";
      x.setAttribute("aria-label", "Tirar da playlist");
      x.textContent = "×";

      li.append(n, meio, d, x);
      frag.appendChild(li);
    });
    el.lista.textContent = "";
    el.lista.appendChild(frag);
    // A faixa atual à vista — só quando ela MUDA, para não brigar com a rolagem.
    if (pl.pos !== ultimaPosRolada) {
      ultimaPosRolada = pl.pos;
      const li = el.lista.children[pl.pos];
      if (li && li.scrollIntoView) li.scrollIntoView({ block: "nearest" });
    }
  }

  function trocarVideo(v) {
    if (v === video) return;
    for (const tipo of ["timeupdate", "play", "pause", "durationchange", "ended"]) {
      if (video) video.removeEventListener(tipo, aoTique);
      if (v) v.addEventListener(tipo, aoTique);
    }
    video = v;
  }

  function aoTique() {
    atualizarTempo(false);
  }

  function atualizarTempo(forcar) {
    if (morto || !pl || !el.tempo) return;
    const item = pl.itens[pl.pos] || null;
    trocarVideo(acharVideo());
    const nossa = !!item && pl.estado === "ativa" && idDaUrl() === item.videoId;
    const player = document.querySelector("#movie_player");
    const anuncio = !!(player && player.classList.contains("ad-showing"));
    let t = null;
    let d = null;
    if (nossa && video && !anuncio) {
      t = video.currentTime;
      d = isFinite(video.duration) && video.duration > 0 ? video.duration : null;
    }
    const durItem = item && item.dur ? item.dur : null;
    let texto;
    if (!nossa) texto = durItem ? mmss(durItem) : "";
    else if (anuncio) texto = "anúncio";
    else if (video && !isFinite(video.duration)) texto = mmss(t) + " · ao vivo";
    else texto = mmss(t) + " / " + mmss(d || durItem);
    if (el.tempo.textContent !== texto) el.tempo.textContent = texto;

    const frac = nossa && t != null && d ? Math.min(1, t / d) : 0;
    const largura = (frac * 100).toFixed(2) + "%";
    el.prog.style.width = largura;
    if (linhaAtual) {
      linhaAtual.barra.style.width = largura;
      const curto = nossa && !anuncio ? mmss(t) : anuncio ? "anúncio" : linhaAtual.tempo.textContent;
      if (linhaAtual.tempo.textContent !== curto) linhaAtual.tempo.textContent = curto;
    }

    const tocando = nossa && !!video && !video.paused && !anuncio;
    if (forcar || tocando !== ultimoTocando) {
      ultimoTocando = tocando;
      el.raiz.classList.toggle("tocando", tocando);
      el.tocar.innerHTML = tocando ? SVG.pausar : SVG.tocar;
      el.tocar.title = tocando ? "Pausar" : pl.estado === "ativa" ? "Tocar" : "Retomar a playlist";
    }
  }

  function destruir() {
    morto = true;
    clearInterval(relogio);
    clearTimeout(avisoTimer);
    trocarVideo(null);
    try {
      chrome.storage.onChanged.removeListener(aoMudarStorage);
    } catch {
      /* contexto da extensão já invalidado */
    }
    window.removeEventListener("resize", aplicarPosicao);
    if (host) host.remove();
    host = null;
    if (window.__neoChip === chip) delete window.__neoChip;
  }

  // ── partida ───────────────────────────────────────────────────────────────

  montar();
  // Manutenção (1x/s): troca de <video>, navegação SPA e extensão recarregada.
  // O tempo em si vem do `timeupdate`.
  relogio = setInterval(() => {
    if (!vivo()) return destruir();
    atualizarTempo(false);
  }, 1000);

  chrome.storage.local.get([PL_KEY, UI_KEY]).then(
    (g) => {
      // Uma mudança que chegou antes desta leitura é mais nova: vale ela.
      if (!carregou) pl = (g && g[PL_KEY]) || null;
      carregou = true;
      const u = g && g[UI_KEY];
      if (u && typeof u === "object") ui = { ...ui, ...u };
      avaliar();
    },
    () => destruir()
  );
  // Quem sou eu? O content script não sabe o id da própria guia; o worker sabe.
  chrome.runtime.sendMessage({ type: "neo-chip", op: "quem" }, (r) => {
    void chrome.runtime.lastError;
    meuTab = r && r.tabId != null ? r.tabId : null;
    if (meuTab == null) return destruir();
    avaliar();
  });

  return "montado";
})();
