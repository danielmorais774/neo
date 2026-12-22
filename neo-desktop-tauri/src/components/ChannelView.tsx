import { CrewInboxBlocks } from './CrewInbox';
import type { CrewAction } from '../lib/crew';
// A vista de um canal no centro (neo-core/docs/canais-plan.md §6, §9; C3).
//
// O canal não é uma linha do tempo de mensagens: é uma pilha de BLOCOS, cada um
// uma sessão, o mais recente embaixo (perto do compositor). A mensagem dele vai
// para o canal e o roteador do core escolhe o bloco; o "Vai para" mostra antes
// onde ela vai entrar e por quê, e "mover" corrige depois.
//
// O ChatPage continua montado por baixo (o turno da conversa não pode morrer
// porque ele abriu um canal). O envio do canal não passa pelo chat: vai pelo
// `channel_send` do Rust (stream HTTP), e a vista relê os blocos no fim.

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type KeyboardEvent } from 'react';
import RichMarkdown from './RichMarkdown';
import FileDownloads from './FileDownloads';
import { openConversation } from '../lib/activeSession';
import {
  PICK_NEW,
  RULE_NAMES,
  blockClosed,
  blockKind,
  bridgeTarget,
  channelError,
  channelSeenAt,
  channelsApi,
  closeChannel,
  getBlockIndex,
  markChannelSeen,
  notifyChannelActivity,
  onChannelActivity,
  openChannel,
  parseUtc,
  useChannels,
  whenLabel,
  type BlockMessage,
  type ChannelBlock,
  type OpenChannel,
  type RoutePreview,
  type Suggestion,
} from '../lib/channels';
import { requestLiveInChannel } from '../lib/liveStatus';
import { AgentService } from '../lib';
import { readStoredModel, readStoredProvider } from '../lib/chatPrefs';
import { collapseRetries, isFailedReply } from '../lib/retry';
import { copyToClipboard } from '../lib/clipboard';
import RetryButton from './RetryButton';
import { DeleteDialog } from './SessionDelete';
import './ChannelView.css';

const POLL_MS = 30_000;
const MESSAGES_PER_BLOCK = 6;
/** Até esta distância do fim, a vista conta como "no fim" e acompanha o que chega. */
const STICK_PX = 72;
/** A mensagem salva no bloco é a pendente se tiver o mesmo texto e não for mais velha que isto. */
const LANDED_SKEW_MS = 120_000;

type ViewMode = 'blocks' | 'timeline';

interface Pending {
  text: string;
  dest: string;
  thinking: string;
  error: string | null;
  /** Hora do envio (relógio do Mac), para achar a mensagem quando ela já estiver no bloco. */
  sentAt: number;
  /** O turno terminou; a pendente só espera a recarga que traz a resposta. */
  done: boolean;
  /** "Tentar de novo": o bloco da mensagem (já na tela) e a falha que some. */
  retry?: { blockId: string; failedId: string };
}

/** O estado do turno mostrado DENTRO do bloco onde a mensagem caiu. */
interface BlockTurn {
  thinking: string;
  error: string | null;
  done: boolean;
}

/** Comando que o turno do canal quer rodar no Mac e que pede o seu "sim". */
interface CommandCard {
  id: string;
  command: string;
  explanation: string;
}

