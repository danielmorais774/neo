import assert from "node:assert/strict";
import { execFile, execFileSync } from "node:child_process";
import { mkdirSync, mkdtempSync, writeFileSync, readFileSync } from "node:fs";
import { homedir } from "node:os";
import { resolve, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { promisify } from "node:util";

const [zionCheckout] = process.argv.slice(2);
if (!zionCheckout) throw new Error("uso: node verify-zion.mjs CHECKOUT_ZION_COMPILADO");
const load = (file) => import(pathToFileURL(resolve(zionCheckout, file)).href);
const { ZionService } = await load("dist/service.js");
const { loadSettings } = await load("dist/config.js");
const { runHook } = await load("dist/hooks.js");
const { buildServer } = await load("dist/server.js");
const { Client } = await load("node_modules/@modelcontextprotocol/sdk/dist/esm/client/index.js");
const { InMemoryTransport } = await load("node_modules/@modelcontextprotocol/sdk/dist/esm/inMemory.js");

const crew = join(homedir(), "Neo/crew");
mkdirSync(crew, { recursive: true });
const root = mkdtempSync(join(crew, "f0-zion-"));
const data = join(root, "zion-data");
const worktrees = join(root, "worktrees");
const fakeRemote = "https://example.invalid/f0/neo.git";
const git = (cwd, ...args) => execFileSync("/usr/bin/git", ["-c", "core.hooksPath=/dev/null", ...args], {
  cwd, stdio: "pipe",
  env: { PATH: "/usr/bin:/bin", HOME: root, GIT_CONFIG_NOSYSTEM: "1",
         GIT_AUTHOR_NAME: "Oficina", GIT_AUTHOR_EMAIL: "oficina@example.invalid",
         GIT_COMMITTER_NAME: "Oficina", GIT_COMMITTER_EMAIL: "oficina@example.invalid" },
});

const repos = {};
for (const name of ["with-remote", "no-remote"]) {
  const origin = join(root, name);
  const tree = join(worktrees, name);
  git(root, "init", "-q", origin);
  git(origin, "commit", "--allow-empty", "-qm", "Fixture inicial");
  if (name === "with-remote") git(origin, "remote", "add", "origin", fakeRemote);
  git(origin, "worktree", "add", "-qb", "crew/f0", tree);
  repos[name] = { origin, tree };
}
const service = new ZionService(loadSettings(data));
service.init();
service.domainCreate({ slug: "f0-room", repos: Object.values(repos).map((r) => r.origin) });
service.domainCreate({ slug: "f0-other", repos: [join(root, "other")] });

const [clientWire, serverWire] = InMemoryTransport.createLinkedPair();
const server = buildServer(service);
const client = new Client({ name: "codex-acp-f0", version: "0.1.0" });
await server.connect(serverWire);
await client.connect(clientWire);
const call = async (name, args = {}) => (await client.callTool({ name, arguments: args })).structuredContent;

function hookKnown(cwd) {
  const raw = runHook("session-start", service, JSON.stringify({
    cwd, session_id: "fixture-claude-session", zion_agent: "claude_code",
  }));
  return JSON.parse(raw).hookSpecificOutput.additionalContext.includes("Zion context");
}

const missing = join(root, "vps-view", "worktrees");
const cases = {};
try {
  cases.claude_hook_with_remote = hookKnown(repos["with-remote"].tree);
  cases.claude_hook_no_remote = hookKnown(repos["no-remote"].tree);
  cases.codex_mcp_with_remote = (await call("domain_resolve", { cwd: repos["with-remote"].tree })).status;
  cases.codex_mcp_no_remote = (await call("domain_resolve", { cwd: repos["no-remote"].tree })).status;
  cases.vps_path_missing = (await call("domain_resolve", { cwd: join(missing, "with-remote") })).status;
  cases.vps_missing_with_reported_remote = (await call("domain_resolve", {
    cwd: join(missing, "with-remote"), git_remote: fakeRemote,
  })).status;
  cases.vps_session_start_after_resolve = (await call("session_start", {
    cwd: join(missing, "with-remote"), agent_session_id: "fixture-vps-session",
  })).status ?? "created";

  process.env.ZION_DOMAIN = "f0-room";
  cases.claude_hook_domain_env_only = hookKnown(repos["no-remote"].tree);
  cases.codex_mcp_domain_env_only = (await call("domain_resolve", { cwd: repos["no-remote"].tree })).status;
  service.domainCreate({ slug: "f0-room", repos: [worktrees, missing] });
  cases.claude_hook_registered_parent = hookKnown(repos["no-remote"].tree);
  cases.codex_mcp_registered_parent = (await call("domain_resolve", { cwd: repos["no-remote"].tree })).status;
  cases.vps_registered_parent = (await call("domain_resolve", { cwd: join(missing, "no-remote") })).status;
  cases.other_domain_visible = (await call("domain_list")).domains.some(({ slug }) => slug === "f0-other");

  const { session } = await call("session_start", {
    cwd: repos["no-remote"].tree, agent_session_id: "fixture-acp-id",
  });
  const record = service.findSession("fixture-acp-id", "codex");
  cases.find_session = record?.id === session && record?.domain === "f0-room";
  cases.mcp_find_session_tool = (await client.listTools()).tools.some(({ name }) => name === "find_session");
  cases.record_get_binds_session = JSON.stringify(await call("record_get", { id: session })).includes(session);
} finally {
  await client.close();
  await server.close();
}
const report = join(root, "evidence.json");
writeFileSync(report, JSON.stringify(cases, null, 2) + "\n");
console.log(report, cases);
assert.deepEqual(cases, {
  claude_hook_with_remote: true, claude_hook_no_remote: false, codex_mcp_with_remote: "known",
  codex_mcp_no_remote: "unknown", vps_path_missing: "unknown", vps_missing_with_reported_remote: "known",
  vps_session_start_after_resolve: "unknown_domain",
  claude_hook_domain_env_only: false, codex_mcp_domain_env_only: "unknown",
  claude_hook_registered_parent: true, codex_mcp_registered_parent: "known",
  vps_registered_parent: "known", other_domain_visible: true, find_session: true,
  mcp_find_session_tool: false, record_get_binds_session: true,
});

if (process.argv.includes("--live-codex") || process.argv.includes("--live-claude")) {
  // Serve only synthetic records. Use a new port and close it when the probe ends.
  const { startHttp } = await load("dist/httpServer.js");
  service.domainCreate({ slug: "f0-room", repos: [crew] });
  const local = await startHttp({ service, host: "127.0.0.1", port: 0, log: () => {} });
  try {
    const runner = fileURLToPath(new URL("./run.py", import.meta.url));
    const provider = process.argv.includes("--live-claude") ? "claude" : "codex";
    const auth = provider === "claude" ? "--claude-login" : "--auth";
    const { stdout } = await promisify(execFile)("python3",
      [runner, provider, "zion", auth, "--zion-url", local.url]);
    const run = stdout.trim();
    const record = service.records({ domain: "f0-room", kind: "session" })
      .find(({ cwd }) => cwd === join(resolve(run, ".."), "work"));
    const events = readFileSync(run, "utf8").trim().split("\n").map(JSON.parse);
    const observed = {
      agent: record?.agent ?? null,
      has_provider_session_id: Boolean(record?.agent_session_id),
      has_zion_session_id: Boolean(record?.id),
      marker_seen: events.some((event) => event.turn === "zion" && event.expected_text_seen),
    };
    const evidence = join(root, `live-${provider}.json`);
    writeFileSync(evidence, JSON.stringify(observed, null, 2) + "\n");
    console.log(evidence, observed);
    assert.equal(observed.has_zion_session_id, true);
    assert.equal(observed.marker_seen, true);
  } finally {
    await local.close();
  }
}
