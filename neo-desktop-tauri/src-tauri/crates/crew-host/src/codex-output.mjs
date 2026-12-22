import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { renameSync, writeFileSync } from 'node:fs';
import { createInterface } from 'node:readline';
import { fileURLToPath } from 'node:url';

const { NEO_CODEX_BINARY: binary, NEO_CODEX_OUTPUT_PREFIX: prefix, ...env } = process.env;
delete env.NEO_CODEX_NODE;
const args = process.argv.slice(2);
const appServer = args.includes('app-server');
const child = spawn(binary, args, {
  env: { ...env, CODEX_PATH: binary },
  stdio: ['inherit', appServer ? 'pipe' : 'inherit', 'inherit'],
});
const closed = once(child, 'close');
const forwardTerm = () => child.kill('SIGTERM');
const forwardInterrupt = () => child.kill('SIGINT');
process.on('SIGTERM', forwardTerm);
process.on('SIGINT', forwardInterrupt);

async function write(line) {
  if (!process.stdout.write(line + '\n')) await once(process.stdout, 'drain');
}

function summaryDelta(params, itemId, mode, text) {
  return write(JSON.stringify({
    jsonrpc: '2.0',
    method: 'item/reasoning/summaryTextDelta',
    params: {
      threadId: params.threadId,
      turnId: params.turnId,
      itemId,
      summaryIndex: 0,
      delta: prefix + mode + text.slice(0, 16385),
    },
  }));
}

function rememberMessagePhase(item) {
  if (typeof item.id !== 'string' || !/^[a-zA-Z0-9_-]{1,100}$/.test(item.id) ||
      !['commentary', 'final_answer'].includes(item.phase)) return;
  try {
    // ACP's standard message chunks carry the native item ID but omit its phase.
    const file = fileURLToPath(new URL('phase-' + item.id, import.meta.url));
    writeFileSync(file + '.tmp', prefix + item.phase, { mode: 0o600 });
    renameSync(file + '.tmp', file);
  } catch {
    // The ACP response remains usable if activity metadata cannot be written.
  }
}

if (appServer) {
  const streaming = new Set();
  const lines = createInterface({ input: child.stdout, crlfDelay: Infinity });
  for await (const line of lines) {
    let message;
    try {
      message = JSON.parse(line);
    } catch {
      // The adapter remains responsible for reporting invalid protocol messages.
    }
    const params = message?.params;
    const item = params?.item;
    if (item?.type === 'agentMessage') rememberMessagePhase(item);
    if (message?.method === 'item/reasoning/summaryTextDelta' && typeof params?.delta === 'string') {
      await summaryDelta(params, params.itemId, '+', params.delta);
      continue;
    }
    if (message?.method === 'item/completed' && item?.type === 'reasoning' && Array.isArray(item.summary)) {
      const summary = item.summary.filter((part) => typeof part === 'string').join('\n\n');
      if (summary) await summaryDelta(params, item.id, '=', summary);
    }
    if (message?.method === 'item/commandExecution/outputDelta' && params?.delta) {
      streaming.add(params.itemId);
    } else if (message?.method === 'item/completed' && item?.type === 'commandExecution') {
      // Codex can miss early deltas while still capturing the whole command.
      // Send the bounded snapshot before the adapter marks the tool complete.
      if (streaming.delete(item.id) && typeof item.aggregatedOutput === 'string' && item.aggregatedOutput) {
        await write(JSON.stringify({
          jsonrpc: '2.0',
          method: 'item/commandExecution/outputDelta',
          params: {
            threadId: params.threadId,
            turnId: params.turnId,
            itemId: item.id,
            delta: prefix + item.aggregatedOutput.slice(0, 16385),
          },
        }));
      }
    }
    await write(line);
  }
}

const [code, signal] = await closed;
process.off('SIGTERM', forwardTerm);
process.off('SIGINT', forwardInterrupt);
if (signal) process.kill(process.pid, signal);
else process.exitCode = code ?? 1;