function useBlocks(slug: string) {
  const [blocks, setBlocks] = useState<ChannelBlock[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  // O fim de um turno dispara duas recargas juntas (a do canal e a da vista): só a
  // ÚLTIMA pedida vale, senão a mais velha chegava depois e desfazia a nova.
  const seq = useRef(0);
  // setState só dentro do `.then` (reação a um sistema externo), como no
  // AudioDevicesPanel: o efeito chama reload() na montagem.
  const reload = useCallback((): Promise<void> => {
    const mine = ++seq.current;
    return channelsApi.blocks(slug, { limit: 40, messages: MESSAGES_PER_BLOCK }).then(
      (res) => {
        if (mine !== seq.current) return;
        // A API manda o mais recente primeiro; a pilha mostra o mais recente embaixo.
        setBlocks([...res.blocks].reverse());
        setError(null);
      },
      (err) => {
        if (mine === seq.current) setError(String(err));
      },
    );
  }, [slug]);

  useEffect(() => {
    // A vista remonta por canal (`key` no App): começa vazia sem precisar zerar aqui.
    void reload();
    const timer = window.setInterval(() => void reload(), POLL_MS);
    const off = onChannelActivity((changed) => {
      if (changed === slug) void reload();
    });
    return () => {
      window.clearInterval(timer);
      off();
    };
  }, [slug, reload]);

  return { blocks, error, reload };
}

/** Abre o dono de um link: bloco de canal na vista do canal, conversa no chat. */
function openOwner(sessionId: string): void {
  const slug = getBlockIndex().get(sessionId);
  if (slug) {
    openChannel(slug, sessionId);
  } else {
    closeChannel();
    openConversation(sessionId);
  }
}

function Markdown({ text }: { text: string }) {
  return (
    <div className="chv-md">
      <RichMarkdown>{text}</RichMarkdown>
    </div>
  );
}

interface MessageRowProps {
  msg: BlockMessage;
  block: ChannelBlock;
  others: ChannelBlock[];
  onMoved: () => void;
  /** Última fala do bloco, do Neo, terminando em "?", sem resposta e com o bloco ativo. */
  openQuestion?: boolean;
  /** Presente só na resposta que falhou e pode ser repetida. */
  onRetry?: () => void;
  retryDisabled?: boolean;
}

function MessageRow({ msg, block, others, onMoved, openQuestion = false, onRetry, retryDisabled }: MessageRowProps) {
  const [moveOpen, setMoveOpen] = useState(false);
  const [moveError, setMoveError] = useState<string | null>(null);
  const at = whenLabel(parseUtc(msg.created_at));

  if (msg.role === 'assistant') {
    const links = msg.links || [];
    return (
      <div className="chv-msg chv-msg-neo">
        <div className="chv-bubble chv-bubble-neo">
          <Markdown text={msg.content} />
          <FileDownloads files={msg.files} />
          {links.length ? (
            <div className="chv-links">
              {links.map((l) => (
                <button key={l.session_id} type="button" className="chv-link" onClick={() => openOwner(l.session_id)}>
                  abrir {l.title || 'conversa'}
                </button>
              ))}
            </div>
          ) : null}
        </div>
        {onRetry ? <RetryButton onRetry={onRetry} disabled={retryDisabled} /> : null}
        <span className="chv-msg-meta">
          {at}
          {openQuestion ? <span className="chv-ask"> · pergunta em aberto</span> : null}
        </span>
      </div>
    );
  }

  const move = async (target: string) => {
    if (!target) return;
    setMoveError(null);
    try {
      await channelsApi.move(msg.id, target);
      setMoveOpen(false);
      onMoved();
    } catch (err) {
      setMoveError(String(err));
    }
  };

  return (
    <div className="chv-msg chv-msg-me">
      <div className="chv-bubble chv-bubble-me">{msg.content}</div>
      <span className="chv-msg-meta">
        {msg.input_source === 'voice' ? <span className="chv-voice">voz</span> : null}
        {msg.rule ? (
          <span className="chv-rule" title={RULE_NAMES[msg.rule] || msg.rule}>
            → {msg.rule}
            {msg.moved ? ' · movida' : ''}
          </span>
        ) : null}
        <button type="button" className="chv-textbtn" aria-expanded={moveOpen} onClick={() => setMoveOpen((v) => !v)}>
          mover
        </button>
        <span>{at}</span>
      </span>
      {moveOpen ? (
        <span className="chv-move">
          <label htmlFor={`mv-${msg.id}`}>Mover para</label>
          <select id={`mv-${msg.id}`} defaultValue="" onChange={(e) => void move(e.target.value)}>
            <option value="">escolha o bloco…</option>
            <option value="new">um bloco novo</option>
            {others
              .filter((b) => b.session_id !== block.session_id)
              .map((b) => (
                <option key={b.session_id} value={b.session_id}>
                  {b.title || blockKind(b).label}
                </option>
              ))}
          </select>
          {moveError ? <span className="chv-error">{moveError}</span> : null}
        </span>
      ) : null}
    </div>
  );
}

type BlockItem = { kind: 'msg'; msg: BlockMessage } | { kind: 'quiet'; msgs: BlockMessage[] };

/** Execuções caladas seguidas viram uma linha só (agenda F3). O prompt da agenda já
 *  fica escondido, então as respostas caladas de disparos seguidos ficam lado a lado. */
function groupQuiet(msgs: BlockMessage[]): BlockItem[] {
  const out: BlockItem[] = [];
  for (const m of msgs) {
    const last = out[out.length - 1];
    if (m.role === 'assistant' && m.silenced) {
      if (last?.kind === 'quiet') last.msgs.push(m);
      else out.push({ kind: 'quiet', msgs: [m] });
    } else {
      out.push({ kind: 'msg', msg: m });
    }
  }
  return out;
}

function QuietRow({ msgs }: { msgs: BlockMessage[] }) {
  const [open, setOpen] = useState(false);
  const last = msgs[msgs.length - 1];
  return (
    <div className="chv-quiet">
      <button type="button" className="chv-quiet-head" aria-expanded={open} onClick={() => setOpen((v) => !v)}>
        <span>{msgs.length === 1 ? '1 execução calada' : `${msgs.length} execuções caladas`}</span>
        <span className="chv-quiet-why">{last.silenced}</span>
        <span className="chv-msg-meta">{whenLabel(parseUtc(last.created_at))}</span>
      </button>
      {open
        ? msgs.map((m) => (
            <div key={m.id} className="chv-quiet-item">
              <span className="chv-msg-meta">
                {whenLabel(parseUtc(m.created_at))} · {m.silenced}
              </span>
              <Markdown text={m.content} />
            </div>
          ))
        : null}
    </div>
  );
}

/** Copia o ID da sessão do bloco; o ícone troca por um instante como feedback. */
function CopySessionIdButton({ sessionId }: { sessionId: string }) {
  const [state, setState] = useState<'idle' | 'copied' | 'error'>('idle');
  const timer = useRef<number | null>(null);

  useEffect(() => () => {
    if (timer.current !== null) window.clearTimeout(timer.current);
  }, []);

  const copy = async () => {
    const ok = await copyToClipboard(sessionId);
    setState(ok ? 'copied' : 'error');
    if (timer.current !== null) window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setState('idle'), ok ? 1600 : 2600);
  };

  return (
    <button
      type="button"
      className={`chv-btn chv-icon chv-copy${state === 'copied' ? ' copied' : ''}${state === 'error' ? ' failed' : ''}`}
      aria-label="Copiar ID da sessão"
      title={state === 'copied' ? 'ID copiado' : state === 'error' ? 'Não foi possível copiar' : `Copiar ID da sessão: ${sessionId}`}
      onClick={() => void copy()}
    >
      {state === 'copied' ? (
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <polyline points="20 6 9 17 4 12" />
        </svg>
      ) : (
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <rect x="9" y="9" width="11" height="11" rx="2" />
          <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" />
        </svg>
      )}
    </button>
  );
}

