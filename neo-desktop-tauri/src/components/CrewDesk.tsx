import { useCallback, useEffect, useEffectEvent, useId, useState } from 'react';
import { channelError } from '../lib/channels';
import {
  crew, CREW_PROVIDERS_CHANGED, crewAvatarKind, crewChatProvider, type CrewAccount, type CrewAction, type CrewAgent, type CrewAgentProbe,
  type CrewDirectConversation, type CrewDomain, type CrewRoom,
} from '../lib/crew';
import { useCrewDirectWorkspace } from '../lib/crewDirectWorkspace';
import type { OpenTextDocument, UpdateRoomTextDocuments, UpdateTextDocuments } from '../lib/crewFiles';
import CrewAvatar from './CrewAvatar';
import CrewBotForm from './CrewBotForm';
import CrewBotSettings from './CrewBotSettings';
import CrewConversation from './CrewConversation';
import { CrewDirectTabs, DirectConversationPicker } from './CrewDirectTabs';
import CrewIconButton from './CrewIconButton';
import CrewRoomConversation from './CrewRoomConversation';
import { NewCrewRoom } from './CrewRoomDialogs';
import DesktopIcon from './DesktopIcon';
import { DesktopContextMenu } from './SessionDelete';
import { SearchInput } from './CrewFormControls';
import './CrewDesk.css';
import './CrewBotSettings.css';

const PROBE_STATUS = { ready: 'Conectado', needs_login: 'Login necessário', offline: 'Indisponível' };
const matches = (value: string, query: string) =>
  value.toLocaleLowerCase('pt-BR').normalize('NFD').replace(/\p{Diacritic}/gu, '').includes(query);
const normalize = (value: string) => value.trim().toLocaleLowerCase('pt-BR').normalize('NFD').replace(/\p{Diacritic}/gu, '');

