import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import {
  CREW_BOT_PROVIDER_LABEL, crew, crewAvatarKindOf, crewBotAutomation, crewChatProvider,
  type CrewAgent, type CrewAgentProbe, type CrewAvatarKind, type CrewBotAvatar, type CrewBotColor, type CrewBotSourceOptions,
  type CrewRoom,
} from '../lib/crew';
import { CrewBotMemory, CrewBotPermissions, CrewBotSources, type CrewBotSourceCatalog } from './CrewBotAccess';
import CrewAvatar from './CrewAvatar';
import CrewBotModelPicker from './CrewBotModelPicker';
import CrewBotCapabilities from './CrewBotCapabilities';
import CrewBotProfileFields, { CrewNeoIdentitySwitch } from './CrewBotProfileFields';
import CrewBotRoutines, { CrewBotSharing } from './CrewBotRoutines';
import CrewMarkdownEditor from './CrewMarkdownEditor';
import CrewProviderIcon from './CrewProviderIcon';
import CrewSettingsLink from './CrewSettingsLink';
import CrewSettingsSaveState from './CrewSettingsSaveState';
import { MEMORY_POLICIES, accessOf, useCrewBotDraft, type CrewBotDraft, type CrewBotSection } from './crewBotDraft';
import DesktopIcon from './DesktopIcon';
import { ChoiceInput } from './CrewFormControls';

type Screen = 'home' | 'profile' | 'instructions' | 'memory' | 'sources' | 'permissions' | 'capabilities' | 'routines' | 'sharing';
type Icon = Parameters<typeof DesktopIcon>[0]['name'];

const SCREENS: Record<Exclude<Screen, 'home'>, { title: string; icon: Icon; section?: CrewBotSection }> = {
  profile: { title: 'Perfil', icon: 'user', section: 'profile' },
  instructions: { title: 'Instruções', icon: 'file', section: 'instructions' },
  memory: { title: 'Memória', icon: 'memory', section: 'memory' },
  sources: { title: 'Fontes', icon: 'folder', section: 'sources' },
  permissions: { title: 'Permissões', icon: 'shield', section: 'permissions' },
  capabilities: { title: 'Skills e ferramentas', icon: 'code' },
  routines: { title: 'Rotinas', icon: 'clock' },
  sharing: { title: 'Compartilhar', icon: 'share' },
};

const AVATARS: { value: CrewBotAvatar | null; label: string; icon?: Icon }[] = [
  { value: null, label: 'Inicial do nome' }, { value: 'bot', label: 'Robô', icon: 'bot' },
  { value: 'sparkles', label: 'Estrelas', icon: 'sparkles' }, { value: 'code', label: 'Código', icon: 'code' },
  { value: 'book', label: 'Livro', icon: 'book' }, { value: 'folder', label: 'Pasta', icon: 'folder' },
];

const COLORS: { value: CrewBotColor | null; label: string }[] = [
  { value: null, label: 'Padrão' }, { value: 'green', label: 'Verde' }, { value: 'blue', label: 'Azul' },
  { value: 'violet', label: 'Violeta' }, { value: 'amber', label: 'Âmbar' },
];

const plural = (count: number, one: string, many: string) => `${count} ${count === 1 ? one : many}`;

function NavItem({ screen, icon, title, detail, onOpen }: {
  screen: Screen; icon: Icon; title: string; detail: string; onOpen: (screen: Screen) => void;
}) {
  return <li><CrewSettingsLink section={screen} icon={icon} title={title} detail={detail} onClick={() => onOpen(screen)} /></li>;
}

function ProfileScreen({ draft, avatarBot, kind }: { draft: CrewBotDraft; avatarBot?: string; kind: CrewAvatarKind }) {
  const { name, profile, setField } = draft;
  const id = useId();
  return <div className="crew-bot-screen-stack crew-modal-form">
    <section className="crew-settings-avatar-panel" aria-label="Avatar">
      <CrewAvatar name={name || 'Bot'} kind={kind} profile={profile} size="large"
        botId={avatarBot} />
      <div className="crew-settings-avatar-options" role="group" aria-label="Símbolo do avatar">
        {AVATARS.map((item) => <button key={item.label} type="button" className="crew-icon" aria-label={item.label} title={item.label}
          aria-pressed={(profile.avatar ?? null) === item.value}
          onClick={() => setField('avatar', item.value)}>
          {item.icon ? <DesktopIcon name={item.icon} size={16} /> : <span className="crew-bot-initial">{(name || 'B').slice(0, 1).toLocaleUpperCase('pt-BR')}</span>}
        </button>)}
      </div>
      <div className="crew-bot-avatar-actions">
        <button type="button" className="crew-secondary" disabled={draft.uploading} onClick={() => void draft.uploadAvatar()}>
          {draft.uploading ? 'Enviando…' : profile.avatar_file_id ? 'Trocar imagem' : 'Usar uma imagem'}
        </button>
        {profile.avatar_file_id && <button type="button" className="crew-secondary" disabled={draft.uploading}
          onClick={draft.removeAvatarImage}>Remover imagem</button>}
      </div>
      {draft.avatarName && <small>{draft.avatarName}</small>}
    </section>
    <CrewBotProfileFields draft={draft} validateName />
    <fieldset className="crew-bot-colors">
      <legend>Cor do chat</legend>
      <div>
        {COLORS.map((color) => <label key={color.label} title={color.label}
          className={`crew-bot-swatch${color.value ? ` crew-bot-color--${color.value}` : ''}`}>
          <ChoiceInput type="radio" name={`${id}-color`} checked={(profile.color ?? null) === color.value}
            onChange={() => setField('color', color.value)} />
          <span aria-hidden="true" /><small>{color.label}</small>
        </label>)}
      </div>
    </fieldset>
  </div>;
}