interface BlockCardProps {
  block: ChannelBlock;
  all: ChannelBlock[];
  isNew: boolean;
  picked: boolean;
  onPick: () => void;
  onMoved: () => void;
  domId: string;
  /** O turno em curso, quando a mensagem dele já está neste bloco. */
  turn?: BlockTurn | null;
  /** Reenvia a mensagem dele cuja resposta falhou (lib/retry.ts). */
  onRetry: (text: string, failedId: string) => void;
  /** Já há um turno em curso neste compositor. */
  busy: boolean;
  /** A falha que está sendo repetida agora: fica escondida. */
  hideId?: string;
  /** O bloco saiu do canal e do roteador. */
  onRemoved: () => void;
}

function BlockCard({ block, all, isNew, picked, onPick, onMoved, domId, turn = null, onRetry, busy, hideId, onRemoved }: BlockCardProps) {
  const [removing, setRemoving] = useState(false);
  const kind = blockKind(block);
  const closed = blockClosed(block);
  const ponte = bridgeTarget(block);
  // O prompt da agenda não é dele: o histórico também esconde.
  const said = collapseRetries(block.messages).filter((m) => m.id !== hideId);
  const visible = said.filter((m) => !(m.role === 'user' && m.source === 'schedule'));
  const items = groupQuiet(visible);
  // Repetir só a falha que é a última fala do bloco e responde a uma mensagem DELE
  // (um disparo da agenda não se reenvia por aqui).
  const [asked, failed] = said.slice(-2);
  const retryable =
    failed?.role === 'assistant' && isFailedReply(failed.content) && asked.role === 'user' && asked.source !== 'schedule'
      ? { text: asked.content, failedId: failed.id }
      : null;
  const hidden = Math.max(0, block.message_count - block.messages.length);
  const task = block.task;
  const next = task?.next_run_at ? whenLabel(parseUtc(task.next_run_at)) : '';
  const stateAt = task?.memory_state_at ? whenLabel(parseUtc(task.memory_state_at)) : '';

  return (
    <article id={domId} className={`chv-block chv-kind-${kind.kind}${picked ? ' picked' : ''}`} aria-label={block.title || kind.label}>
      <header className="chv-block-head">
        <span className="chv-block-text">
          <span className="chv-block-row">
            <span className="chv-kind">{kind.label}</span>
            <span className="chv-block-title">{block.title || kind.label}</span>
            {isNew ? <span className="chv-new">novo</span> : null}
          </span>
          <span className="chv-block-meta">
            <span className={`chv-status${closed ? ' closed' : ''}`}>{closed ? 'encerrado' : 'ativo'}</span>
            {task ? (
              <>
                {task.only_if_changed ? <span className="chv-chip">só se mudar</span> : null}
                {task.memory ? (
                  <span className="chv-chip" title={task.memory_reason ? `memória ligada: ${task.memory_reason}` : undefined}>
                    memória
                  </span>
                ) : null}
                {!task.enabled ? <span className="chv-chip">pausada</span> : null}
                {next ? <span>próxima {next}</span> : null}
                <span>{task.run_count} execuç{task.run_count === 1 ? 'ão' : 'ões'}</span>
              </>
            ) : null}
            <span className="chv-sid">
              sessão {block.session_id.slice(0, 8)} · {block.message_count} msg{block.message_count === 1 ? '' : 's'}
            </span>
          </span>
        </span>
        <span className="chv-block-actions">
          {ponte ? (
            <button type="button" className="chv-btn" onClick={() => openOwner(ponte)}>
              abrir o original
            </button>
          ) : null}
          <button
            type="button"
            className={`chv-btn chv-icon${picked ? ' on' : ''}`}
            aria-pressed={picked}
            aria-label="Responder neste bloco"
            title={picked ? 'Respondendo aqui (clique para voltar ao roteador)' : 'Responder aqui'}
            onClick={onPick}
          >
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d="M9 17l-5-5 5-5 M4 12h11a5 5 0 0 1 5 5v2" />
            </svg>
          </button>
          <CopySessionIdButton sessionId={block.session_id} />
          <button
            type="button"
            className="chv-btn chv-icon chv-remove"
            aria-label={`Remover o bloco ${block.title || kind.label}`}
            title="Remover bloco"
            // Com um turno em curso a resposta cairia num bloco escondido.
            disabled={busy}
            onClick={() => setRemoving(true)}
          >
            <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d="M3 6h18 M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6 M10 11v6 M14 11v6 M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2" />
            </svg>
          </button>
        </span>
      </header>
      {task?.memory ? (
        // O que a próxima execução vai receber: é o que explica por que ela calou ou avisou.
        <details className="chv-state">
          <summary>
            {task.memory_state ? `estado salvo ${stateAt}` : 'nenhum estado salvo ainda'}
            {task.memory_reason ? <span className="chv-state-why"> · memória ligada: {task.memory_reason}</span> : null}
          </summary>
          {task.memory_state ? <pre className="chv-state-body">{task.memory_state}</pre> : null}
        </details>
      ) : null}
      <div className="chv-block-body">
        {hidden > 0 ? <span className="chv-hidden">{hidden} mensage{hidden === 1 ? 'm' : 'ns'} antes destas</span> : null}
        {items.map((item, i) =>
          item.kind === 'quiet' ? (
            <QuietRow key={item.msgs[0].id} msgs={item.msgs} />
          ) : (
            <MessageRow
              key={item.msg.id}
              msg={item.msg}
              block={block}
              others={all}
              onMoved={onMoved}
              onRetry={
                retryable && item.msg.id === retryable.failedId
                  ? () => onRetry(retryable.text, retryable.failedId)
                  : undefined
              }
              retryDisabled={busy}
              openQuestion={
                i === items.length - 1 &&
                item.msg.role === 'assistant' &&
                !closed &&
                item.msg.content.trim().endsWith('?')
              }
            />
          ),
        )}
        {turn?.error ? <span className="chv-error">Não foi: {turn.error}</span> : null}
        {turn && !turn.error && !turn.done ? <span className="chv-thinking">{turn.thinking}</span> : null}
      </div>
      {removing ? (
        <DeleteDialog
          heading="Remover bloco?"
          name={block.title || kind.label}
          confirmLabel="Remover"
          busyLabel="Removendo…"
          onCancel={() => setRemoving(false)}
          onConfirm={async () => {
            // O diálogo mostra o que for rejeitado: a frase do core, limpa.
            await channelsApi.removeBlock(block.session_id).catch((err) => Promise.reject(channelError(err)));
            setRemoving(false);
            onRemoved();
          }}
        >
          <p>
            O bloco sai do canal e o roteador deixa de mandar mensagens para ele. Nada é apagado do banco, mas não há
            botão para trazer de volta.
          </p>
        </DeleteDialog>
      ) : null}
    </article>
  );
}

