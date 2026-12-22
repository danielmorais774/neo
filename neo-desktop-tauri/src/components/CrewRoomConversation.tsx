import { useCallback, useEffect, useEffectEvent, useId, useLayoutEffect, useRef, useState, type ComponentProps, type FormEvent } from 'react';
import { channelError } from '../lib/channels';
import { crew, crewReplyIsLater, type CrewRoom, type CrewThread } from '../lib/crew';
import CrewConversation from './CrewConversation';
import CrewIconButton from './CrewIconButton';
import DesktopIcon from './DesktopIcon';
import { TextInput } from './CrewFormControls';
import { useCrewRoomDraft } from './crewRoomDraft';

const selectedKey = (roomId: string) => `neo-crew-thread:${roomId}`;
const seenKey = (threadId: string) => `neo-crew-thread-seen:${threadId}`;
const replyTime = new Intl.DateTimeFormat('pt-BR', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' });

const isUnread = ({ id, last_reply_at }: CrewThread) => {
  if (!last_reply_at) return false;
  const seen = localStorage.getItem(seenKey(id));
  return !seen || crewReplyIsLater(last_reply_at, seen);
};

export default function CrewRoomConversation(props: ComponentProps<typeof CrewConversation> & { room: CrewRoom }) {
  const roomId = props.room.id;
  const roomSettings = useCrewRoomDraft(props.room, props.manualRoster, props.agents, props.onRoomUpdate);
  const [threads, setThreads] = useState<CrewThread[]>([]);
  const [selected, setSelected] = useState(() => localStorage.getItem(selectedKey(roomId)));
  const [expanded, setExpanded] = useState(false);
  const [editing, setEditing] = useState<string>();
  const [title, setTitle] = useState('');
  const [busy, setBusy] = useState(false);
  const [loadError, setLoadError] = useState('');
  const [editError, setEditError] = useState('');
  const [stagesOpen, setStagesOpen] = useState(false);
  const [, setSeenVersion] = useState(0);
  const revision = useRef(0);
  const pickerRef = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const restoreTrigger = useRef(false);
  const menuId = useId();
  const thread = threads.find((item) => item.id === selected) ?? threads.find((item) => item.is_default);
  const hasUnread = threads.some((item) => item.id !== thread?.id && isUnread(item));

  useEffect(() => {
    let active = true;
    let timer: number;
    async function load() {
      const requestRevision = revision.current;
      try {
        const result = await crew.threads(roomId);
        if (active && revision.current === requestRevision) {
          setThreads(result.threads);
          setLoadError('');
        }
      } catch (error) {
        if (active) setLoadError(channelError(error));
      } finally {
        if (active) timer = window.setTimeout(() => void load(), 3000);
      }
    }
    void load();
    return () => { active = false; window.clearTimeout(timer); };
  }, [roomId]);

  useEffect(() => {
    if (!expanded || busy) return;
    function dismiss(event: PointerEvent) {
      if (pickerRef.current?.contains(event.target as Node)) return;
      setExpanded(false);
      setEditing(undefined);
    }
    document.addEventListener('pointerdown', dismiss);
    return () => document.removeEventListener('pointerdown', dismiss);
  }, [expanded, busy]);

  useLayoutEffect(() => {
    if (expanded && !editing) pickerRef.current?.querySelector<HTMLButtonElement>('[aria-current="true"]')?.focus();
    if (!expanded && !busy && restoreTrigger.current) {
      restoreTrigger.current = false;
      trigger.current?.focus();
    }
  }, [expanded, editing, busy, thread?.id]);

  const markSeen = useCallback((threadId: string, at: string) => {
    const previous = localStorage.getItem(seenKey(threadId));
    if (previous && !crewReplyIsLater(at, previous)) return;
    localStorage.setItem(seenKey(threadId), at);
    setSeenVersion((version) => version + 1);
  }, []);

  function select(id: string) {
    restoreTrigger.current = true;
    setSelected(id);
    setExpanded(false);
    setEditing(undefined);
    setEditError('');
    localStorage.setItem(selectedKey(roomId), id);
  }

  async function save(event?: FormEvent<HTMLFormElement>) {
    event?.preventDefault();
    if (busy || (event && (!editing || !title.trim()))) return;
    setBusy(true);
    setEditError('');
    try {
      const saved = event && editing
        ? await crew.renameThread(roomId, editing, title.trim())
        : await crew.createThread(roomId, 'Nova conversa');
      revision.current += 1;
      setThreads((current) => current.some((item) => item.id === saved.id)
        ? current.map((item) => item.id === saved.id ? { ...item, ...saved } : item)
        : [...current, saved]);
      if (event) setEditing(undefined);
      else select(saved.id);
    } catch (error) {
      setEditError(channelError(error));
    } finally {
      setBusy(false);
    }
  }

  const createFromShortcut = useEffectEvent((event: KeyboardEvent) => {
    if (event.defaultPrevented || event.repeat || event.isComposing || event.key.toLowerCase() !== 'n' ||
      !(event.metaKey || event.ctrlKey) || event.shiftKey || event.altKey || !thread || busy ||
      !pickerRef.current?.getClientRects().length || document.querySelector('dialog[open]')) return;
    event.preventDefault();
    void save();
  });

  useEffect(() => {
    const shortcut = (event: KeyboardEvent) => createFromShortcut(event);
    document.addEventListener('keydown', shortcut);
    return () => document.removeEventListener('keydown', shortcut);
  }, []);

  const picker = <div className="crew-thread-picker" ref={pickerRef} onKeyDown={(event) => {
    if (!expanded || busy) return;
    if (event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      if (editing) setEditing(undefined);
      else { setExpanded(false); trigger.current?.focus(); }
      return;
    }
    if (editing || !event.target || !(event.target instanceof HTMLButtonElement) ||
      !event.target.matches('.crew-thread-choice') || !['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) return;
    event.preventDefault();
    const choices = Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>('.crew-thread-choice'));
    const current = choices.indexOf(event.target);
    const next = event.key === 'Home' ? 0 : event.key === 'End' ? choices.length - 1
      : (current + (event.key === 'ArrowDown' ? 1 : -1) + choices.length) % choices.length;
    choices[next]?.focus();
  }}>
    <button ref={trigger} type="button" className="crew-thread-trigger" disabled={!thread || busy}
      aria-label={`Conversas da sala${thread ? `, ${thread.title}` : ''}${hasUnread ? ', resposta nova em outra conversa' : ''}`}
      aria-expanded={expanded} aria-controls={expanded ? menuId : undefined}
      onClick={() => { setExpanded(!expanded); setEditing(undefined); setEditError(''); }}>
      <span>{thread?.title ?? (loadError ? 'Conversas indisponíveis' : 'Carregando conversas…')}</span>
      {hasUnread && <i aria-hidden="true" className="crew-thread-dot" />}
      <DesktopIcon name="chevron" size={12} />
    </button>
    <CrewIconButton icon="newChat" label="Nova conversa" aria-keyshortcuts="Meta+N Control+N" disabled={!thread || busy} onClick={() => void save()} />
    {expanded && <div id={menuId} className="crew-thread-menu" role="group" aria-label="Conversas da sala">
      <small>Conversas da sala · {threads.length}</small>
      {editing ? <form className="crew-thread-rename" onSubmit={(event) => void save(event)}>
        <TextInput label="Nome da conversa" hideLabel compact autoFocus maxLength={160} value={title} disabled={busy}
          onChange={(event) => setTitle(event.target.value)} />
        <div className="crew-thread-rename-actions">
          <button type="button" className="crew-secondary" disabled={busy} onClick={() => { setEditing(undefined); setEditError(''); }}>Cancelar</button>
          <button type="submit" className="crew-primary" disabled={busy || !title.trim()}>Salvar nome</button>
        </div>
      </form> : <>
        <ul className="crew-thread-options">
          {threads.map((item) => {
            const unread = isUnread(item);
            return <li key={item.id} data-selected={item.id === thread?.id}>
              <button type="button" className="crew-thread-choice" aria-current={item.id === thread?.id ? 'true' : undefined}
                disabled={busy} onClick={() => select(item.id)}>
                <strong>{item.title}</strong>
                <span className="crew-thread-meta">
                  {item.in_progress && <span className="crew-thread-running"><i className="crew-thread-dot" />Em andamento</span>}
                  {unread && <span className="crew-thread-unread"><i className="crew-thread-dot" />Resposta nova</span>}
                  {item.last_reply_at && <time dateTime={item.last_reply_at}>{replyTime.format(new Date(item.last_reply_at))}</time>}
                </span>
              </button>
              <CrewIconButton icon="edit" label={`Renomear conversa ${item.title}`} disabled={busy}
                onClick={() => { setTitle(item.title); setEditing(item.id); setEditError(''); }} />
            </li>;
          })}
        </ul>
        <button type="button" className="crew-secondary crew-thread-create" disabled={busy} onClick={() => void save()}>
          <DesktopIcon name="plus" size={15} /> Nova conversa <kbd aria-hidden="true">⌘N</kbd>
        </button>
      </>}
      {(editError || loadError) && <p role="status" className="crew-error">{editError || loadError}</p>}
    </div>}
    {!expanded && (editError || loadError) && <p role="status" className="crew-thread-error crew-error">{editError || loadError}</p>}
  </div>;

  return <CrewConversation {...props} roomSettings={roomSettings} key={thread?.id ?? 'loading'} thread={thread} threadPicker={picker}
    onReplyShown={markSeen} roomStages={{ open: stagesOpen, setOpen: setStagesOpen }} />;
}