export default function CrewBotSettings({ bot, panelId, rooms, roomId, probes, onClose, onSaved, onPublicationsChange }: {
  bot: CrewAgent; panelId?: string; rooms: CrewRoom[]; roomId?: string; probes: CrewAgentProbe[];
  onClose: () => void; onSaved: (bot: CrewAgent) => void; onPublicationsChange?: () => void;
}) {
  const [catalog, setCatalog] = useState<{ options?: CrewBotSourceOptions; loading: boolean; error: string }>({ loading: true, error: '' });
  const instructionsLimit = catalog.options?.limits.instructions;
  const draft = useCrewBotDraft(bot, { onSaved, instructionsLimit });
  const { name, provider, profile } = draft;
  const access = accessOf(profile.access);
  const [screen, setScreen] = useState<Screen>('home');
  const panel = useRef<HTMLElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const cameFrom = useRef<Screen | null>(null);
  const formId = useId();
  const pickerId = `${formId}-model-picker`;

  const fetchCatalog = useCallback(() => crew.botAccessSources()
    .then((options) => setCatalog({ options, loading: false, error: '' }))
    .catch((reason: unknown) => setCatalog((current) => ({ ...current, loading: false, error: String(reason) }))), []);
  useEffect(() => { void fetchCatalog(); }, [fetchCatalog]);
  function reloadCatalog() {
    setCatalog((current) => ({ ...current, loading: true, error: '' }));
    void fetchCatalog();
  }

  useLayoutEffect(() => {
    if (screen !== 'home') heading.current?.focus();
    else if (cameFrom.current) panel.current?.querySelector<HTMLButtonElement>(`[data-nav="${cameFrom.current}"]`)?.focus();
  }, [screen]);

  function open(next: Screen) {
    cameFrom.current = next;
    setScreen(next);
  }

  const sourceCatalog: CrewBotSourceCatalog = { ...catalog, reload: reloadCatalog };
  const policy = MEMORY_POLICIES.find((item) => item.value === access.memory_policy)?.label ?? 'Automática';
  const modelName = profile.models?.primary?.model ?? 'Padrão';
  const permissions = access.allow_zion && access.allow_repo ? 'Zion e repositório liberados'
    : access.allow_zion ? 'Só o Zion da sala' : access.allow_repo ? 'Só o repositório' : 'Sem Zion e sem repositório';
  const botRooms = rooms.filter((room) => room.settings.bot_publications?.[bot.id]
    || (room.settings.bot_ids ? room.settings.bot_ids.includes(bot.id) : bot.spec.chat_instructions === undefined));
  const scopeRoom = botRooms.find((room) => room.id === roomId)?.id;
  const runtime = crewChatProvider(bot);
  const nativeBot = runtime === 'claude' || runtime === 'codex';
  const avatarBot = profile.avatar_file_id === draft.savedAvatarFileId ? bot.id : undefined;
  const avatarKind = crewAvatarKindOf(bot.handle, provider, profile);
  const alert = draft.dirty && draft.issue ? draft.issue : draft.status === 'error' ? draft.error : '';

  const bodies: Record<Exclude<Screen, 'home'>, ReactNode> = {
    profile: <ProfileScreen draft={draft} avatarBot={avatarBot} kind={avatarKind} />,
    instructions: <>
      <p className="crew-bot-lead">O AGENT.md diz ao bot quem ele é e como trabalhar. Ele recebe este texto no início de cada conversa.</p>
      <CrewMarkdownEditor fill fileName="AGENT.md" label="Instruções do bot (AGENT.md)" value={profile.instructions}
        onChange={(value) => draft.setField('instructions', value)} limit={instructionsLimit}
        placeholder={'# Papel\nVocê revisa meus textos e explica as mudanças em frases curtas.'}
        hint="Markdown: títulos, listas, negrito e código." />
    </>,
    memory: <CrewBotMemory access={access} rooms={rooms} limit={catalog.options?.limits.memories} onChange={draft.setAccess} />,
    sources: <CrewBotSources access={access} rooms={rooms} catalog={sourceCatalog} onChange={draft.setAccess} />,
    permissions: <CrewBotPermissions access={access} bot={bot} provider={nativeBot ? runtime : 'neo'} onChange={draft.setAccess}
      rooms={botRooms} initialRoomId={scopeRoom} onSaved={onSaved} disabled={draft.dirty || draft.status === 'saving'} />,
    capabilities: nativeBot && <CrewBotCapabilities key={runtime} botId={bot.id} rooms={botRooms} initialRoomId={scopeRoom} />,
    routines: <CrewBotRoutines bot={bot} rooms={rooms} api={crewBotAutomation} />,
    sharing: <CrewBotSharing bot={bot} rooms={rooms} api={crewBotAutomation} onPublicationsChange={onPublicationsChange} />,
  };

  const home = <>
    <CrewSettingsLink section="profile" title={name.trim() || 'Sem nome'}
      detail={profile.title.trim() || 'Perfil, título, descrição e aparência'} onClick={() => open('profile')}
      avatar={<CrewAvatar name={name || 'Bot'} kind={avatarKind} profile={profile} size="large" botId={avatarBot} />} />
    <section className="crew-settings-nav-group" aria-labelledby={`${formId}-brain`}>
      <h3 id={`${formId}-brain`} className="crew-settings-nav-label">Cérebro</h3>
      <button type="button" className="crew-bot-model-trigger" popoverTarget={pickerId} aria-haspopup="dialog">
        <CrewProviderIcon provider={provider} />
        <span>{CREW_BOT_PROVIDER_LABEL[provider]}</span>
        <small title={modelName}>Modelo: {modelName}</small>
        <DesktopIcon name="tune" size={17} />
      </button>
      <CrewNeoIdentitySwitch draft={draft} handle={bot.handle} />
    </section>
    <nav aria-label="Seções do bot">
      <section className="crew-settings-nav-group">
        <h3 className="crew-settings-nav-label">Comportamento</h3>
        <ul className="crew-settings-nav">
          <NavItem screen="instructions" icon="file" title="Instruções" onOpen={open}
            detail={profile.instructions.trim() ? `AGENT.md · ${plural(profile.instructions.length, 'caractere', 'caracteres')}` : 'AGENT.md vazio'} />
          <NavItem screen="memory" icon="memory" title="Memória" onOpen={open}
            detail={access.memories.length ? `${policy} · ${plural(access.memories.length, 'anotação', 'anotações')}` : policy} />
          <NavItem screen="sources" icon="folder" title="Fontes" onOpen={open}
            detail={access.sources.length ? plural(access.sources.length, 'fonte vinculada', 'fontes vinculadas') : 'Nenhuma fonte vinculada'} />
          <NavItem screen="permissions" icon="shield" title="Permissões" onOpen={open} detail={permissions} />
          {nativeBot && <NavItem screen="capabilities" icon="code" title="Skills e ferramentas" onOpen={open}
            detail="Perfil de leitura por sala" />}
        </ul>
      </section>
      <section className="crew-settings-nav-group">
        <h3 className="crew-settings-nav-label">Automação</h3>
        <ul className="crew-settings-nav">
          <NavItem screen="routines" icon="clock" title="Rotinas" onOpen={open} detail="Tarefas agendadas e verificações" />
          <NavItem screen="sharing" icon="share" title="Compartilhar" onOpen={open} detail="Publicar o bot numa sala" />
        </ul>
      </section>
    </nav>
  </>;

  const current = screen === 'home' ? null : SCREENS[screen];

  return <aside id={panelId} ref={panel} className="crew-bot-settings" data-screen={screen} aria-labelledby={`${formId}-title`} onKeyDown={(event) => {
    if (event.key !== 'Escape' || event.defaultPrevented || event.currentTarget.querySelector(':popover-open')) return;
    event.preventDefault();
    if (screen === 'home') onClose();
    else setScreen('home');
  }}>
    <header className="crew-bot-settings-header">
      {current ? <button type="button" className="crew-icon" aria-label="Voltar para Configurações do bot" title="Voltar"
        onClick={() => setScreen('home')}><DesktopIcon name="back" size={17} /></button> : <DesktopIcon name="settings" size={17} />}
      <h2 id={`${formId}-title`} ref={heading} tabIndex={-1}>
        {current ? <><span className="crew-sr-only">Configurações do bot: </span>{current.title}</> : 'Configurações do bot'}
      </h2>
      <CrewSettingsSaveState saving={draft.dirty || draft.status === 'saving'} saved={draft.status === 'saved'}
        warning={Boolean(draft.dirty && draft.issue) || draft.status === 'error'} />
      <button type="button" className="crew-icon" autoFocus aria-label="Fechar configurações do bot" title="Fechar"
        onClick={onClose}><DesktopIcon name="close" size={17} /></button>
    </header>
    {alert && <div role="alert" className="crew-settings-alert">
      <span>{alert}</span>
      {!draft.issue && draft.status === 'error' && <button type="button" className="crew-link" onClick={draft.retry}>Tentar de novo</button>}
    </div>}
    <div key={screen} className={`crew-bot-settings-scroll${screen === 'instructions' ? ' crew-bot-settings-scroll--fill' : ''}`}>
      {screen === 'home' ? home : bodies[screen]}
    </div>
    <CrewBotModelPicker id={pickerId} provider={provider} value={profile.models?.primary ?? null} probes={probes}
      onChange={draft.selectModel} />
  </aside>;
}
