import { useLayoutEffect, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { channelError } from '../lib/channels';
import { crewAvatarKind, type CrewAgent, type CrewDirectConversation, type CrewRoom } from '../lib/crew';
import CrewAvatar from './CrewAvatar';
import CrewDialog, { CrewDialogActions } from './CrewDialog';
import CrewIconButton from './CrewIconButton';
import { CrewButton, SearchInput, SelectInput, TextInput } from './CrewFormControls';
import './CrewDirectTabs.css';

function BotAvatar({ bot }: { bot?: CrewAgent }) {
  return <CrewAvatar name={bot?.name ?? 'Bot'} kind={bot && crewAvatarKind(bot)} profile={bot?.spec.profile}
    botId={bot?.id} size="small" />;
}

export function CrewDirectTabs({
  tabs, selected, agents, buttons, canBrowse, canCreate, listOpen, sidebarId, panelId,
  onToggleList, onOpen, onClose, onNew, onBrowse, isUnread,
}: {
  tabs: CrewDirectConversation[]; selected?: CrewDirectConversation; agents: CrewAgent[]; buttons?: ReactNode;
  canBrowse: boolean; canCreate: boolean; listOpen: boolean; sidebarId: string; panelId: string;
  onToggleList: () => void; onOpen: (conversation: CrewDirectConversation) => void; onClose: (id: string) => void;
  onNew: () => void; onBrowse: () => void; isUnread: (conversation: CrewDirectConversation) => boolean;
}) {
  const strip = useRef<HTMLDivElement>(null);
  const create = useRef<HTMLButtonElement>(null);
  const focusAfterClose = useRef(false);
  const selectedId = selected?.id;

  useLayoutEffect(() => {
    const root = strip.current;
    const active = root?.querySelector<HTMLButtonElement>('[aria-selected="true"]');
    if (root && active) {
      const tab = active.parentElement!.getBoundingClientRect();
      const visible = root.getBoundingClientRect();
      if (tab.left < visible.left) root.scrollLeft += tab.left - visible.left;
      if (tab.right > visible.right) root.scrollLeft += tab.right - visible.right;
    }
    if (focusAfterClose.current) {
      (active ?? create.current)?.focus();
      focusAfterClose.current = false;
    }
  }, [selectedId, tabs.length, listOpen]);

  function close(id: string) {
    focusAfterClose.current = true;
    onClose(id);
  }

  return <header className="crew-direct-header">
    <CrewIconButton icon="sidebar" label={listOpen ? 'Recolher lista de bots' : 'Mostrar lista de bots'}
      aria-expanded={listOpen} aria-controls={sidebarId} onClick={onToggleList} />
    <div className="crew-direct-tabs" ref={strip} role="tablist" aria-label="Conversas abertas">
      {tabs.map((conversation, index) => {
        const bot = agents.find((agent) => agent.id === conversation.bot_id);
        const current = conversation.id === selectedId;
        const status = conversation.in_progress ? 'Respondendo' : isUnread(conversation) ? 'Resposta nova' : '';
        const label = [conversation.title, bot?.name, conversation.context_name ?? 'Sem contexto', status].filter(Boolean).join(' · ');
        return <div className="crew-direct-tab" key={conversation.id} role="presentation" data-active={current}>
          <button type="button" role="tab" id={`${panelId}-${conversation.id}`} aria-controls={panelId}
            aria-selected={current} tabIndex={current ? 0 : -1} title={label} aria-label={label}
            onClick={() => onOpen(conversation)} onKeyDown={(event) => {
              if (event.key === 'Delete') { event.preventDefault(); close(conversation.id); return; }
              const destination = event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length - 1
                : event.key === 'ArrowLeft' ? (index + tabs.length - 1) % tabs.length
                  : event.key === 'ArrowRight' ? (index + 1) % tabs.length : -1;
              if (destination < 0) return;
              event.preventDefault();
              const next = tabs[destination];
              onOpen(next);
              document.getElementById(`${panelId}-${next.id}`)?.focus();
            }}>
            <BotAvatar bot={bot} />
            <span className="crew-direct-tab-title">{conversation.title}</span>
            {status && <span className="crew-direct-activity" data-busy={conversation.in_progress} aria-hidden="true" />}
          </button>
          <CrewIconButton icon="close" size={14} label={`Fechar ${conversation.title}`} onClick={() => close(conversation.id)} />
        </div>;
      })}
    </div>
    <CrewIconButton ref={create} icon="plus" label="Nova conversa" disabled={!canCreate} onClick={onNew} />
    <CrewIconButton icon="chevron" className="crew-direct-browse" size={16} label="Todas as conversas"
      disabled={!canBrowse} aria-haspopup="dialog" onClick={onBrowse} />
    {buttons && <div className="crew-direct-tools">{buttons}</div>}
  </header>;
}

export function DirectConversationPicker({
  conversations, tabs, agents, rooms, contextOf, creating, createError, onOpen, onNew, onRename, onClose, isUnread,
}: {
  conversations: CrewDirectConversation[]; tabs: CrewDirectConversation[]; agents: CrewAgent[]; rooms: CrewRoom[];
  contextOf?: CrewDirectConversation; onOpen: (conversation: CrewDirectConversation) => void;
  creating: boolean; createError: string; onNew?: (contextId: string | null) => void;
  onRename: (id: string, title: string) => Promise<void>;
  onClose: () => void; isUnread: (conversation: CrewDirectConversation) => boolean;
}) {
  const [context, setContext] = useState(contextOf?.context_id ?? '');
  const [query, setQuery] = useState('');
  const [editing, setEditing] = useState<CrewDirectConversation>();
  const [title, setTitle] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const visible = conversations.filter((conversation) => {
    if (contextOf && (contextOf.bot_id !== conversation.bot_id || context !== (conversation.context_id ?? ''))) return false;
    const name = agents.find((agent) => agent.id === conversation.bot_id)?.name ?? '';
    return `${conversation.title} ${name} ${conversation.context_name ?? ''}`.toLocaleLowerCase('pt-BR')
      .includes(query.trim().toLocaleLowerCase('pt-BR'));
  });

  async function rename(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!editing || !title.trim() || busy) return;
    setBusy(true);
    setError('');
    try { await onRename(editing.id, title.trim()); setEditing(undefined); }
    catch (failure) { setError(channelError(failure)); }
    finally { setBusy(false); }
  }

  return <CrewDialog title={editing ? 'Renomear conversa' : contextOf ? 'Contexto da conversa' : 'Todas as conversas'}
    icon={contextOf ? 'context' : 'chat'} busy={busy || creating} onClose={onClose}>
    {editing ? <form className="crew-modal-form" onSubmit={(event) => void rename(event)}>
      <TextInput label="Título" autoFocus value={title} maxLength={120} disabled={busy} onChange={(event) => setTitle(event.target.value)} />
      {error && <p className="crew-error" role="alert">{error}</p>}
      <CrewDialogActions>
        <CrewButton disabled={busy} onClick={() => setEditing(undefined)}>Cancelar</CrewButton>
        <CrewButton type="submit" variant="primary" disabled={busy || !title.trim()}>Salvar título</CrewButton>
      </CrewDialogActions>
    </form> : <div className="crew-modal-form">
      {contextOf ? <SelectInput label="Projeto" value={context} disabled={creating} onChange={(event) => setContext(event.target.value)}>
        <option value="">Sem contexto</option>
        {contextOf.context_id && !rooms.some((room) => room.id === contextOf.context_id)
          && <option value={contextOf.context_id}>{contextOf.context_name}</option>}
        {rooms.map((room) => <option key={room.id} value={room.id}>{room.name}</option>)}
      </SelectInput> : <SearchInput label="Buscar conversa" hideLabel={false}
        value={query} disabled={creating} onChange={(event) => setQuery(event.target.value)} />}
      <ul className="crew-direct-catalog">
        {visible.map((conversation) => {
          const bot = agents.find((agent) => agent.id === conversation.bot_id);
          const open = tabs.some((tab) => tab.id === conversation.id);
          const details = [bot?.name, conversation.context_name ?? 'Sem contexto', open ? 'Aberta' : '',
            conversation.in_progress ? 'Respondendo' : isUnread(conversation) ? 'Resposta nova' : ''].filter(Boolean);
          return <li key={conversation.id}>
            <button type="button" className="crew-direct-catalog-row" disabled={creating} onClick={() => onOpen(conversation)}>
              <BotAvatar bot={bot} />
              <span><strong>{conversation.title}</strong><small>{details.join(' · ')}</small></span>
            </button>
            <CrewIconButton icon="edit" size={15} label={`Renomear ${conversation.title}`} disabled={creating} onClick={() => {
              setEditing(conversation); setTitle(conversation.title); setError('');
            }} />
          </li>;
        })}
      </ul>
      {!visible.length && <p className="crew-list-note">Nenhuma conversa encontrada.</p>}
      {createError && <p className="crew-error" role="alert">{createError}</p>}
      {onNew && <CrewDialogActions>
        <CrewButton variant="primary" disabled={creating || (!!context && !rooms.some((room) => room.id === context))}
          onClick={() => onNew(context || null)}>{creating ? 'Criando…' : 'Nova conversa'}</CrewButton>
      </CrewDialogActions>}
    </div>}
  </CrewDialog>;
}
