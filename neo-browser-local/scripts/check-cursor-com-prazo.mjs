import { readFileSync } from "node:fs";

// Checagem do prazo do cursor no `turnEnded` e no `setSessionActiveTab`.
// Rode com: node scripts/check-cursor-com-prazo.mjs
//
// Caso: teste f391d5ca (03/12). O `turnEnded` do fim do job passou dos 3 s do
// desktop: ele publica o estado do cursor em TODAS as abas do grupo da sessão e
// espera cada uma responder. O release não fecha a aba, então o grupo acumula
// abas de jobs antigos, e uma aba congelada pelo navegador não responde nunca.
// A limpeza do estado vem antes; o que segurava era só o cursor, que é enfeite.
//
// O background.js não é importável: as classes e funções do topo (até o
// `new BrowserBackend()`) são avaliadas com o `chrome` dublado.
const src = readFileSync(new URL("../background.js", import.meta.url), "utf8");
const corpo = src.slice(0, src.indexOf("const backend = new BrowserBackend();"));

const SESSAO = { session_id: "neo-browser-local", turn_id: "t1" };
const GRUPO = 7;
const VIVA = 10; // a aba do job
const CONGELADA = 11; // aba antiga do grupo: mensagem nenhuma volta

const nunca = () => new Promise(() => {});
const chrome = {
  debugger: { onDetach: { addListener() {} }, async detach() {} },
  tabs: {
    async query({ groupId }) {
      return groupId === GRUPO
        ? [{ id: VIVA, groupId, url: "http://localhost:3000/" }, { id: CONGELADA, groupId, url: "https://x/" }]
        : [];
    },
    sendMessage(tabId) {
      return tabId === CONGELADA ? nunca() : Promise.resolve({ ok: true });
    },
  },
  scripting: {
    executeScript({ target }) {
      return target.tabId === CONGELADA ? nunca() : Promise.resolve([]);
    },
  },
  storage: { local: { async get() { return {}; }, async set() {} } },
  // Só o registro de ouvintes do topo do arquivo; nenhum é disparado aqui.
  runtime: { onInstalled: { addListener() {} } },
};

const { BrowserBackend } = new Function("chrome", corpo + "\nreturn { BrowserBackend };")(chrome);

function novoBackend() {
  const estado = { chromeGroupId: GRUPO, activeTabId: VIVA, tabOrigins: {} };
  const backend = new BrowserBackend();
  backend.store = {
    saves: 0,
    async getSession() { return estado; },
    async save() { this.saves++; },
    async removeSession() {},
  };
  backend.activeTabsBySession.set(SESSAO.session_id, VIVA);
  return { backend, estado };
}

async function dentroDe(ms, promessa) {
  let timer;
  const prazo = new Promise((_, reject) => { timer = setTimeout(() => reject(new Error(`passou de ${ms} ms`)), ms); });
  try {
    return await Promise.race([promessa, prazo]);
  } finally {
    clearTimeout(timer);
  }
}

let falhas = 0;
async function caso(nome, fn) {
  try {
    await fn();
    console.log(`ok   ${nome}`);
  } catch (e) {
    falhas++;
    console.log(`FALHA ${nome}: ${e.message}`);
  }
}

await caso("turnEnded termina com uma aba do grupo que não responde", async () => {
  const { backend, estado } = novoBackend();
  await dentroDe(2500, backend.turnEnded(SESSAO));
  if (estado.activeTabId !== null) throw new Error("a aba ativa não foi zerada");
  if (backend.activeTabsBySession.has(SESSAO.session_id)) throw new Error("a sessão segue com aba ativa");
});

await caso("setSessionActiveTab não espera o cursor de uma aba que não responde", async () => {
  const { backend, estado } = novoBackend();
  await dentroDe(2500, backend.setSessionActiveTab(SESSAO.session_id, CONGELADA));
  if (estado.activeTabId !== CONGELADA) throw new Error("a aba ativa não foi gravada");
});

await caso("o cursor da aba viva continua sendo publicado", async () => {
  const { backend } = novoBackend();
  if ((await backend.publishCursorState(VIVA)) !== true) throw new Error("publicação da aba viva falhou");
});

process.exit(falhas ? 1 : 0);