export default function CrewDesk({ view, inbox, userName, roomFiles, updateRoomFiles }: {
  view: 'rooms' | 'bots'; inbox: CrewAction[]; userName: string;
  roomFiles: Record<string, OpenTextDocument[]>; updateRoomFiles: UpdateRoomTextDocuments;
}) {
  const [rooms, setRooms] = useState<CrewRoom[]>([]);
  const [agents, setAgents] = useState<CrewAgent[]>([]);
  const [accounts, setAccounts] = useState<CrewAccount[]>([]);
  const [probes, setProbes] = useState<CrewAgentProbe[]>([]);
  const [domains, setDomains] = useState<CrewDomain[]>([]);
  const [roomId, setRoomId] = useState(() => localStorage.getItem('neo-crew-room') ?? '');
  const [query, setQuery] = useState('');
  const [adding, setAdding] = useState(false);
  const [editing, setEditing] = useState<{ bot: CrewAgent; opener: HTMLButtonElement }>();
  const [botMenu, setBotMenu] = useState<{ bot: CrewAgent; opener: HTMLButtonElement; x: number; y: number }>();
  const settingsId = useId();
  const sidebarId = useId();
  const directPanelId = useId();
  const directMode = view === 'bots';
  const direct = useCrewDirectWorkspace(directMode);
  const [creatingDirect, setCreatingDirect] = useState(false);
  const [createDirectError, setCreateDirectError] = useState('');
  const [directPicker, setDirectPicker] = useState<'all' | CrewDirectConversation>();
  const [listOpen, setListOpen] = useState(() => !directMode || !window.matchMedia('(max-width: 700px)').matches);
  const [loading, setLoading] = useState(true);
  const [issues, setIssues] = useState<string[]>([]);
  const [previews, setPreviews] = useState<Record<string, string>>({});
  const bots = agents.filter((agent) => agent.enabled);
  const selectedDirect = direct.selected;
  const selectedBot = directMode ? agents.find((item) => item.id === direct.activeBotId) : undefined;
  const bot = selectedBot && { ...selectedBot, provider: crewChatProvider(selectedBot) };
  const newConversationBot = selectedBot?.enabled ? selectedBot : bots.find((agent) => agent.handle === 'neo') ?? bots[0];
  const canCreateDirect = direct.ready && !!newConversationBot && !creatingDirect;
  const room = view === 'rooms' ? rooms.find((item) => item.id === roomId) ?? rooms[0]
    : rooms.find((item) => item.id === selectedDirect?.context_id);
  const selected = room?.settings.bot_ids;
  const manualRoster = bots.filter((agent) => selected ? selected.includes(agent.id) : agent.spec.chat_instructions === undefined);
  const publications = room?.settings.bot_publications;
  const roster = bots.flatMap((agent): CrewAgent[] => {
    const published = publications?.[agent.id];
    if (!published) return manualRoster.includes(agent) ? [{ ...agent, provider: crewChatProvider(agent) }] : [];
    const { name, provider, title, description, avatar, color, instructions, neo_identity } = published.profile;
    return [{ ...agent, name, provider, spec: {
      permission_profile: 'readonly',
      chat_instructions: agent.spec.chat_instructions === undefined ? undefined : instructions ?? '',
      profile: { title, description, avatar, color, instructions, neo_identity }, profile_revision: published.revision,
    } }];
  });
  const conversationId = selectedDirect?.id ?? `${room?.id ?? 'direct'}:room`;
  const hasConversation = directMode ? !!selectedDirect && !!bot : !!room;
  const savePreview = useCallback((key: string, preview: string) => {
    setPreviews((old) => old[key] === preview ? old : { ...old, [key]: preview });
  }, []);
  const closeBotMenu = useCallback(() => setBotMenu(undefined), []);

  function selectRoom(id: string) {
    setRoomId(id);
    localStorage.setItem('neo-crew-room', id);
  }

  function selectBot(id: string) {
    if (!direct.ready || creatingDirect) return;
    const hasHistory = direct.selectBot(id);
    showDirectBot(id);
    if (!hasHistory) void createDirect(id);
  }

  function openDirect(conversation: CrewDirectConversation) {
    direct.open(conversation);
    showDirectBot(conversation.bot_id);
  }

  function showDirectBot(botId: string) {
    setEditing((current) => current?.bot.id === botId ? current : undefined);
    setDirectPicker(undefined);
    setCreateDirectError('');
    if (window.matchMedia('(max-width: 700px)').matches) setListOpen(false);
  }

  async function createDirect(botId: string, contextId: string | null = null) {
    if (!direct.ready || creatingDirect) return;
    setCreateDirectError('');
    setCreatingDirect(true);
    try {
      await direct.create(botId, contextId);
      setEditing(undefined);
      setDirectPicker(undefined);
      if (window.matchMedia('(max-width: 700px)').matches) setListOpen(false);
    } catch (failure) {
      setCreateDirectError(channelError(failure));
    } finally {
      setCreatingDirect(false);
    }
  }

  function openNewDirect() {
    if (newConversationBot) void createDirect(newConversationBot.id);
  }

  function closeBotSettings(editor: NonNullable<typeof editing>) {
    setEditing((current) => current === editor ? undefined : current);
    window.requestAnimationFrame(() => {
      if (document.activeElement !== document.body) return;
      if (editor.opener.getClientRects().length) editor.opener.focus();
      else document.getElementById(`${settingsId}-toggle`)?.focus();
    });
  }

  function toggleBotSettings(bot: CrewAgent, opener: HTMLButtonElement) {
    if (editing?.bot.id === bot.id) {
      closeBotSettings(editing);
    } else {
      openBotSettings(bot, opener);
    }
  }

  function openBotSettings(bot: CrewAgent, opener: HTMLButtonElement) {
    if (editing?.bot.id === bot.id) {
      document.getElementById(settingsId)?.querySelector('button')?.focus();
      return;
    }
    setEditing({ bot, opener });
  }

  function openBotMenu(bot: CrewAgent, opener: HTMLButtonElement, x = 0, y = 0) {
    if (x === 0 && y === 0) {
      const box = opener.getBoundingClientRect();
      x = box.left + 16;
      y = box.bottom;
    }
    setBotMenu({ bot, opener, x, y });
  }

  const refresh = useCallback(async () => {
    setLoading(true);
    const problems: string[] = [];
    try {
      const [stored, catalog, initialRoster, initialAccounts] = await Promise.allSettled([
        crew.rooms(), crew.domains(), crew.agents(), crew.accounts(),
      ]);
      if (stored.status === 'fulfilled') setRooms(stored.value.rooms);
      else problems.push('Salas indisponíveis.');
      if (initialRoster.status === 'fulfilled') setAgents(initialRoster.value.agents);
      else problems.push('Bots indisponíveis.');
      if (initialAccounts.status === 'fulfilled') setAccounts(initialAccounts.value.accounts);
      const currentDomains = catalog.status === 'fulfilled' ? catalog.value.domains : [];
      setDomains(currentDomains);
      if (catalog.status === 'rejected') problems.push('Zion indisponível.');

      const paths = [...new Set(currentDomains.flatMap((domain) => domain.repos.map((repo) => repo.path)))];
      const host = await crew.probe(paths).catch(() => null);
      setProbes(host?.agents ?? []);
      if (!host) problems.push('Sondagem do Mac indisponível.');
      if (host && catalog.status === 'fulfilled') {
        const roots = new Set(host.git_roots);
        const gitDomains = currentDomains.filter((d) => d.repos.some((repo) => roots.has(repo.path)));
        try {
          const result = await crew.sync(gitDomains.map((d) => d.slug));
          setRooms(result.rooms);
          const [roster, accountList] = await Promise.allSettled([crew.agents(), crew.accounts()]);
          if (roster.status === 'fulfilled') setAgents((current) => [
            ...roster.value.agents, ...current.filter((a) => !roster.value.agents.some((other) => a.id === other.id)),
          ]);
          if (accountList.status === 'fulfilled') setAccounts(accountList.value.accounts);
        } catch {
          problems.push('As salas do Zion não puderam ser sincronizadas.');
        }
      }
    } finally {
      setIssues(problems);
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    const timer = window.setTimeout(() => void refresh(), 0);
    return () => window.clearTimeout(timer);
  }, [refresh]);

  useEffect(() => {
    const refreshProviders = () => {
      void crew.probe([]).then((host) => setProbes(host.agents)).catch(() => {});
    };
    window.addEventListener(CREW_PROVIDERS_CHANGED, refreshProviders);
    return () => window.removeEventListener(CREW_PROVIDERS_CHANGED, refreshProviders);
  }, []);

  const refreshOpenRooms = useEffectEvent(() => {
    if (directMode || loading) return;
    void crew.rooms().then(({ rooms: latest }) => {
      // Keep any settings saved locally while this request was in flight.
      setRooms((current) => current === rooms ? latest : current);
    }).catch(() => {});
  });

  useEffect(() => {
    const timer = window.setInterval(() => {
      refreshOpenRooms();
      void crew.accounts().then((data) => setAccounts(data.accounts)).catch(() => {});
    }, 10000);
    return () => window.clearInterval(timer);
  }, []);

  function providerStatus(provider: string) {
    if (provider === 'neo') return 'Servidor';
    const probe = probes.find((p) => p.provider === provider);
    const account = accounts.find((p) => p.provider === provider);
    const usage = account?.usage?.used_pct;
    return [probe && PROBE_STATUS[probe.status], usage != null && `${Math.round(usage)}% de cota usada`].filter(Boolean).join(' · ');
  }

  const visibleRooms = rooms.filter((item) => matches(`${item.name} ${item.settings.title ?? ''}`, normalize(query)));
  const visibleBots = bots.filter((item) => matches(`${item.name} ${crewChatProvider(item)}`, normalize(query)));

  const conversationProps = {
    id: conversationId, room, bot, roster, agents, manualRoster,
    agentStatus: (agent: CrewAgent) => providerStatus(agent.provider),
    onBack: () => { setEditing(undefined); setListOpen(true); },
    onRoomUpdate: (updated: CrewRoom) => setRooms((current) => current.map((item) => item.id === updated.id ? updated : item)),
    repos: domains.find((domain) => domain.slug === room?.zion_domain)?.repos ?? [],
    files: roomFiles[conversationId] ?? [],
    updateFiles: (update: Parameters<UpdateTextDocuments>[0]) => updateRoomFiles(conversationId, update),
    inbox, onPreview: savePreview, userName,
  };
  const directComposer = selectedDirect ? direct.composer(selectedDirect) : undefined;
  const pickerBot = directPicker === 'all' ? newConversationBot : selectedBot;
  const directButtons = selectedDirect && selectedBot && <>
    <button type="button" className={`crew-context-button${selectedDirect.context_id ? ' crew-context-button--active' : ''}`}
      aria-label={`Contexto: ${selectedDirect.context_name ?? 'Sem contexto'}`}
      title={selectedDirect.context_name ?? 'Sem contexto'} aria-haspopup="dialog" disabled={creatingDirect}
      onClick={() => { setCreateDirectError(''); setDirectPicker(selectedDirect); }}>
      <DesktopIcon name="context" size={16} /><span>{selectedDirect.context_name ?? 'Sem contexto'}</span><DesktopIcon name="chevron" size={13} />
    </button>
    <CrewIconButton icon="settings" label={`Configurações de ${selectedBot.name}`}
      id={`${settingsId}-toggle`} aria-expanded={editing?.bot.id === selectedBot.id}
      aria-controls={editing?.bot.id === selectedBot.id ? settingsId : undefined}
      onClick={(event) => toggleBotSettings(selectedBot, event.currentTarget)} />
  </>;
  return <div className={`crew-desk${directMode ? ' crew-desk--direct' : ''}${listOpen || (!directMode && !hasConversation) ? ' crew-list-open' : ''}${editing ? ' crew-desk--bot-settings' : ''}`}>
    {directMode && <CrewDirectTabs tabs={direct.tabs} selected={selectedDirect} agents={agents}
      canBrowse={direct.ready && !creatingDirect} canCreate={canCreateDirect}
      sidebarId={sidebarId} panelId={directPanelId} listOpen={listOpen} buttons={directButtons} isUnread={direct.isUnread}
      onToggleList={() => setListOpen((open) => !open)} onOpen={openDirect} onClose={(id) => {
        if (id === selectedDirect?.id) setEditing(undefined);
        direct.close(id);
      }} onNew={openNewDirect} onBrowse={() => { setCreateDirectError(''); setDirectPicker('all'); }} />}
    <aside id={sidebarId} className="crew-sidebar" aria-label={view === 'rooms' ? 'Salas da Oficina' : 'Conversas com bots'}>
      <div className="crew-sidebar-top">
        <div className="crew-heading">
          <div><p>Oficina</p><h1>{view === 'rooms' ? 'Salas' : 'Bots'}</h1></div>
          <button type="button" className="crew-icon crew-add" aria-label={view === 'rooms' ? 'Nova sala' : 'Novo bot'}
            title={view === 'rooms' ? 'Nova sala' : 'Novo bot'} aria-haspopup="dialog" onClick={() => setAdding(true)}>
            <DesktopIcon name="plus" size={18} /></button>
        </div>
        <div className="crew-search">
          <SearchInput label={view === 'rooms' ? 'Buscar salas' : 'Buscar bots'} placeholder={view === 'rooms' ? 'Buscar salas' : 'Buscar bots'}
            value={query} onChange={(event) => setQuery(event.target.value)} onClear={() => setQuery('')} />
        </div>
      </div>
      <div className="crew-list-scroll">
        {view === 'rooms' ? (
          <ul className="crew-conversation-list">
            {visibleRooms.map((item) => <li key={item.id}>
              <button type="button" aria-current={item.id === room?.id ? 'true' : undefined} onClick={() => { selectRoom(item.id); setListOpen(false); }}>
                <CrewAvatar name={item.name} icon={item.settings.icon} />
                <span><strong>{item.name}</strong><small>{previews[`${item.id}:room`] || item.settings.title || item.zion_domain}</small></span>
              </button>
            </li>)}
            {!visibleRooms.length && !loading && <li className="crew-list-note">{query ? 'Nenhuma sala encontrada.' : 'Nenhuma sala disponível.'}</li>}
          </ul>
        ) : (
          <ul className="crew-conversation-list">
            {visibleBots.map((item) => <li key={item.id}>
              <button type="button" aria-current={item.id === direct.activeBotId ? 'true' : undefined} disabled={creatingDirect}
                aria-haspopup="menu" aria-expanded={botMenu?.bot.id === item.id} onClick={() => selectBot(item.id)}
                onContextMenu={(event) => {
                  event.preventDefault();
                  openBotMenu(item, event.currentTarget, event.clientX, event.clientY);
                }}
                onKeyDown={(event) => {
                  if (event.key !== 'ContextMenu' && !(event.shiftKey && event.key === 'F10')) return;
                  event.preventDefault();
                  openBotMenu(item, event.currentTarget);
                }}>
                <CrewAvatar name={item.name} kind={crewAvatarKind(item)} profile={item.spec.profile} botId={item.id} />
                <span><strong>{item.name}</strong><small>{direct.conversationForBot(item.id)?.title || item.spec.profile?.title || (item.spec.chat_instructions !== undefined
                  ? `Baseado em ${item.provider === 'claude' ? 'Claude' : item.provider === 'codex' ? 'Codex' : 'Neo'}` : providerStatus(crewChatProvider(item)) || 'Conversa direta')}</small></span>
              </button>
            </li>)}
            {!visibleBots.length && !loading && <li className="crew-list-note">{query ? 'Nenhum bot encontrado.' : 'Nenhum bot disponível.'}</li>}
          </ul>
        )}
      </div>
      <div className="crew-sidebar-footer">
        <span role="status" title={issues.join(' ')}>{loading ? 'Sincronizando…' : issues.length ? issues[0] : view === 'rooms'
          ? `${rooms.length} ${rooms.length === 1 ? 'sala' : 'salas'}`
          : `${bots.length} ${bots.length === 1 ? 'bot' : 'bots'}`}</span>
        <button type="button" className="crew-icon" disabled={loading} aria-label="Atualizar Oficina" title="Atualizar Oficina"
          onClick={() => { void refresh(); if (directMode) direct.reload(); }}><DesktopIcon name="refresh" size={15} /></button>
      </div>
    </aside>
    <main className="crew-main">
      {directMode && direct.error && <p className="crew-timeline-notice" role="status">{direct.error}</p>}
      {directMode && !directPicker && createDirectError && <p className="crew-timeline-notice crew-error" role="alert">{createDirectError}</p>}
      {directMode && directComposer && bot ? <div id={directPanelId} className="crew-direct-panel" role="tabpanel"
        aria-labelledby={`${directPanelId}-${selectedDirect?.id}`}>
        <CrewConversation key={conversationId} {...conversationProps} direct={directComposer} onReplyShown={direct.markSeen} />
      </div> : !directMode && room ? (
        <CrewRoomConversation key={conversationId} {...conversationProps} room={room} />
      ) : <div className="crew-empty">
        <CrewAvatar name="Bots" kind="neo" size="large" />
        <h2>{view === 'bots' ? 'Conversas diretas' : 'Salas da Oficina'}</h2>
        <p>{selectedDirect ? 'Carregando o bot…' : loading ? 'Carregando a Oficina…' : view === 'rooms'
          ? 'Adicione uma sala do Zion para começar.' : 'Abra uma conversa ou escolha um bot para começar.'}</p>
        {directMode && direct.ready && newConversationBot && <button type="button" className="crew-primary"
          disabled={!canCreateDirect} onClick={openNewDirect}>{creatingDirect ? 'Criando…' : 'Nova conversa'}</button>}
      </div>}
    </main>
    {directPicker && <DirectConversationPicker conversations={direct.conversations} tabs={direct.openTabs} agents={agents} rooms={rooms}
      contextOf={directPicker === 'all' ? undefined : directPicker} isUnread={direct.isUnread}
      creating={creatingDirect} createError={createDirectError} onOpen={openDirect} onRename={direct.rename}
      onClose={() => { setDirectPicker(undefined); setCreateDirectError(''); }}
      onNew={pickerBot?.enabled ? (contextId) => void createDirect(pickerBot.id, contextId) : undefined} />}
    {botMenu && <DesktopContextMenu x={botMenu.x} y={botMenu.y} ariaLabel={`Ações de ${botMenu.bot.name}`}
      onClose={closeBotMenu} onEscape={() => { closeBotMenu(); botMenu.opener.focus(); }}>
      <button type="button" role="menuitem" className="session-menu-item" onBlur={closeBotMenu} onClick={() => {
        closeBotMenu();
        openBotSettings(botMenu.bot, botMenu.opener);
      }}>
        <DesktopIcon name="settings" size={14} /> Configurações
      </button>
    </DesktopContextMenu>}
    {editing && <CrewBotSettings key={editing.bot.id} panelId={settingsId} bot={editing.bot} rooms={rooms} roomId={directMode ? undefined : room?.id} probes={probes}
      onPublicationsChange={() => { void crew.rooms().then((data) => setRooms(data.rooms)).catch(() => void refresh()); }}
      onClose={() => closeBotSettings(editing)} onSaved={(updated) => {
        setAgents((current) => current.map((item) => item.id === updated.id ? updated : item));
        // Rotinas e publicação usam a revisão atual do perfil.
        setEditing((current) => current?.bot.id === updated.id ? { ...current, bot: updated } : current);
      }} />}
    {adding && (view === 'bots' ? <CrewBotForm probes={probes} onClose={() => setAdding(false)} onSave={(created) => {
      setAgents((current) => [...current.filter((item) => item.id !== created.id), created]);
      if (created.enabled) selectBot(created.id);
      setAdding(false);
      setQuery('');
    }} /> : <NewCrewRoom domains={domains.filter((d) => !rooms.some((r) => r.zion_domain === d.slug))}
      onClose={() => setAdding(false)} onCreate={(created) => {
        setRooms((old) => old.some((item) => item.id === created.id) ? old : [...old, created]);
        selectRoom(created.id);
        setListOpen(false);
        setAdding(false);
        setQuery('');
      }} />)}
  </div>;
}