/** Markdown → texto corrido, para a linha do tempo (uma linha por mensagem). */
function plain(text: string): string {
  return text
    .replace(/\*\*|__|`/g, '')
    .replace(/^\s*[-*]\s+/gm, '• ')
    .replace(/\s*\n+\s*/g, ' ')
    .trim();
}

function Timeline({ blocks }: { blocks: ChannelBlock[] }) {
  const rows = useMemo(() => {
    const out: { id: string; at: Date | null; block: string; who: string; text: string }[] = [];
    for (const b of blocks) {
      for (const m of collapseRetries(b.messages)) {
        if (m.role === 'user' && m.source === 'schedule') continue;
        out.push({
          id: m.id,
          at: parseUtc(m.created_at),
          block: b.title || blockKind(b).label,
          who: m.role === 'user' ? 'Você' : 'Neo',
          text: m.silenced ? `(calada: ${m.silenced}) ${plain(m.content)}` : plain(m.content),
        });
      }
    }
    return out.sort((a, b) => (a.at?.getTime() ?? 0) - (b.at?.getTime() ?? 0));
  }, [blocks]);
  if (!rows.length) return <div className="chv-empty">Nada neste canal ainda.</div>;
  return (
    <div className="chv-timeline">
      {rows.map((r) => (
        <div key={r.id} className="chv-tl-row">
          <span className="chv-tl-time">{whenLabel(r.at)}</span>
          <span className="chv-tl-text">
            <span className="chv-tl-block">{r.block}</span>
            <strong>{r.who}:</strong> {r.text.length > 400 ? `${r.text.slice(0, 400)}…` : r.text}
          </span>
        </div>
      ))}
    </div>
  );
}

/** A prévia com o modelo (J4) só depois de uma pausa e com pelo menos estas palavras. */
const JUDGE_PAUSE_MS = 550;
const JUDGE_MIN_WORDS = 2;

interface ComposerProps {
  slug: string;
  channelName: string;
  blocks: ChannelBlock[];
  pick: string | null;
  setPick: (id: string | null) => void;
  busy: boolean;
  onLive?: () => void;
  onSend: (text: string, preview: RoutePreview | null) => void;
}

function Composer({ slug, channelName, blocks, pick, setPick, busy, onLive, onSend }: ComposerProps) {
  const [text, setText] = useState('');
  const [preview, setPreview] = useState<RoutePreview | null>(null);
  const [showWhy, setShowWhy] = useState(false);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  // Os chips (canais-contexto-plan §9): o core gera depois da resposta do Neo. O bloco do
  // chip clicado fica escolhido só para a próxima mensagem.
  // Guardados com o canal de onde vieram: trocar de canal não mostra os do outro.
  const [chipsOf, setChipsOf] = useState<{ slug: string; items: Suggestion[] }>({ slug, items: [] });
  const chips = chipsOf.slug === slug ? chipsOf.items : [];
  const [chipPick, setChipPick] = useState<string | null>(null);
  // Muda quando chega mensagem em qualquer bloco (a resposta, um aviso): é quando vale
  // pedir chips novos. O core devolve os guardados se a última mensagem é a mesma.
  const stamp = useMemo(
    () => blocks.reduce((m, b) => (b.last_activity_at && b.last_activity_at > m ? b.last_activity_at : m), ''),
    [blocks],
  );
  useEffect(() => {
    let alive = true;
    channelsApi
      .suggestions(slug)
      .then((r) => {
        // Enquanto o Neo responde, nada: os chips de antes da resposta já não valem.
        if (alive) setChipsOf({ slug, items: r.waiting ? [] : r.items || [] });
      })
      .catch(() => alive && setChipsOf({ slug, items: [] }));
    return () => {
      alive = false;
    };
  }, [slug, stamp]);
  // Apagou o texto do chip: a escolha do bloco se desfaz (o "responder aqui" fica).
  const onText = (value: string) => {
    setText(value);
    if (!value.trim() && chipPick) {
      if (pick === chipPick) setPick(null);
      setChipPick(null);
    }
  };

  // Ajusta a altura do campo conforme o conteúdo (como no Chat principal).
  useEffect(() => {
    const el = inputRef.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${Math.min(el.scrollHeight, 140)}px`;
  }, [text]);

  // "Vai para": a prévia do roteador, sem gravar nada (§8). Quando o código não tem certeza
  // (`judge_wanted`, J4), depois de uma pausa o modelo leve confere: o "conferindo…" fica no
  // destino e o veredito vale para o envio (a mensagem vai para onde a prévia mostrou).
  const [checking, setChecking] = useState<string | null>(null);
  useEffect(() => {
    const t = text.trim();
    if (!t) return;
    let alive = true;
    let second: number | undefined;
    const handle = window.setTimeout(() => {
      channelsApi
        .preview(slug, t, pick)
        .then((p) => {
          if (!alive) return;
          setPreview(p);
          if (!p.judge_wanted || t.split(/\s+/).length < JUDGE_MIN_WORDS) return;
          second = window.setTimeout(() => {
            if (!alive) return;
            setChecking(t);
            channelsApi
              .preview(slug, t, pick, true)
              .then((p2) => alive && setPreview(p2))
              .catch(() => undefined)
              .finally(() => alive && setChecking(null));
          }, JUDGE_PAUSE_MS);
        })
        .catch(() => alive && setPreview(null));
    }, 350);
    return () => {
      alive = false;
      window.clearTimeout(handle);
      if (second !== undefined) window.clearTimeout(second);
    };
  }, [text, slug, pick]);
  const conferindo = !!checking && checking === text.trim();

  // Sem texto não há prévia (a última fica guardada até ele digitar de novo).
  const shown = text.trim() ? preview : null;
  const pickedBlock = pick ? blocks.find((b) => b.session_id === pick) ?? null : null;
  const targetBlock = shown?.session_id
    ? blocks.find((b) => b.session_id === shown.session_id) ?? pickedBlock
    : pickedBlock;

  const wantsNew = pick === PICK_NEW;
  const dest = shown
    ? shown.session_id
      ? shown.title
      : shown.bridge_to
        ? `${shown.title} (novo)`
        : 'bloco novo'
    : wantsNew
      ? 'bloco novo'
      : pickedBlock
        ? pickedBlock.title || blockKind(pickedBlock).label
        : null;
  // O ícone de bloco novo: some quando o roteador já ia abrir um bloco novo sozinho.
  const showNewBtn = !!dest && (wantsNew || dest !== 'bloco novo');

  const send = () => {
    const t = text.trim();
    if (!t || busy) return;
    onSend(t, shown);
    setText('');
    setPreview(null);
    setShowWhy(false);
    setChipsOf({ slug, items: [] });
    setChipPick(null);
  };

  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      send();
    }
  };

  // O chip preenche o campo e escolhe o bloco de onde saiu, só para esta mensagem (D5).
  const applySuggestion = (s: Suggestion) => {
    setText(s.text);
    setChipPick(s.session_id);
    setPick(s.session_id);
    inputRef.current?.focus();
  };
  const fromChip = !!pick && pick === chipPick;

  return (
    <div className="chv-composer">
      <div className="chv-dest">
        <div className="chv-dest-info">
          {dest ? (
            <>
              <span>Vai para</span>
              <span className="chv-dest-chip">{dest}</span>
              {conferindo ? <span className="chv-dest-checking">conferindo…</span> : null}
              {showNewBtn ? (
                <button
                  type="button"
                  className={`chv-new-btn${wantsNew ? ' on' : ''}`}
                  aria-pressed={wantsNew}
                  aria-label={wantsNew ? 'Voltar para o roteador escolher' : 'Mandar para um bloco novo'}
                  title={wantsNew ? 'Voltar para o roteador escolher' : 'Bloco novo (só esta mensagem)'}
                  onClick={() => setPick(wantsNew ? null : PICK_NEW)}
                >
                  <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                    <rect x="3" y="3" width="18" height="18" rx="5" />
                    <path d="M12 8v8M8 12h8" />
                  </svg>
                </button>
              ) : null}
              <span className="chv-dest-why">
                {shown
                  ? shown.rule === 'R1'
                    ? fromChip
                      ? 'você escolheu (sugestão)'
                      : 'você escolheu'
                    : `${shown.rule} · ${shown.why}`
                  : fromChip
                    ? 'você escolheu (sugestão)'
                    : 'você escolheu'}
              </span>
            </>
          ) : null}
        </div>
        <div className="chv-dest-controls">
          {shown ? (
            <button
              type="button"
              className="chv-textbtn chv-why-toggle"
              aria-expanded={showWhy}
              onClick={() => setShowWhy((v) => !v)}
            >
              por quê?
            </button>
          ) : null}
          <label htmlFor="chv-pick" className="chv-sr">
            Escolher o bloco
          </label>
          <select id="chv-pick" value={pick ?? ''} onChange={(e) => setPick(e.target.value || null)} className="chv-pick">
            <option value="">o roteador escolhe</option>
            <option value={PICK_NEW}>bloco novo</option>
            {[...blocks].reverse().map((b) => (
              <option key={b.session_id} value={b.session_id}>
                {b.title || blockKind(b).label}
              </option>
            ))}
          </select>
        </div>
      </div>

      {shown && showWhy ? (
        <div className="chv-why">
          <span className="chv-why-head">O roteador tenta nesta ordem; a primeira regra que serve decide. É código: o modelo leve (R4) só entra quando o código não tem certeza, e só troca com certeza alta, ou média num bloco recente ou quando o código abriria um bloco novo.</span>
          {shown.steps.map((s) => (
            <div key={s.rule} className={`chv-why-row${s.matched ? ' hit' : ''}`}>
              <span className="chv-why-rule">{s.rule}</span>
              <span>
                {RULE_NAMES[s.rule] || s.rule}
                <span className="chv-why-note">{s.note}</span>
              </span>
            </div>
          ))}
        </div>
      ) : null}

      <div className="chv-input-pill">
        <button
          type="button"
          className="chv-icon-btn"
          title="Anexar arquivo (em breve)"
          aria-label="Anexar arquivo"
          disabled
        >
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M21.44 11.05l-9.19 9.19a6 6 0 0 1-8.49-8.49l9.19-9.19a4 4 0 0 1 5.66 5.66l-9.2 9.19a2 2 0 0 1-2.83-2.83l8.49-8.48" />
          </svg>
        </button>
        <textarea
          ref={inputRef}
          className="chv-input"
          rows={1}
          value={text}
          placeholder={`Fale com o Neo no # ${channelName}...`}
          aria-label={`Mensagem para o canal ${slug}`}
          onChange={(e) => onText(e.target.value)}
          onKeyDown={onKey}
        />
        <button
          type="button"
          className="chv-icon-btn"
          title={onLive ? `Modo Live no # ${channelName}` : 'Modo Live indisponível neste canal'}
          aria-label="Modo Live (voz)"
          disabled={!onLive}
          onClick={onLive}
        >
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M12 1a3 3 0 0 0-3 3v8a3 3 0 0 0 6 0V4a3 3 0 0 0-3-3z" />
            <path d="M19 10v2a7 7 0 0 1-14 0v-2" />
            <line x1="12" y1="19" x2="12" y2="23" />
            <line x1="8" y1="23" x2="16" y2="23" />
          </svg>
        </button>
        <button
          type="button"
          className="chv-send"
          onClick={send}
          disabled={!text.trim() || busy}
          aria-label={busy ? 'Enviando…' : 'Enviar'}
          title={busy ? 'Enviando…' : 'Enviar'}
        >
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M22 2L11 13M22 2L15 22L11 13L2 9L22 2Z" />
          </svg>
        </button>
      </div>

      {/* Os chips do core (§9): só com o campo vazio; somem enquanto ele digita. */}
      {!text.trim() && chips.length ? (
        <div className="chv-suggestions" aria-label="Sugestões de mensagem">
          {chips.map((s) => (
            <button
              key={`${s.session_id}:${s.text}`}
              type="button"
              className="chv-suggestion-chip"
              title={`${s.text} — Vai para "${s.title}"`}
              onClick={() => applySuggestion(s)}
            >
              <span className="chv-suggestion-text">{s.text}</span>
            </button>
          ))}
        </div>
      ) : null}

      {targetBlock?.task ? (
        <p className="chv-composer-note">
          Perguntas aqui ficam na conversa da tarefa. A próxima execução não as recebe: o Neo recebe só o estado salvo e os últimos resultados.
        </p>
      ) : null}
    </div>
  );
}

