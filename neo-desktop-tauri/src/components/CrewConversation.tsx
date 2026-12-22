import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import type { FormEvent, ReactNode } from 'react';
import { fromMarkdown } from 'mdast-util-from-markdown';
import type { Nodes } from 'mdast';
import { channelError } from '../lib/channels';
import {
  crew, crewAvatarKind, type CrewAction, type CrewAgent, type CrewDomain, type CrewPanel, type CrewPanelProvider,
  type CrewMessageRef, type CrewPlannerTarget, type CrewPlannerWork, type CrewQuote, type CrewRecipe, type CrewRoom,
  type CrewTask, type CrewThread, type CrewThreadNotice, type CrewWorkspace,
} from '../lib/crew';
import { crewFiles, type LoadTextDocument, type OpenTextDocument, type UpdateTextDocuments } from '../lib/crewFiles';
import type { DirectComposer } from '../lib/crewDirectWorkspace';
import { isWork, selectWork } from '../lib/crewDetails';
import CrewAvatar from './CrewAvatar';
import CrewTaskCard, { CrewAgentReply } from './CrewTaskCard';
import CrewMessageActions from './CrewMessageActions';
import CrewRoomSettings from './CrewRoomSettings';
import type { CrewRoomDraft } from './crewRoomDraft';
import CrewWorkspaceSettings from './CrewWorkspaceSettings';
import CrewRoomPanel, { type RoomPanel } from './CrewRoomPanel';
import CrewIconButton, { CrewCopyButton } from './CrewIconButton';
import CrewStageDrawer from './CrewStageDrawer';
import CrewWorkDetails from './CrewWorkDetails';
import CrewPlannerCard from './CrewPlannerCard';
import CrewTextFiles from './CrewTextFiles';
import { CrewFileLinks } from './CrewFileLinks';
import DesktopIcon from './DesktopIcon';
import { ChoiceInput, SelectInput } from './CrewFormControls';

type Mode = 'chat' | CrewRecipe;
type Phase = { plan: string; phase: string };
type Resume = { session: string; provider: string };
const DOCK_SHRINKS_HEADER = import.meta.env.VITE_NEO_CREW_DOCK_SHRINK_HEADER !== 'false';
const MODE_LABEL: Record<Mode, string> = {
  chat: 'Conversa', solo: 'Execução com Claude', build_review: 'Claude com revisão',
  plan_phase: 'Executar fase', resume: 'Retomar sessão', panel: 'Painel de pareceres',
};
const isReader = (agent: CrewAgent): agent is CrewAgent & { provider: CrewPanelProvider } =>
  agent.provider === 'claude' || agent.provider === 'codex';
const LEADING_MENTIONS = /^\s*@[\w-]+(?=$|[\s.,;:!?])(?:(?:\s*,\s*|\s+e\s+|\s+)@[\w-]+(?=$|[\s.,;:!?]))*/i;
const LEADING_MENTION = /^\s*@([\w-]+)(?=$|[\s.,;:!?])/i;
// Same mention rules as core/crew/chat.py:room_handles.
function mentionHandles(roster: CrewAgent[]): Record<string, string> {
  const entries = roster.map((agent) => {
    const alias = agent.name.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase()
      .replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'bot';
    return { agent, alias, short: `${alias}-${agent.id.slice(0, 6)}` };
  });
  return Object.fromEntries(entries.map(({ agent, alias, short }) => {
    const nativeDefault = agent.spec.chat_instructions === undefined && agent.handle === alias;
    const ambiguous = ['todos', 'everyone'].includes(alias) || (!nativeDefault
      && entries.some((other) => other.agent.id !== agent.id && other.alias === alias));
    if (!ambiguous) return [agent.id, alias];
    const shortTaken = entries.some((other) => other.alias === short
      || (other.agent.id !== agent.id && other.short === short));
    return [agent.id, shortTaken ? `${alias}--${agent.id}` : short];
  }));
}
const hour = new Intl.DateTimeFormat('pt-BR', { hour: '2-digit', minute: '2-digit' });
const day = new Intl.DateTimeFormat('pt-BR', { day: 'numeric', month: 'long', year: 'numeric' });

export default function CrewConversation({
  id, room, bot, roster, agents, manualRoster, repos, inbox, userName, onRoomUpdate, onBack, onPreview, agentStatus,
  files, updateFiles, direct, thread, threadPicker, onReplyShown, roomStages, roomSettings,
}: {
  id: string; room?: CrewRoom; bot?: CrewAgent; roster: CrewAgent[]; agents: CrewAgent[];
  manualRoster: CrewAgent[];
  repos: CrewDomain['repos']; inbox: CrewAction[]; userName: string;
  onRoomUpdate: (room: CrewRoom) => void; onBack: () => void;
  onPreview: (id: string, text: string) => void; agentStatus: (agent: CrewAgent) => string;
  files: OpenTextDocument[]; updateFiles: UpdateTextDocuments;
  direct?: DirectComposer;
  thread?: CrewThread; threadPicker?: ReactNode; onReplyShown?: (threadId: string, at: string) => void;
  roomSettings?: CrewRoomDraft;
  roomStages?: { open: boolean; setOpen: (open: boolean) => void };
}) {
  const [tasks, setTasks] = useState<CrewTask[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [reloadVersion, requestReload] = useState(0);
  const [loadError, setLoadError] = useState('');
  const [roomDraft, setDraft] = useState('');
  const [legacyMode, setMode] = useState<Mode>('chat');
  const [repoOverride, setRepoOverride] = useState<string | null>(null);
  const [workspaceStatus, setWorkspaceStatus] = useState<{ room: string; data: CrewWorkspace }>();
  const [workspaceSelection, setWorkspaceSelection] = useState<{ room: string; ids: string[] }>();
  const [folderSelection, setFolderSelection] = useState<{ room: string; ids: string[] }>();
  const [workspaceVersion, refreshWorkspace] = useState(0);
  const [panelAgents, setPanelAgents] = useState<CrewPanelProvider[]>(['claude', 'codex']);
  const [popover, setPopover] = useState<'mentions' | 'options' | null>(null);
  const [roomSaving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState('');
  const [replyTo, setReplyTo] = useState<CrewMessageRef>();
  const [asides, setAsides] = useState<CrewTask[]>([]);
  const [notices, setNotices] = useState<CrewThreadNotice[]>([]);
  const workKey = thread && ('neo-crew-work:' + thread.id);
  const [selectedWork, setSelectedWork] = useState(() => workKey ? localStorage.getItem(workKey) ?? undefined : undefined);
  const [stageBrowser, setStageBrowser] = useState<{ id?: string }>();
  const [plannerTarget, setPlannerTarget] = useState<CrewPlannerTarget>();
  const [panel, setPanel] = useState<Exclude<RoomPanel, 'stages'>>();
  const side = roomStages?.open ? 'stages' : panel;
  const zionOpen = side === 'zion';
  const [settingsVisited, setSettingsVisited] = useState(false);
  const [activeFile, setActiveFile] = useState<string>();
  const [fileError, setFileError] = useState('');
  const [openingFile, setOpeningFile] = useState(false);
  const opening = useRef(false);
  const sideId = useId();
  const settingsToggle = useRef<HTMLButtonElement>(null);
  const filesToggle = useRef<HTMLButtonElement>(null);
  const stagesToggle = useRef<HTMLButtonElement>(null);
  const zionToggle = useRef<HTMLButtonElement>(null);
  const popoverRef = useRef<HTMLDivElement>(null);
  const optionsToggle = useRef<HTMLButtonElement>(null);
  const mentionsToggle = useRef<HTMLButtonElement>(null);
  const [zionPanel, setZionPanel] = useState<CrewPanel>();
  const [zionError, setZionError] = useState('');
  const [detail, setDetail] = useState('');
  const [phase, setPhase] = useState<Phase>();
  const [resume, setResume] = useState<Resume>();
  const submission = useRef<string | null>(null);
  const pollVersion = useRef(0);
  const input = useRef<HTMLTextAreaElement>(null);
  const timeline = useRef<HTMLDivElement>(null);
  const timelineContent = useRef<HTMLDivElement>(null);
  const atBottom = useRef(true);
  const restoredPosition = useRef(false);
  const draft = direct?.draft.text ?? roomDraft;
  const saving = direct?.saving ?? roomSaving;
  const directId = direct?.conversation.id;
  const directAvailable = direct?.conversation.available ?? true;
  const chatName = bot?.name ?? room?.name ?? 'Oficina';
  const roomId = room?.id;
  const pilot = !!room?.settings.coordinator_routing && !bot;
  const mode = pilot ? 'chat' : legacyMode;
  const threadId = thread?.id;
  const workTasks = tasks.filter(isWork);
  const detailTask = selectWork(workTasks, selectedWork);
  const selectedChat = !!bot || !!threadId;
  const roomRepo = bot ? '' : room?.settings.default_repo ?? '';
  const requestedRepo = direct?.draft.repo ?? repoOverride ?? (pilot && !LEADING_MENTION.test(draft) ? '' : roomRepo);
  const repo = room && !room.settings.read_only && repos.filter((item) => item.name === requestedRepo).length === 1
    ? requestedRepo : '';
  const readers = manualRoster.filter(isReader).filter((agent) => agent.spec.chat_instructions === undefined);
  const displayAgents = bot ? agents : agents.map((agent) => roster.find((member) => member.id === agent.id) ?? agent);
  const writer = room && !room.settings.read_only ? readers.find((a) => a.spec.permission_profile === 'writer') : undefined;
  const canReview = !!writer && readers.some((a) => a.provider === 'codex');
  const roomModes: { mode: Mode; label: string }[] = [{ mode: 'chat', label: 'Conversa' }];
  if (readers.length) roomModes.push({ mode: 'panel', label: 'Painel' });
  if (phase && canReview) roomModes.push({ mode: 'plan_phase', label: 'Fase' });
  const extraModes: { mode: Mode; label: string }[] = [];
  if (writer) extraModes.push({ mode: 'solo', label: MODE_LABEL.solo });
  if (canReview) extraModes.push({ mode: 'build_review', label: 'Claude com revisão do Codex' });
  if (resume && writer) extraModes.push({ mode: 'resume', label: `Retomar sessão no ${resume.provider}` });
  const chosenReaders = readers.filter((a) => panelAgents.includes(a.provider)).map((a) => a.provider);
  const mention = LEADING_MENTION.exec(draft)?.[1]?.toLowerCase();
  const leading = pilot && !replyTo ? LEADING_MENTIONS.exec(draft)?.[0] : undefined;
  const mentions = leading?.toLowerCase().match(/@[\w-]+/g)?.map((value) => value.slice(1)) ?? (mention ? [mention] : []);
  const all = mentions.length === 1 && ['todos', 'everyone'].includes(mentions[0]);
  const handles = mentionHandles(roster);
  const recipient = roster.find((a) => handles[a.id] === mention);
  const coordinator = pilot ? roster.find((a) => a.id === room?.settings.planner_id && a.provider === 'neo'
    && a.spec.chat_instructions !== undefined && !room?.settings.bot_publications?.[a.id]) : undefined;
  const defaultRecipient = pilot ? coordinator
    : roster.find((a) => agents.find((agent) => agent.id === a.id)?.provider === 'claude') ?? roster[0];
  const quotedRecipient = roster.find((agent) => agent.id === replyTo?.agentId);
  const addressed = recipient ?? (replyTo ? quotedRecipient : defaultRecipient);
  const recipients = all ? roster : mentions.length > 1
    ? roster.filter((agent) => mentions.includes(handles[agent.id]))
    : addressed ? [addressed] : [];
  const unknownMention = !all && mentions.find((handle) => !roster.some((agent) => handles[agent.id] === handle));
  const recipientLabel = recipients.map((agent) => '@' + handles[agent.id]).join(', ');
  const composerLabel = bot ? `Mensagem para ${chatName}`
    : pilot && recipientLabel && !all ? `Para ${recipientLabel}` : 'Mensagem para a sala';
  const readsResources = pilot && !replyTo ? recipients.some(isReader)
    : !recipients.some((agent) => agent.id === room?.settings.planner_id);
  const workspace = workspaceStatus?.room === roomId ? workspaceStatus?.data : undefined;
  const workspaceLinks = workspace?.links.filter((link) => link.kind === 'git_repo') ?? [];
  const selectsWorkspace = !plannerTarget && (workspace?.host === 'offline' || !!workspace?.workspace_multi_root
    || workspaceLinks.length > 1) && workspaceLinks.length > 0
    && !bot && !room?.settings.read_only && (mode === 'panel' || (mode === 'chat' && readsResources));
  const initialWorkspace = pilot ? [] : workspaceLinks.filter((link) => link.pre_selecionado).map((link) => link.resource_id);
  const selectedWorkspace = workspaceSelection?.room === roomId ? workspaceSelection?.ids ?? [] : initialWorkspace;
  const workspaceIds = selectsWorkspace && (!pilot || selectedWorkspace.length) ? selectedWorkspace : undefined;
  const workspaceProviders = mode === 'panel' ? chosenReaders : recipients.filter(isReader).map((agent) => agent.provider);
  const folderLinks = workspace?.links.filter((link) => link.kind === 'live_folder') ?? [];
  const selectsFolders = !plannerTarget && !bot && mode === 'chat' && folderLinks.length > 0 && readsResources;
  const selectsRepo = !plannerTarget && !selectsWorkspace && room && !room.settings.read_only && repos.length > 0
    && (mode === 'chat' || mode === 'panel');
  const hasSendOptions = pilot ? selectsWorkspace || selectsFolders || selectsRepo
    : !bot || (isReader(bot) && selectsRepo);
  const readsRepo = bot ? isReader(bot) : recipients.some(isReader)
    || repoOverride !== null;
  const selectedFolders = selectsFolders && folderSelection?.room === roomId ? folderSelection?.ids ?? [] : [];
  const liveFolderProviders = workspace?.live_folders ? workspace.live_folder_providers ?? ['claude'] : [];
  const canReadLiveFolders = (agent: CrewAgent): agent is CrewAgent & { provider: CrewPanelProvider } =>
    isReader(agent) && agent.enabled && !room?.settings.bot_publications?.[agent.id];
  const folderAccessible = (id: string) => folderLinks.some((link) => link.resource_id === id && link.available
    && recipients.some((agent) => canReadLiveFolders(agent)
      && liveFolderProviders.includes(agent.provider) && link.reader_ids.includes(agent.id)));
  const folderIssue = selectedFolders.some((id) => !folderAccessible(id))
    ? 'Uma pasta está indisponível para os bots escolhidos.' : '';
  const workspaceIssue = workspaceIds?.length
    ? workspaceIds.length > (workspace?.chat_repo_limit ?? 0) ? 'Reduza o número de repositórios do envio.'
      : !workspaceProviders.length || workspaceProviders.some((provider) => !workspace?.providers.includes(provider))
        ? 'Workspace indisponível para um dos bots selecionados.'
        : workspaceIds.some((id) => !workspaceLinks.some((item) => item.resource_id === id && item.available))
          ? 'Um repositório selecionado está indisponível neste Mac.' : ''
    : '';
  const target = mode === 'resume' ? readers.find((a) => a.provider === resume?.provider) : writer;
  const canSend = selectedChat && directAvailable && !workspaceIssue && !folderIssue && (mode === 'chat'
    ? !!bot || (!!plannerTarget && !unknownMention) || ((!pilot || !!coordinator || !!replyTo) && recipients.length > 0 && !unknownMention && !(all && replyTo))
    : mode === 'panel'
      ? chosenReaders.length > 0
      : !!target && (mode !== 'plan_phase' || !!phase) && (mode !== 'resume' || !!resume));
  const text = draft.trim();
  const botId = bot?.id;
  const workspaceOptionsOpen = popover === 'options';

  const lastSettingsUpdate = roomSettings?.lastUpdate;
  const [appliedSettingsUpdate, setAppliedSettingsUpdate] = useState(lastSettingsUpdate);
  if (lastSettingsUpdate !== appliedSettingsUpdate) {
    setAppliedSettingsUpdate(lastSettingsUpdate);
    if (lastSettingsUpdate?.repoChanged) setRepoOverride(null);
  }

  useEffect(() => {
    if (lastSettingsUpdate) submission.current = null;
  }, [lastSettingsUpdate]);

  useEffect(() => {
    if (!roomId || botId) return;
    let active = true;
    void crew.workspace(roomId).then((data) => {
      if (active) setWorkspaceStatus({ room: roomId, data });
    }).catch(() => {
      if (active) setWorkspaceStatus((current) => current?.room === roomId ? {
        room: roomId, data: { ...current.data, host: 'offline', workspace_multi_root: false,
          links: current.data.links.map((link) => ({ ...link, available: false })) },
      } : undefined);
    });
    return () => { active = false; };
  }, [roomId, botId, workspaceVersion, workspaceOptionsOpen, lastSettingsUpdate]);

  async function openFile(load: LoadTextDocument, preview = false) {
    if (opening.current) return;
    opening.current = true;
    setOpeningFile(true);
    setFileError('');
    openSide('files');
    try {
      const opened = await load();
      if (opened) {
        const previousRevision = files.find((file) => file.id === opened.id)?.revision;
        updateFiles((current) => current.some((file) => file.id === opened.id)
          ? current.map((file) => {
            if (file.id !== opened.id) return file;
            const next = !file.saving && file.draft === file.text && file.revision === previousRevision
              ? { ...file, ...opened, draft: opened.text, saved: file.saved && file.revision === opened.revision, saveError: undefined }
              : file;
            return preview ? { ...next, previewRequest: (file.previewRequest ?? 0) + 1 } : next;
          })
          : [...current, { ...opened, draft: opened.text }]);
        setActiveFile(opened.id);
      }
    } catch (error) {
      setFileError(String(error));
    } finally {
      opening.current = false;
      setOpeningFile(false);
    }
  }

  function openText(path?: string, linkRepo?: string) {
    if (room) void openFile(() => crewFiles.open(path ? { domain: room.zion_domain, repo: linkRepo, path } : undefined));
  }

  function openSide(next?: RoomPanel) {
    roomStages?.setOpen(next === 'stages');
    setPanel(next === 'stages' ? undefined : next);
    if (next === 'settings') setSettingsVisited(true);
    if (next !== 'stages') setStageBrowser(undefined);
  }

  function openWork(id: string) {
    setSelectedWork(id);
    if (workKey) localStorage.setItem(workKey, id);
    setStageBrowser(undefined);
    openSide('stages');
  }

  function openStage(id?: string) {
    setStageBrowser({ id });
    openSide('stages');
  }

  function toggleSide(next: RoomPanel) {
    openSide(side === next ? undefined : next);
  }

  function closeSide() {
    const opener = { files: filesToggle, settings: settingsToggle, stages: stagesToggle, zion: zionToggle };
    if (side) opener[side].current?.focus();
    openSide();
  }

  useEffect(() => {
    if (!selectedChat) return;
    let active = true;
    let timer: number;
    async function reload() {
      const version = pollVersion.current;
      const current = () => active && version === pollVersion.current;
      const request = directId ? crew.directConversationTasks(directId) : crew.tasks(roomId, botId, threadId);
      const history = request.then(({ tasks }) => {
        if (current()) {
          setTasks(tasks);
          setLoaded(true);
          setLoadError('');
        }
      }, () => {
        if (current()) setLoadError('O histórico está indisponível. Tentando atualizar…');
      });
      const related = roomId && threadId ? [
        crew.asides(roomId, threadId).then(({ asides }) => { if (current()) setAsides(asides); }),
        crew.threadNotices(roomId, threadId).then(({ notices }) => { if (current()) setNotices(notices); }),
      ] : [];
      await Promise.allSettled([history, ...related]);
      if (active) timer = window.setTimeout(() => void reload(), 3000);
    }
    void reload();
    return () => { active = false; window.clearTimeout(timer); };
  }, [roomId, botId, threadId, directId, selectedChat, reloadVersion]);

  const markReplyShown = useCallback((at: string) => {
    const conversation = directId ?? threadId;
    if (conversation) onReplyShown?.(conversation, at);
  }, [directId, threadId, onReplyShown]);

  useEffect(() => {
    const latest = notices.find((notice) => notice.bot_message);
    if (latest && selectedChat) markReplyShown(latest.created_at);
  }, [notices, selectedChat, markReplyShown]);

  function reloadAfterChange() {
    pollVersion.current += 1;
    requestReload((version) => version + 1);
  }

  const latest = tasks[0]?.request;
  useEffect(() => { if (loaded) onPreview(id, latest ?? ''); }, [id, latest, loaded, onPreview]);

  useEffect(() => {
    if (!zionOpen || !roomId) return;
    let active = true;
    void crew.panel(roomId).then(
      (panel) => { if (active) { setZionPanel(panel); setZionError(''); } },
      () => { if (active) setZionError('Visão do Zion indisponível.'); },
    );
    return () => { active = false; };
  }, [roomId, zionOpen]);

  useEffect(() => {
    const log = timeline.current;
    const content = timelineContent.current;
    if (!log || !content) return;
    const observer = new ResizeObserver(() => {
      if (atBottom.current) log.scrollTop = log.scrollHeight;
    });
    observer.observe(content);
    observer.observe(log);
    return () => observer.disconnect();
  }, []);

  useLayoutEffect(() => {
    const log = timeline.current;
    if (!direct || !loaded || !log || restoredPosition.current) return;
    const position = direct.readScroll();
    atBottom.current = position === null;
    log.scrollTop = position ?? log.scrollHeight;
    restoredPosition.current = true;
  }, [direct, loaded]);

  useEffect(() => {
    const field = input.current;
    if (!field) return;
    field.style.height = 'auto';
    field.style.height = `${Math.min(field.scrollHeight, 130)}px`;
  }, [draft]);

  useEffect(() => {
    if (!popover) return;
    const trigger = popover === 'options' ? optionsToggle : mentionsToggle;
    function dismiss(event: PointerEvent) {
      const target = event.target;
      if (!(target instanceof Node) || popoverRef.current?.contains(target) ||
        optionsToggle.current?.contains(target) || mentionsToggle.current?.contains(target)) return;
      setPopover(null);
    }
    function escape(event: KeyboardEvent) {
      if (event.key !== 'Escape' || event.defaultPrevented) return;
      event.preventDefault();
      setPopover(null);
      (trigger.current ?? input.current)?.focus();
    }
    document.addEventListener('pointerdown', dismiss);
    document.addEventListener('keydown', escape);
    return () => {
      document.removeEventListener('pointerdown', dismiss);
      document.removeEventListener('keydown', escape);
    };
  }, [popover]);

  function updateDraft(value: string) {
    if (direct) { direct.updateText(value); return; }
    setDraft(value);
    submission.current = null;
    setSaveError('');
  }

  function selectMode(next: Mode, keepOptions = false) {
    setMode(next);
    if (next !== 'chat') {
      setPlannerTarget(undefined);
      setReplyTo(undefined);
    }
    submission.current = null;
    if (!keepOptions) {
      setPopover(null);
      input.current?.focus();
    }
  }

  function insertMention(handle: string) {
    if (saving) return;
    selectMode('chat');
    setPlannerTarget(undefined);
    if (pilot && leading && !all && !['todos', 'everyone'].includes(handle)) {
      if (!mentions.includes(handle)) updateDraft(`${leading} e @${handle}${draft.slice(leading.length) || ' '}`);
      return;
    }
    const prefix = leading ?? LEADING_MENTION.exec(draft)?.[0] ?? '';
    const rest = draft.slice(prefix.length).replace(/^[.,;:!?]?\s*/, '');
    updateDraft(`@${handle} ${rest}`);
  }

  function directPlanner(work: CrewPlannerWork, command: string) {
    const planner = roster.find((a) => a.id === work.owner_agent_id);
    if (!planner || saving) return;
    selectMode('chat');
    setReplyTo(undefined);
    setPlannerTarget({ root: work.id, revision: work.revision });
    updateDraft(`@${handles[planner.id]} ${command}`);
  }

  async function inspectPhase(plan: string, key: string) {
    if (!roomId) return;
    setZionError('');
    setDetail('');
    setPhase(undefined);
    setResume(undefined);
    try {
      const result = await crew.phase(roomId, plan, key);
      const lease = result.task?.lease;
      setDetail([`${result.phase} · ${result.title}`, result.task?.title,
        lease && `Em uso até ${new Date(lease.until).toLocaleString('pt-BR')}`].filter(Boolean).join(' · '));
      setPhase({ plan, phase: result.phase });
    } catch (error) { setZionError(String(error)); }
  }

  async function inspectSession(session: string) {
    if (!roomId) return;
    openSide('zion');
    setZionError('');
    setDetail('');
    setPhase(undefined);
    setResume(undefined);
    try {
      const result = await crew.resumeDetails(roomId, session);
      setDetail(`Sessão ${result.id} · ${result.provider}`);
      setResume({ session: result.id, provider: result.provider });
    } catch (error) { setZionError(String(error)); }
  }

  function prepareZion(message: string, next: 'plan_phase' | 'resume') {
    selectMode(pilot ? 'chat' : next);
    setReplyTo(undefined);
    setPlannerTarget(undefined);
    updateDraft(message);
    openSide();
  }

  function showSentTask(result: CrewTask & { command_notices?: CrewThreadNotice[] }) {
    if (!input.current) return;
    reloadAfterChange();
    atBottom.current = true;
    setLoaded(true);
    const received = result.command_notices;
    if (received) {
      setNotices((current) => [...received, ...current.filter((item) => !received.some((notice) => notice.seq === item.seq))]);
      setTasks((current) => current.map((task) => task.id === result.id
        ? { ...task, revision: result.revision, status: result.status } : task));
    } else {
      setTasks((current) => current.some((task) => task.id === result.id)
        ? current.map((task) => task.id === result.id ? result : task)
        : [result, ...current]);
    }
    window.requestAnimationFrame(() => {
      if (timeline.current) timeline.current.scrollTop = timeline.current.scrollHeight;
      input.current?.focus();
    });
  }

  async function sendDirect(retry = false) {
    if (!direct || !canSend || saving) return;
    setPopover(null);
    try { showSentTask(await direct.send(text, bot && isReader(bot) ? repo || null : null, retry)); }
    catch { /* The draft and retry belong to the original conversation. */ }
  }

  async function send(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!text || !canSend || saving || (mode !== 'chat' && !roomId)) return;
    if (direct) { await sendDirect(); return; }
    setSaving(true);
    setSaveError('');
    setPopover(null);
    const key = submission.current ??= crypto.randomUUID();
    try {
      const result = mode === 'chat'
        ? await crew.sendChat(roomId, text, key, bot || replyTo || pilot || plannerTarget ? null : recipients.map(({ id }) => id), bot?.id ?? null,
          !plannerTarget && !selectsWorkspace && readsRepo ? repo || null : null,
          threadId ? { thread_id: threadId, reply_to: replyTo?.id } : undefined, plannerTarget,
          workspaceIds, selectedFolders.length ? selectedFolders : undefined)
        : mode === 'panel'
          ? await crew.startPanel(roomId!, chosenReaders, text, key, selectsWorkspace ? null : repo || null, threadId!, workspaceIds)
          : await crew.propose(roomId!, target!.id, text, key, mode, threadId!, mode === 'plan_phase' ? phase
            : mode === 'resume' && resume ? { session: resume.session } : undefined);
      showSentTask(result);
      updateDraft('');
      setPlannerTarget(undefined);
      setReplyTo(undefined);
      setMode('chat');
    } catch (error) {
      setSaveError(channelError(error));
    } finally {
      setSaving(false);
    }
  }

  function messageActions(reference: CrewMessageRef, canReply = true, onDetails?: () => void) {
    if (!roomId || !threadId) return null;
    return <CrewMessageActions reference={reference} roomId={roomId} threadId={threadId}
      asides={asides.filter((task) => task.aside_of === reference.id)} agents={displayAgents} repos={repos} repo={repo}
      onDetails={onDetails}
      onReply={canReply ? (message) => {
        if (saving) return;
        selectMode('chat');
        setPlannerTarget(undefined);
        setReplyTo(message);
      } : undefined}
      onAside={(task) => {
        setAsides((current) => current.some((aside) => aside.id === task.id) ? current : [...current, task]);
        reloadAfterChange();
      }}
      onPromote={(id, at) => {
        setAsides((current) => current.map((aside) => aside.id === id ? { ...aside, aside_promoted_at: at } : aside));
        reloadAfterChange();
      }} />;
  }

  const attachedNotices = notices.filter((notice) => !notice.standalone);
  const lastPlannerMessages = new Map<string, number>();
  for (const notice of notices) {
    if (notice.bot_message && !lastPlannerMessages.has(notice.root_id)) {
      lastPlannerMessages.set(notice.root_id, notice.seq);
    }
  }
  function plannerControls(task: CrewTask, showStateHint = false) {
    return <CrewPlannerCard id={task.id} revision={task.revision} roster={roster} workspace={workspace}
      domain={room?.zion_domain} inChat controlsOnly showStateHint={showStateHint}
      finishedAt={task.finished_at} onReplyShown={markReplyShown}
      onOpenPlan={room ? (load) => void openFile(load, true) : undefined}
      onCommand={task.owner_agent_id === room?.settings.planner_id ? directPlanner : undefined} />;
  }
  const timelineItems = [
    ...[...tasks].reverse().map((task) => ({ at: task.aside_promoted_at ?? task.created_at, task })),
    ...notices.filter((notice) => notice.standalone).map((notice) => ({ at: notice.created_at, notice })),
  ].sort((a, b) => a.at.localeCompare(b.at) || ('notice' in a && 'notice' in b ? a.notice.seq - b.notice.seq : 0));

  return <div className={`crew-conversation-layout${bot ? '' : ' crew-room-chat'}`}
    data-dock-shrinks-header={!bot && DOCK_SHRINKS_HEADER}>
    {!direct && <header className="crew-chat-header crew-chat-header--room">
        <button type="button" className="crew-icon crew-back" aria-label="Voltar às salas" onClick={onBack}>
          <DesktopIcon name="back" />
        </button>
        <CrewAvatar name={chatName} icon={room?.settings.icon} />
        <div className="crew-chat-title">
          <h2 title={chatName}>{chatName}</h2>
        </div>
        {room?.settings.read_only && <span className="crew-room-readonly" title="Sala somente leitura" role="img" aria-label="Sala somente leitura">
          <DesktopIcon name="eye" size={14} />
        </span>}
        <span className="crew-header-slash" aria-hidden="true">/</span>
        {threadPicker}
        <span className="crew-header-gap" />
        <div className="crew-members" aria-label="Bots na sala">
          {roster.slice(0, 3).map((agent) => <button type="button" key={agent.id} disabled={saving} title={[agent.name, agentStatus(agent)].filter(Boolean).join(' · ')}
            aria-label={`Mencionar ${agent.name}`} onClick={() => insertMention(handles[agent.id])}>
            <CrewAvatar name={agent.name} kind={crewAvatarKind(agent)} profile={agent.spec.profile} botId={agent.id} size="small" />
          </button>)}
        </div>
        <div className="crew-header-tools" role="group" aria-label="Painéis da sala">
          <CrewIconButton ref={filesToggle} icon="file" label="Arquivos da sala"
            aria-expanded={side === 'files'} aria-controls={sideId} onClick={() => toggleSide('files')} />
          <CrewIconButton ref={stagesToggle} icon="numbered" label="Detalhes" disabled={!threadId}
            aria-expanded={side === 'stages'} aria-controls={sideId} onClick={() => {
              if (side === 'stages') closeSide();
              else if (detailTask) openWork(detailTask.id);
              else openSide('stages');
            }} />
          <CrewIconButton ref={zionToggle} icon="layers" label="Visão do Zion"
            aria-expanded={zionOpen} aria-controls={sideId} onClick={() => toggleSide('zion')} />
          <CrewIconButton ref={settingsToggle} icon="settings" label="Configurações da sala" disabled={!threadId}
            aria-expanded={side === 'settings'} aria-controls={sideId} onClick={() => toggleSide('settings')} />
        </div>
      </header>}
    <div className="crew-conversation-chat">
      <div className="crew-timeline" ref={timeline} onClickCapture={(event) => {
        if (event.target instanceof Element && event.target.closest('.crew-execution-activity summary')) {
          atBottom.current = false;
        }
      }} onScroll={(event) => {
        const el = event.currentTarget;
        atBottom.current = el.scrollHeight - el.scrollTop - el.clientHeight < 90;
        if (direct && restoredPosition.current) direct.saveScroll(atBottom.current ? null : el.scrollTop);
      }}>
        <div className="crew-timeline-inner" ref={timelineContent} role="log" aria-label={`Mensagens de ${direct?.conversation.title ?? thread?.title ?? chatName}`}>
          {loadError && <p className="crew-timeline-notice" role="status">{loadError}</p>}
          {attachedNotices.filter((notice) => !tasks.some((task) => task.id === notice.root_id)).map((notice) =>
            <p className="crew-timeline-notice" role="status" key={notice.seq}>{notice.body}</p>)}
          {!timelineItems.length && !loadError && <div className="crew-empty">
            <CrewAvatar name={chatName} kind={bot && crewAvatarKind(bot)} icon={room?.settings.icon} profile={bot?.spec.profile} botId={bot?.id} size="large" />
            <h3>{thread?.title ?? chatName}</h3>
            <p>{!loaded ? 'Carregando mensagens…' : bot
              ? bot.spec.profile?.description || 'Envie uma mensagem para começar.'
              : 'Escreva uma mensagem ou mencione um bot para chamar pelo nome.'}</p>
            {!bot && loaded && <div className="crew-empty-mentions">
              {roster.map((agent) => <button type="button" key={agent.id} onClick={() => insertMention(handles[agent.id])}>@{handles[agent.id]}</button>)}
              {!roster.length && <button type="button" onClick={() => openSide('settings')}>Adicionar bots à sala</button>}
            </div>}
          </div>}
          {timelineItems.map((item, index) => {
            const date = new Date(item.at);
            const showDay = index === 0 || day.format(date) !== day.format(new Date(timelineItems[index - 1].at));
            const dateLabel = showDay && <div className="crew-date"><time dateTime={item.at}>{day.format(date)}</time></div>;
            if ('notice' in item) {
              const notice = item.notice;
              const speaker = displayAgents.find((member) => member.id === notice.author_id);
              const task = workTasks.find((work) => work.id === notice.root_id);
              const lastForWork = task?.recipe === 'planejador' && lastPlannerMessages.get(task.id) === notice.seq;
              return <div className="crew-turn" key={`notice:${notice.seq}`}>{dateLabel}
                {notice.from_owner ? <div className="crew-message crew-message--user"><div>
                  <span className="crew-message-author">{userName} <time dateTime={item.at}>{hour.format(date)}</time></span>
                  <div className="crew-bubble">{notice.body}</div>
                  <div className="crew-message-actions-row" role="group" aria-label="Ações da mensagem">
                    <CrewIconButton icon="numbered" label="Ver detalhes" onClick={() => openWork(notice.root_id)} />
                    <CrewCopyButton text={notice.body} />
                  </div>
                </div></div> : notice.author_id ? <CrewAgentReply
                  agent={speaker?.name ?? notice.author_name ?? 'Oficina'} kind={speaker ? crewAvatarKind(speaker) : 'neo'}
                  profile={speaker?.spec.profile} botId={speaker?.id} text={notice.body} at={item.at}
                  actions={<div className="crew-message-actions-row" role="group" aria-label="Ações da mensagem">
                    <CrewIconButton icon="numbered" label="Ver detalhes" onClick={() => openWork(notice.root_id)} />
                    <CrewCopyButton text={notice.body} />
                  </div>}>
                  {lastForWork && task && plannerControls(task)}
                </CrewAgentReply> : <p className="crew-timeline-notice" role="status">{notice.body}</p>}
              </div>;
            }
            const { task } = item;
            const agent = displayAgents.find((member) => member.id === task.owner_agent_id);
            const executionAgent = agents.find((member) => member.id === task.owner_agent_id);
            const openLink = !bot && room ? (path: string) => void openText(path, task.requested_repo || roomRepo || undefined) : undefined;
            return <CrewFileLinks.Provider key={task.id} value={openLink}><div className="crew-turn">
              {dateLabel}
              <div className="crew-message crew-message--user">
                <div><span className="crew-message-author">{userName} <time dateTime={task.created_at}>{hour.format(new Date(task.created_at))}</time></span>
                {(task.reply_preview || task.reply_to) && <MessageQuote quote={task.reply_preview} />}
                {task.aside_of && <small className="crew-message-author">Dúvida trazida para a conversa</small>}
                <div className="crew-bubble">{task.request}</div>
                {messageActions({ id: task.id, name: userName, text: task.request }, false,
                  !bot && threadId && isWork(task) ? () => openWork(task.id) : undefined)}
                {task.relay && <small className="crew-message-author">
                  Repasse de {task.relay.from} para {task.relay.to}
                </small>}</div>
              </div>
              {attachedNotices.filter((notice) => notice.root_id === task.id).reverse().map((notice) =>
                <p className="crew-timeline-notice" role="status" key={notice.seq}>{notice.body}</p>)}
              {task.recipe === 'planejador'
                ? !lastPlannerMessages.has(task.id) && plannerControls(task, true)
                : <CrewTaskCard task={task} direct={bot} agent={agent} agents={displayAgents} repos={repos}
                workspace={workspace} onResume={(session) => void inspectSession(session)}
                replyActions={threadId && task.recipe === 'panel' ? messageActions : undefined}
                onReplyShown={markReplyShown}
                live={inbox.filter((item) => item.kind !== 'plan_approval')}
                canApprove={!!room && !room.settings.read_only && !!executionAgent?.enabled
                  && (executionAgent.provider === 'claude' || (task.recipe === 'resume' && executionAgent.provider === 'codex'))}
              />}
            </div></CrewFileLinks.Provider>;
          })}
        </div>
      </div>
      <form className="crew-composer" onSubmit={(event) => void send(event)}>
        {popover && <div ref={popoverRef} className={`crew-popover crew-composer-popover crew-composer-popover--${popover}`} role="group" aria-label={popover === 'mentions' ? 'Mencionar um bot' : 'Opções de envio'}>
          {popover === 'mentions' ? <>
            <h3>Mencionar</h3>
            {roster.map((agent) => <button type="button" className="crew-mention-option" key={agent.id} onClick={() => insertMention(handles[agent.id])}>
              <CrewAvatar name={agent.name} kind={crewAvatarKind(agent)} profile={agent.spec.profile} botId={agent.id} size="small" />
              <span>{agent.name} <small>@{handles[agent.id]}</small></span>
            </button>)}
            {roster.length > 1 && !replyTo && <button type="button" className="crew-mention-option" onClick={() => insertMention('todos')}>@todos <small>Consultar os bots da sala</small></button>}
          </> : <>
            {!bot && !pilot && <>
              <div className="crew-mode-switch" role="group" aria-label="Modo">
                {roomModes.map((choice) => <button type="button" key={choice.mode} aria-pressed={mode === choice.mode}
                  onClick={() => selectMode(choice.mode, true)}>{choice.label}</button>)}
              </div>
              {extraModes.length > 0 && <SelectInput label="Execução" compact value={extraModes.some((choice) => choice.mode === mode) ? mode : ''}
                onChange={(event) => selectMode((event.target.value || 'chat') as Mode, true)}>
                <option value="">Escolher modo de execução</option>
                {extraModes.map((choice) => <option key={choice.mode} value={choice.mode}>{choice.label}</option>)}
              </SelectInput>}
            </>}
            {mode === 'panel' && <fieldset>
              <legend>Agentes</legend>
              {readers.map((agent) => <label key={agent.id} className="crew-check">
                <ChoiceInput type="checkbox" checked={panelAgents.includes(agent.provider)} onChange={(event) => {
                  setPanelAgents((current) => event.target.checked ? [...current, agent.provider] : current.filter((item) => item !== agent.provider));
                  submission.current = null;
                }} />{agent.name}
              </label>)}
            </fieldset>}
            {selectsWorkspace && <fieldset>
              <legend>Workspace do envio</legend>
              {workspaceLinks.map((link) => <label className="crew-check" key={link.resource_id}>
                <ChoiceInput type="checkbox" checked={selectedWorkspace.includes(link.resource_id)}
                  disabled={!link.available && !selectedWorkspace.includes(link.resource_id)}
                  onChange={(event) => {
                    const ids = event.target.checked ? [...selectedWorkspace, link.resource_id]
                      : selectedWorkspace.filter((id) => id !== link.resource_id);
                    setWorkspaceSelection({ room: roomId!, ids });
                    submission.current = null;
                  }} />
                {link.alias} {link.sha && <code title={link.sha}>{link.sha.slice(0, 12)}</code>}
                {!link.available && ' · Indisponível'}
              </label>)}
            </fieldset>}
            {selectsFolders && <fieldset>
              <legend>Pastas ao vivo</legend>
              {folderLinks.map((link) => <label className="crew-check" key={link.resource_id}>
                <ChoiceInput type="checkbox" checked={selectedFolders.includes(link.resource_id)}
                  disabled={!folderAccessible(link.resource_id) && !selectedFolders.includes(link.resource_id)}
                  onChange={(event) => {
                    const ids = event.target.checked ? [...selectedFolders, link.resource_id]
                      : selectedFolders.filter((id) => id !== link.resource_id);
                    setFolderSelection({ room: roomId!, ids });
                    submission.current = null;
                  }} />
                {link.alias}{!folderAccessible(link.resource_id) && ' · Indisponível'}
              </label>)}
            </fieldset>}
            {selectsRepo && <SelectInput label="Ler de" aria-label="Repositório de leitura" compact value={repo} onChange={(event) => {
              if (direct) direct.updateRepo(event.target.value);
              else { setRepoOverride(event.target.value); submission.current = null; }
            }}>
              <option value="">Sem repositório</option>
              {repos.map((item) => <option key={item.path} value={item.name}>{item.name}</option>)}
            </SelectInput>}
            {bot && <button type="button" className="crew-primary" onClick={() => { setPopover(null); input.current?.focus(); }}>Concluir</button>}
          </>}
        </div>}
        {saveError && <p className="crew-error" role="alert">{saveError}</p>}
        {workspaceIssue && <p className="crew-error" role="status">{workspaceIssue}</p>}
        {folderIssue && <p className="crew-error" role="status">{folderIssue}</p>}
        {pilot && !coordinator && mode === 'chat' && !replyTo &&
          <p className="crew-error" role="status">Escolha um Coordenador disponível nas configurações da sala.</p>}
        {!directAvailable && <p className="crew-timeline-notice" role="status">O bot ou o contexto desta conversa está indisponível.</p>}
        {direct?.error && <div className="crew-direct-send-error">
          <p className="crew-error" role="alert">{direct.error}</p>
          <button type="button" className="crew-secondary" disabled={saving || !canSend}
            onClick={() => void sendDirect(true)}>Tentar envio novamente</button>
        </div>}
        {plannerTarget && <div className="crew-compose-quote crew-compose-command">
          <MessageQuote quote={{ name: 'Comando para o Planejador', text: tasks.find((task) => task.id === plannerTarget.root)?.title ?? 'Trabalho selecionado' }} />
          <CrewIconButton icon="close" label="Cancelar comando" disabled={saving} onClick={() => {
            setPlannerTarget(undefined);
            updateDraft('');
            input.current?.focus();
          }} />
        </div>}
        {replyTo && <div className="crew-compose-quote">
          <MessageQuote quote={replyTo} />
          <button type="button" className="crew-icon" disabled={saving} aria-label="Remover citação" onClick={() => {
            setReplyTo(undefined);
            submission.current = null;
          }}><DesktopIcon name="close" size={16} /></button>
        </div>}
        <div className="crew-compose-box">
          {!bot && <CrewIconButton ref={mentionsToggle} icon="mentions" size={19} label="Mencionar bot" disabled={saving}
            aria-expanded={popover === 'mentions'} onClick={() => setPopover(popover === 'mentions' ? null : 'mentions')} />}
          <textarea ref={input} aria-label={composerLabel} placeholder={composerLabel}
            rows={1} value={draft} maxLength={20000} disabled={(!direct && saving) || !selectedChat || !directAvailable}
            onChange={(event) => updateDraft(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
                event.preventDefault();
                event.currentTarget.form?.requestSubmit();
              }
            }} />
          {hasSendOptions && <CrewIconButton ref={optionsToggle} icon="tune" size={18}
            label="Opções de envio" disabled={saving} aria-expanded={popover === 'options'}
            onClick={() => setPopover(popover === 'options' ? null : 'options')} />}
          <button type="submit" className="crew-send" aria-label="Enviar mensagem" title="Enviar mensagem" disabled={!text || !canSend || saving}>
            <DesktopIcon name="send" size={19} />
          </button>
        </div>
        <div className="crew-composer-hint">
          <span>{saving ? 'Enviando…' : bot
            ? (repo && isReader(bot) ? `Leitura de ${repo}` : 'Somente leitura')
            : mode === 'chat' && unknownMention ? `@${unknownMention} não está na sala`
              : pilot ? (workspaceIds?.length ? `${workspaceIds.length} no Workspace` : repo)
                : <>{mode === 'chat' && (all ? 'Enviando para todos · ' : addressed ? `Enviando para ${addressed.name} · `
                : replyTo ? 'Mencione um bot para responder à citação · ' : 'Adicione um bot para conversar · ')}
                <span className="crew-compose-route">{MODE_LABEL[mode]}
                  {selectsWorkspace ? workspaceIds?.length ? ` · ${workspaceIds.length} no Workspace` : ''
                    : repo && (mode !== 'chat' || recipients.some(isReader)) && ` · ${repo}`}</span></>}</span>
          <span>Shift + Enter para nova linha</span>
        </div>
      </form>
    </div>
    {!bot && room && <CrewRoomPanel id={sideId} side={side}>
      {side === 'stages' && threadId && (stageBrowser
        ? <CrewStageDrawer room={room} threadId={threadId} roster={roster} repo={repo}
          initialStageId={stageBrowser.id} onClose={closeSide} onBack={() => setStageBrowser(undefined)} />
        : <CrewWorkDetails tasks={workTasks} task={detailTask} threadId={threadId} agents={displayAgents} loading={!loaded}
          onSelect={openWork} onStages={openStage} onClose={closeSide}
          actions={detailTask?.recipe === 'planejador'
            ? <CrewPlannerCard key={detailTask.id} id={detailTask.id} revision={detailTask.revision} roster={roster}
              workspace={workspace} domain={room.zion_domain} inStage controlsOnly
              onOpenPlan={(load) => void openFile(load, true)}
              onCommand={detailTask.owner_agent_id === room.settings.planner_id ? (work, command) => {
                openSide();
                directPlanner(work, command);
              } : undefined} />
            : detailTask && <CrewTaskCard key={detailTask.id} task={detailTask} agents={displayAgents}
              agent={displayAgents.find((member) => member.id === detailTask.owner_agent_id)} repos={repos}
              workspace={workspace} live={inbox.filter((item) => item.kind !== 'plan_approval')}
              canApprove={!room.settings.read_only && agents.some((member) => member.id === detailTask.owner_agent_id
                && member.enabled && (member.provider === 'claude' || detailTask.recipe === 'resume' && member.provider === 'codex'))}
              onResume={(session) => void inspectSession(session)} />} />)}
      {zionOpen && (
        <section className="crew-zion-drawer">
          <div className="crew-room-panel-header"><h3>Zion <small>{room.zion_domain}</small></h3>
            <button type="button" className="crew-icon" aria-label="Fechar visão do Zion" onClick={closeSide}><DesktopIcon name="close" size={16} /></button>
          </div>
          <div className="crew-zion-scroll">
            {zionError && <p role="alert" className="crew-error">{zionError}</p>}
            {!zionPanel && !zionError && <p role="status">Consultando o Zion…</p>}
            {detail && <div className="crew-zion-detail" role="status">
              <p>{detail}</p>
              {phase && canReview && <button type="button" className="crew-secondary" disabled={saving}
                onClick={() => prepareZion(`Execute a fase ${phase.phase} do plano ${phase.plan}.`, 'plan_phase')}>
                Preparar fase {phase.phase}</button>}
              {resume && writer && <button type="button" className="crew-secondary" disabled={saving}
                onClick={() => prepareZion(pilot ? `Retome a sessão ${resume.session}.` : '', 'resume')}>Preparar retomada</button>}
            </div>}
            {zionPanel && ([['plan', 'Planos'], ['failure', 'Falhas abertas'], ['session', 'Sessões paradas']] as const).map(([key, title]) =>
              <details key={key} open={key === 'plan'} className="crew-zion-group">
                <summary>{title} <span>{zionPanel[key].length}</span></summary>
                {zionPanel[key].length === 0 ? <p>Nenhum registro.</p> : <ul>
                  {zionPanel[key].map((entry) => <li key={entry.id}>
                    <strong>{entry.title}</strong>
                    {entry.progress && <small>{entry.progress}</small>}
                    {key === 'plan' && entry.current_phase && <button type="button" className="crew-secondary" disabled={saving}
                      onClick={() => void inspectPhase(entry.id, entry.current_phase!.key)}>Consultar {entry.current_phase.key}</button>}
                    {key === 'session' && <button type="button" className="crew-secondary" disabled={saving} onClick={() => void inspectSession(entry.id)}>Consultar sessão</button>}
                  </li>)}
                </ul>}
              </details>)}
          </div>
        </section>
      )}
      {settingsVisited && threadId && roomSettings && <div className="crew-room-panel-page" hidden={side !== 'settings'}>
        <CrewRoomSettings room={room} threadId={threadId} agents={agents.filter((agent) => agent.enabled)}
          draft={roomSettings} repos={repos} onClose={closeSide}
          workspace={workspace && {
            count: workspace.links.length,
            content: <CrewWorkspaceSettings roomId={room.id} workspace={workspace}
              readers={roster.filter(canReadLiveFolders)}
              readOnly={!!room.settings.read_only} onChange={() => {
                setWorkspaceSelection(undefined);
                setFolderSelection(undefined);
                refreshWorkspace((version) => version + 1);
                submission.current = null;
              }} />,
          }}
          onHistory={(action, updated) => {
            if (updated) onRoomUpdate(updated);
            if (action === 'delete') {
              setReplyTo(undefined);
              setAsides([]);
              setNotices([]);
              // Preserve non-chat work while the updated history is fetched.
              setTasks((current) => current.filter((task) => !task.room_message));
            }
            reloadAfterChange();
          }} />
      </div>}
      <div className="crew-room-panel-page" hidden={side !== 'files'}>
        <CrewTextFiles files={files} selected={activeFile} updateFiles={updateFiles} onSelect={setActiveFile}
          onPick={() => void openText()} onClose={closeSide} loading={openingFile} error={fileError} />
      </div>
    </CrewRoomPanel>}
  </div>;
}

function quoteText(node: Nodes): string {
  if ('value' in node) return node.type === 'html' ? '' : node.value;
  if ('alt' in node) return node.alt ?? '';
  if (!('children' in node)) return '';
  return node.children.map(quoteText).join(['root', 'list', 'listItem', 'blockquote'].includes(node.type) ? ' ' : '');
}

function MessageQuote({ quote }: { quote?: CrewQuote }) {
  return <blockquote className="crew-message-quote" aria-label={quote ? `Em resposta a ${quote.name}` : 'Em resposta a uma mensagem'}>
    <DesktopIcon name="reply" size={13} />
    <strong>{quote?.name ?? 'Em resposta a uma mensagem'}</strong>
    {quote && <span>· {quoteText(fromMarkdown(quote.text)).replace(/\s+/g, ' ').trim()}</span>}
  </blockquote>;
}