export function ChannelView({ open, crewItems = [] }: { open: OpenChannel; crewItems?: CrewAction[] }) {
  const slug = open.slug;
  const { channels } = useChannels();
  const channel = channels.find((c) => c.slug === slug);
  const { blocks, error, reload } = useBlocks(slug);
  const [mode, setMode] = useState<ViewMode>('blocks');
  const [pick, setPick] = useState<string | null>(null);
  const [pending, setPending] = useState<Pending | null>(null);
  const [approvals, setApprovals] = useState<CommandCard[]>([]);
  // Turno mandado por ESTE compositor e ainda sem fim: a resposta dele leva a vista ao fim.
  const ownTurn = useRef(false);
  const scrollRef = useRef<HTMLDivElement>(null);
  // "Novidades desde": o visto de ANTES de abrir; abrir marca como visto agora.
  const [seenBefore] = useState<Date | null>(() => channelSeenAt(slug));
  useEffect(() => {
    markChannelSeen(slug);
    setPick(null);
    return () => markChannelSeen(slug);
  }, [slug]);

  // A mensagem pendente já salva num bloco (uma recarga no meio do turno a trouxe):
  // a bolha de baixo some e o "pensando…" passa para dentro do bloco. Antes as duas
  // ficavam na tela, a de fora e a de dentro.
  const landedIn = useMemo(() => {
    if (!pending || !blocks) return null;
    // Na nova tentativa a mensagem já está no bloco.
    if (pending.retry) return pending.retry.blockId;
    const want = pending.text.trim();
    for (const b of blocks) {
      for (const m of b.messages) {
        if (m.role !== 'user' || m.content.trim() !== want) continue;
        if ((parseUtc(m.created_at)?.getTime() ?? 0) >= pending.sentAt - LANDED_SKEW_MS) return b.session_id;
      }
    }
    return null;
  }, [pending, blocks]);

  // Rolagem presa ao fim: no fim (ou perto), tudo que chega mantém a última mensagem à
  // vista; rolou para cima para ler, ninguém puxa de volta. Decide no layout, antes da
  // pintura, para não aparecer um quadro na posição errada.
  const stick = useRef(true);
  const onScroll = useCallback(() => {
    const box = scrollRef.current;
    if (box) stick.current = box.scrollHeight - box.scrollTop - box.clientHeight <= STICK_PX;
  }, []);
  const scrolledFor = useRef<string>('');
  useLayoutEffect(() => {
    const box = scrollRef.current;
    if (!box || !blocks) return;
    const want = `${slug}:${open.focus ?? ''}:${open.nonce}:${mode}`;
    if (scrolledFor.current !== want) {
      scrolledFor.current = want;
      // Pedido de um bloco (Histórico, "Abrir no canal"): o FIM dele à vista, que é onde
      // está a última fala. O último bloco da pilha é o próprio fim do canal.
      const el = mode === 'blocks' && open.focus ? document.getElementById(`chv-${open.focus}`) : null;
      if (el && open.focus !== blocks[blocks.length - 1]?.session_id) {
        const r = el.getBoundingClientRect();
        const top = r.top - box.getBoundingClientRect().top + box.scrollTop;
        box.scrollTop =
          r.height > box.clientHeight ? top + r.height - box.clientHeight + 16 : top - (box.clientHeight - r.height) / 2;
        onScroll();
        return;
      }
      stick.current = true;
    }
    if (stick.current) box.scrollTop = box.scrollHeight;
  }, [blocks, pending, landedIn, approvals, slug, open.focus, open.nonce, mode, onScroll]);

  // A área visível muda sem mudar o conteúdo (o compositor cresce, a janela muda de
  // tamanho): quem estava no fim continua no fim.
  useEffect(() => {
    const box = scrollRef.current;
    if (!box || typeof ResizeObserver === 'undefined') return;
    const ro = new ResizeObserver(() => {
      if (stick.current) box.scrollTop = box.scrollHeight;
    });
    ro.observe(box);
    return () => ro.disconnect();
  }, []);

  // O turno do canal (compositor ou Live por canal) vem pelo gRPC, com os
  // `agent-event` marcados com o canal: "pensando…", card de comando, fim.
  useEffect(() => {
    const off = window.electronAPI?.onAgentEvent?.((event) => {
      const data = (event.data || {}) as Record<string, unknown>;
      if (String(data.channel || '') !== slug) return;
      if (event.type === 'thinking') {
        const msg = String(data.content ?? data.message ?? '');
        if (msg) setPending((p) => (p ? { ...p, thinking: msg } : p));
      } else if (event.type === 'command_request') {
        if (data.status === 'auto') return; // rodou sozinho pela política do cliente
        const id = String(data.id || '');
        if (id) {
          setApprovals((list) =>
            list.some((c) => c.id === id)
              ? list
              : [...list, { id, command: String(data.command || ''), explanation: String(data.explanation || '') }],
          );
        }
      } else if (event.type === 'complete') {
        setApprovals([]);
        setPick(null);
        // A resposta cai no bloco do assunto, que sobe para o fim da pilha (última
        // atividade): basta ficar no fim. Rolar até o bloco aqui (o `openChannel` de
        // antes) rodava com os blocos VELHOS, antes da recarga, e deixava a vista no
        // meio de um bloco que depois crescia.
        if (ownTurn.current) stick.current = true;
        ownTurn.current = false;
        // A pendente só sai junto com a recarga que traz a mensagem e a resposta, no
        // mesmo quadro: sem o vão em que ela sumia antes de aparecer no bloco.
        setPending((p) => (p ? { ...p, done: true } : p));
        void reload().then(() => setPending((p) => (p?.done ? null : p)));
      } else if (event.type === 'error') {
        setApprovals([]);
        ownTurn.current = false;
        const message = String(data.message || 'o turno falhou');
        setPending((p) => (p ? { ...p, error: message } : p));
        void reload();
      }
    });
    return () => off?.();
  }, [slug, reload]);

  const decide = (card: CommandCard, approved: boolean) => {
    window.electronAPI?.respondToPermission(card.id, approved);
    setApprovals((list) => list.filter((c) => c.id !== card.id));
  };

  const runTurn = async (turn: Pick<Pending, 'text' | 'dest' | 'retry'>, target: string | null) => {
    // Quem manda quer ver o que mandou: a vista vai para o fim e fica lá.
    stick.current = true;
    ownTurn.current = true;
    setPending({ ...turn, thinking: 'Pensando…', error: null, sentAt: Date.now(), done: false });
    try {
      // Pelo gRPC do chat com `channel` (canais-plan §8): o core escolhe o bloco,
      // e comando no Mac roda como no chat (sozinho ou com o card abaixo).
      // O mesmo modelo/provedor escolhido no chat (salvo pelo seletor); vazio = o core decide.
      await AgentService.executeWithLoop(turn.text, readStoredModel() || undefined, undefined,
        readStoredProvider() || undefined, undefined, undefined, undefined, slug, target);
    } catch (err) {
      ownTurn.current = false;
      setPending((p) => (p ? { ...p, error: String(err) } : p));
      void reload();
    }
  };

  const send = (text: string, preview: RoutePreview | null) => {
    const dest = preview ? (preview.session_id ? preview.title : 'bloco novo') : 'o roteador decide';
    // "Bloco novo" vale só para esta mensagem; o bloco escolhido em "responder aqui" continua.
    if (pick === PICK_NEW) setPick(null);
    void runTurn({ text, dest }, pick);
  };

  // A nova tentativa fica no mesmo bloco (R1), sem passar pelo roteador de novo.
  const retry = (block: ChannelBlock, text: string, failedId: string) =>
    void runTurn(
      { text, dest: block.title || blockKind(block).label, retry: { blockId: block.session_id, failedId } },
      block.session_id,
    );

  const busy = !!pending && !pending.error && !pending.done;

  const firstNew = useMemo(() => {
    if (!blocks || !seenBefore) return null;
    const b = blocks.find((x) => {
      const at = parseUtc(x.last_activity_at);
      return at !== null && at > seenBefore;
    });
    return b?.session_id ?? null;
  }, [blocks, seenBefore]);

  const desc =
    channel?.kind === 'schedule'
      ? 'Cada tarefa agendada é um bloco: as execuções e o que você perguntou sobre ela.'
      : slug === 'geral'
        ? 'O que o Neo fala sozinho (bom dia, enquanto você estava fora, rotina) e os assuntos que você abre aqui.'
        : 'Os assuntos que você abre aqui: cada um é um bloco.';

  return (
    <section className="chv" aria-label={`Canal ${slug}`}>
      <header className="chv-head">
        <div className="chv-head-row">
          <button type="button" className="chv-back" onClick={closeChannel}>
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d="M15 6l-6 6 6 6" />
            </svg>
            Voltar à conversa
          </button>
          <span className="chv-tag">Canal</span>
          <h1 className="chv-title"># {channel?.name ?? slug}</h1>
          <div role="group" aria-label="Como mostrar o canal" className="chv-modes">
            <button type="button" aria-pressed={mode === 'blocks'} onClick={() => setMode('blocks')}>
              Blocos
            </button>
            <button type="button" aria-pressed={mode === 'timeline'} onClick={() => setMode('timeline')}>
              Linha do tempo
            </button>
          </div>
          {channel?.live ? (
            <button type="button" className="chv-live" onClick={() => requestLiveInChannel(slug)}>
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <path d="M12 3a3 3 0 0 1 3 3v6a3 3 0 0 1-6 0V6a3 3 0 0 1 3-3z M5 11a7 7 0 0 0 14 0 M12 18v3" />
              </svg>
              Live no # {channel.name}
            </button>
          ) : null}
        </div>
        <div className="chv-sub">
          <span className="chv-pill">
            {blocks ? `${blocks.length} bloco${blocks.length === 1 ? '' : 's'}` : '…'}
          </span>
          <span className="chv-pill">ordem: última atividade</span>
          <span className="chv-desc">{desc}</span>
        </div>
      </header>

      <div className="chv-scroll" ref={scrollRef} onScroll={onScroll}>
        <div className="chv-stack">
          {crewItems.length > 0 && <CrewInboxBlocks items={crewItems} />}
          {error && !blocks ? <div className="chv-empty chv-error">O canal não carregou: {error}</div> : null}
          {!blocks && !error ? <div className="chv-empty">Carregando o canal…</div> : null}
          {blocks && !blocks.length && !pending && !crewItems.length ? (
            <div className="chv-empty">
              {channel?.kind === 'schedule'
                ? 'Nenhuma tarefa rodou ainda. Cada tarefa ganha o bloco dela no primeiro disparo.'
                : slug === 'geral'
                  ? 'Nada aqui ainda. O bom dia e o que chegar enquanto você estiver fora aparecem aqui.'
                  : 'Nada aqui ainda. Escreva abaixo para abrir o primeiro bloco.'}
            </div>
          ) : null}
          {blocks && mode === 'timeline' ? <Timeline blocks={blocks} /> : null}
          {blocks && mode === 'blocks'
            ? blocks.map((b) => (
                <div key={b.session_id} className="chv-slot">
                  {firstNew === b.session_id ? (
                    <div className="chv-newline">
                      <span />
                      novidades desde {whenLabel(seenBefore)}
                      <span />
                    </div>
                  ) : null}
                  <BlockCard
                    block={b}
                    all={blocks}
                    domId={`chv-${b.session_id}`}
                    isNew={!!seenBefore && (parseUtc(b.last_activity_at)?.getTime() ?? 0) > seenBefore.getTime()}
                    picked={pick === b.session_id}
                    turn={
                      pending && landedIn === b.session_id
                        ? { thinking: pending.thinking, error: pending.error, done: pending.done }
                        : null
                    }
                    onRetry={(text, failedId) => retry(b, text, failedId)}
                    busy={busy}
                    hideId={
                      pending?.retry?.blockId === b.session_id && !pending.error ? pending.retry.failedId : undefined
                    }
                    onRemoved={() => {
                      if (pick === b.session_id) setPick(null);
                      void reload();
                      notifyChannelActivity(slug);
                    }}
                    onPick={() => setPick(pick === b.session_id ? null : b.session_id)}
                    onMoved={() => {
                      void reload();
                      notifyChannelActivity(slug);
                    }}
                  />
                </div>
              ))
            : null}
          {pending && !landedIn ? (
            <div className="chv-pending">
              <div className="chv-msg chv-msg-me">
                <div className="chv-bubble chv-bubble-me">{pending.text}</div>
                <span className="chv-msg-meta">→ {pending.dest}</span>
              </div>
              {pending.error ? (
                <span className="chv-error">Não foi: {pending.error}</span>
              ) : !pending.done ? (
                <span className="chv-thinking">{pending.thinking}</span>
              ) : null}
            </div>
          ) : null}
          {approvals.map((card) => (
            <div key={card.id} className="chv-approval" role="group" aria-label="Comando pedindo permissão">
              <span className="chv-approval-head">O Neo quer rodar no seu Mac:</span>
              {card.explanation ? <span className="chv-approval-why">{card.explanation}</span> : null}
              <code className="chv-approval-cmd">{card.command}</code>
              <span className="chv-approval-actions">
                <button type="button" className="chv-btn on" onClick={() => decide(card, true)}>
                  Aprovar
                </button>
                <button type="button" className="chv-btn" onClick={() => decide(card, false)}>
                  Recusar
                </button>
              </span>
            </div>
          ))}
        </div>
      </div>

      <Composer
        slug={slug}
        channelName={channel?.name ?? slug}
        blocks={blocks ?? []}
        pick={pick}
        setPick={setPick}
        busy={busy}
        onLive={channel?.live ? () => requestLiveInChannel(slug) : undefined}
        onSend={send}
      />
    </section>
  );
}

export default ChannelView;
