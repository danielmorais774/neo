import { useLayoutEffect, useRef, useState, type ChangeEvent, type ReactNode } from 'react';
import {
  crew, crewAvatarKind, crewChatProvider, type CrewAgent, type CrewDomain, type CrewHistoryAction, type CrewRoom, type CrewRoomIcon,
} from '../lib/crew';
import CrewAvatar from './CrewAvatar';
import { CrewButton, ChoiceInput, SelectInput, Switch, TextArea, TextInput } from './CrewFormControls';
import CrewIconButton from './CrewIconButton';
import CrewSettingsLink from './CrewSettingsLink';
import CrewSettingsSaveState from './CrewSettingsSaveState';
import { channelError } from '../lib/channels';
import type { CrewRoomDraft } from './crewRoomDraft';
import DesktopIcon from './DesktopIcon';
import './CrewRoomSettings.css';

const icons: Record<CrewRoomIcon, string> = {
  rooms: 'Canal', sparkles: 'Estrela', code: 'Código', book: 'Livro', folder: 'Pasta',
};
type Icon = Parameters<typeof DesktopIcon>[0]['name'];

const sections = {
  identity: { title: 'Identidade' },
  instructions: { title: 'Instruções do chat', icon: 'file' },
  coordination: { title: 'Coordenação', icon: 'tune' },
  members: { title: 'Membros', icon: 'bot' },
  memory: { title: 'Memórias', icon: 'memory' },
  workspace: { title: 'Workspace', icon: 'folder' },
  zion: { title: 'Pastas do Zion', icon: 'zion' },
  history: { title: 'Histórico do chat', icon: 'clock' },
} satisfies Record<string, { title: string; icon?: Icon }>;

const sectionGroups = [
  { label: 'Conversa', items: ['coordination', 'members', 'instructions', 'history'] },
  { label: 'Contexto e arquivos', items: ['memory', 'workspace', 'zion'] },
] as const;

type RoomSection = keyof typeof sections;

const historyActions = [
  {
    action: 'compact', label: 'Compactar contexto', button: 'Compactar',
    description: 'Use um resumo no lugar das mensagens recentes nos próximos turnos.',
    success: 'Contexto compactado.',
  },
  {
    action: 'delete', label: 'Excluir histórico', button: 'Excluir',
    description: 'Apague as mensagens e respostas do chat desta conversa.',
    success: 'Histórico do chat excluído.',
  },
] as const;

type TextField = 'name' | 'title' | 'instructions';

export default function CrewRoomSettings({ room, threadId, agents, draft, repos, workspace, onHistory, onClose }: {
  room: CrewRoom; threadId: string; agents: CrewAgent[]; draft: CrewRoomDraft; repos: CrewDomain['repos'];
  onHistory: (action: CrewHistoryAction, room?: CrewRoom) => void;
  onClose: () => void;
  workspace?: { count: number; content: ReactNode };
}) {
  const [section, setSection] = useState<RoomSection>();
  const lastSection = useRef<RoomSection>(undefined);
  const scroll = useRef<HTMLDivElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const [typing, setTyping] = useState<{ field: TextField; value: string }>();
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState<CrewHistoryAction | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [notice, setNotice] = useState<{ text: string; error?: boolean }>();
  const { values, edit } = draft;
  const { name, title, instructions, icon, default_repo: defaultRepo, bots: selected, memories } = values;
  const planners = agents.filter((agent) => selected.includes(agent.id) && crewChatProvider(agent) === 'neo'
    && agent.spec.chat_instructions !== undefined && !room.settings.bot_publications?.[agent.id]);
  const planner = planners.find((agent) => agent.id === values.planner_id);
  const activeRouting = Boolean(planner && values.coordinator_routing);
  const selectableRepos = repos.filter((repo) => repos.filter((other) => other.name === repo.name).length === 1);

  function textField(field: TextField) {
    return {
      value: typing?.field === field ? typing.value : values[field],
      onChange: (event: ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => {
        const value = event.target.value;
        setTyping({ field, value });
        edit({ [field]: value });
      },
      onBlur: () => setTyping(undefined),
    };
  }

  useLayoutEffect(() => {
    if (!scroll.current) return;
    scroll.current.scrollTop = 0;
    if (section) heading.current?.focus();
    else if (lastSection.current) {
      scroll.current.querySelector<HTMLButtonElement>(`[data-nav="${lastSection.current}"]`)?.focus();
    }
  }, [section]);

  function openSection(next: RoomSection) {
    lastSection.current = next;
    setSection(next);
  }

  function goBack() {
    setConfirmDelete(false);
    setTyping(undefined);
    setSection(undefined);
  }

  const historyDisabled = !!busy || draft.saving || draft.dirty && !draft.error;

  async function changeHistory(action: typeof historyActions[number]) {
    if (historyDisabled) return;
    if (action.action === 'delete' && !confirmDelete) {
      setConfirmDelete(true);
      return;
    }
    setBusy(action.action);
    setNotice(undefined);
    try {
      const updated = await crew.changeRoomHistory(room.id, threadId, action.action);
      onHistory(action.action, 'settings' in updated ? updated : undefined);
      setNotice({ text: action.success });
      setConfirmDelete(false);
    } catch (error) {
      setNotice({ text: channelError(error), error: true });
    } finally {
      setBusy(null);
    }
  }

  const summaries = {
    coordination: planner?.name ?? 'Sem coordenador',
    members: selected.length === 1 ? '1 bot na sala' : `${selected.length} bots na sala`,
    instructions: instructions.trim() ? 'Instruções definidas' : 'Sem instruções',
    memory: `${values.memory_enabled ? 'Ativas' : 'Desativadas'} · ${memories.length} de 12 notas`,
    workspace: workspace ? `${workspace.count} ${workspace.count === 1 ? 'vínculo' : 'vínculos'}` : 'Repositórios e pastas vinculados',
    zion: repos.length === 1 ? '1 pasta no domínio' : `${repos.length} pastas no domínio`,
    history: 'Compactar contexto ou excluir mensagens',
  };

  return <div className="crew-room-settings" onKeyDown={(event) => {
    if (event.key !== 'Escape' || event.defaultPrevented) return;
    event.preventDefault();
    if (section) goBack();
    else onClose();
  }}>
    <header className="crew-room-panel-header crew-room-settings-header">
      {section ? <button type="button" className="crew-icon" aria-label="Voltar para Configurações da sala" title="Voltar"
        onClick={goBack}><DesktopIcon name="back" size={17} /></button> : <DesktopIcon name="settings" size={17} />}
      <div className="crew-room-panel-title">
        <h3 ref={heading} tabIndex={-1}>{section ? sections[section].title : 'Configurações da sala'}</h3>
        <small>{room.zion_domain}</small>
      </div>
      <CrewSettingsSaveState saving={draft.saving || draft.dirty} saved={!!draft.lastUpdate}
        warning={draft.invalidName || !!draft.error} />
      <button type="button" className="crew-icon" aria-label="Fechar painel" title="Fechar painel" onClick={onClose}>
        <DesktopIcon name="close" size={17} />
      </button>
    </header>
    {(draft.invalidName || draft.error) && <div className="crew-settings-alert" role="alert">
      {draft.invalidName && <span>Preencha o nome da sala em Identidade.</span>}
      {draft.error && <span>{draft.error}</span>}
      {draft.error && draft.dirty && <button type="button" className="crew-link" disabled={!!busy} onClick={draft.retry}>Tentar de novo</button>}
    </div>}
    <div className="crew-room-settings-scroll" ref={scroll}>
      <div className="crew-modal-form">
        {!section && <div>
          <CrewSettingsLink section="identity" title={name.trim() || 'Sala sem nome'}
            detail={title.trim() || 'Nome, título e ícone'} onClick={() => openSection('identity')}
            avatar={<CrewAvatar name={name} icon={icon} size="large" />} />
          <nav aria-label="Seções da sala">
            {sectionGroups.map(({ label, items }) => <section className="crew-settings-nav-group" key={label}>
              <h4 className="crew-settings-nav-label">{label}</h4>
              <ul className="crew-settings-nav">
                {items.map((item) => <li key={item}>
                  <CrewSettingsLink section={item} {...sections[item]} detail={summaries[item]} onClick={() => openSection(item)} />
                </li>)}
              </ul>
            </section>)}
          </nav>
        </div>}

        {section === 'identity' && <fieldset className="crew-room-fields" disabled={!!busy} aria-label="Identidade da sala">
          <div className="crew-settings-avatar-panel">
            <CrewAvatar name={name} icon={icon} size="large" />
            <div className="crew-settings-avatar-options" aria-label="Ícone da sala" role="group">
              {(Object.entries(icons) as [CrewRoomIcon, string][]).map(([value, label]) =>
                <CrewIconButton key={value} icon={value} size={16} aria-pressed={icon === value}
                  label={label} onClick={() => edit({ icon: value })} />)}
            </div>
          </div>
          <TextInput label="Nome" required maxLength={48} {...textField('name')} />
          <TextInput label="Título" maxLength={140} {...textField('title')}
            placeholder="Qual é o propósito desta sala?" />
        </fieldset>}

        {section === 'instructions' && <TextArea label="Instruções do chat" hideLabel rows={8} maxLength={4000}
          {...textField('instructions')} disabled={!!busy}
          placeholder="Como os bots devem responder nesta sala?" />}

        {section === 'coordination' && <fieldset className="crew-room-fields" disabled={!!busy} aria-label="Preferências de coordenação">
          <SelectInput label="Coordenador" value={planner?.id ?? ''} onChange={(event) => {
            const plannerId = event.target.value;
            edit({ planner_id: plannerId || null, ...(!plannerId && { coordinator_routing: false }) });
          }}>
            <option value="">Desativado</option>
            {planners.map((agent) => <option key={agent.id} value={agent.id}>{agent.name}</option>)}
          </SelectInput>
          <div className="crew-switch-group">
            <Switch label="Roteamento por mensagem" description="Envie mensagens sem menção ao Coordenador desta sala."
              checked={activeRouting} disabled={!planner} onChange={(event) => edit({ coordinator_routing: event.target.checked })} />
            {activeRouting && <>
              <Switch label="Exigir revisão nas correções" checked={values.coordinator_review_required}
                onChange={(event) => edit({ coordinator_review_required: event.target.checked })} />
              <Switch label="Permitir entrega sem suíte configurada" checked={values.coordinator_tests_optional}
                onChange={(event) => edit({ coordinator_tests_optional: event.target.checked })} />
            </>}
          </div>
        </fieldset>}

        {section === 'members' && <fieldset className="crew-choice-list" disabled={!!busy}>
          <legend>{summaries.members}</legend>
          {agents.map((agent) => <label className="crew-choice" key={agent.id}>
            <CrewAvatar name={agent.name} kind={crewAvatarKind(agent)} profile={agent.spec.profile} botId={agent.id} />
            <span><strong>{agent.name}</strong><small>{crewAvatarKind(agent) === 'neo' ? 'Coordenador da Oficina' :
              ({ neo: 'Baseado no Neo', claude: 'Baseado em Claude', codex: 'Baseado em Codex' } as Record<string, string>)[crewChatProvider(agent)]
              ?? 'Bot da Oficina'}</small></span>
            <ChoiceInput type="checkbox" checked={selected.includes(agent.id)} onChange={(event) => {
              const checked = event.target.checked;
              const bots = checked ? [...selected, agent.id] : selected.filter((id) => id !== agent.id);
              edit({ bots, ...(!checked && agent.id === values.planner_id && { planner_id: null, coordinator_routing: false }) });
            }} />
          </label>)}
          {agents.length === 0 && <p className="crew-room-settings-hint">Não há bots disponíveis na Oficina.</p>}
        </fieldset>}

        {section === 'memory' && <fieldset className="crew-room-fields" disabled={!!busy} aria-label="Memórias da sala">
          <Switch label="Usar memórias da sala" description="As notas salvas aqui entram no contexto do chat da sala."
            checked={values.memory_enabled} onChange={(event) => edit({ memory_enabled: event.target.checked })} />
          <section className="crew-room-fields">
            <header className="crew-room-settings-subhead"><h4>Notas</h4><small>{memories.length} de 12</small></header>
            {memories.length ? <ul className="crew-room-list crew-room-settings-list">{memories.map((memory, index) =>
              <li key={index}><span>{memory}</span>
                <CrewIconButton icon="close" size={15} label={`Remover memória ${index + 1}`}
                  onClick={() => edit({ memories: memories.filter((_, i) => i !== index) })} />
              </li>)}</ul> : <p className="crew-room-settings-hint">Nenhuma memória salva.</p>}
            <div className="crew-room-note">
              <TextArea label="Nova memória" placeholder="Uma preferência ou fato para lembrar" rows={2}
                disabled={memories.length >= 12} value={note} maxLength={500} onChange={(event) => setNote(event.target.value)} />
              <CrewButton disabled={!note.trim() || memories.length >= 12}
                onClick={() => { edit({ memories: [...memories, note.trim()] }); setNote(''); }}>Adicionar</CrewButton>
            </div>
          </section>
        </fieldset>}

        {section === 'zion' && <fieldset className="crew-room-fields" disabled={!!busy} aria-label="Pastas do domínio">
          {!room.settings.read_only && (selectableRepos.length > 0 || defaultRepo) && <SelectInput
            label="Pasta padrão para leitura" value={defaultRepo} onChange={(event) => edit({ default_repo: event.target.value })}>
            <option value="">Sem pasta padrão</option>
            {defaultRepo && !selectableRepos.some((repo) => repo.name === defaultRepo) &&
              <option value={defaultRepo} disabled>{defaultRepo} · Indisponível</option>}
            {selectableRepos.map((repo) => <option key={repo.path} value={repo.name}>{repo.name}</option>)}
          </SelectInput>}
          {repos.length ? <ul className="crew-room-list crew-room-settings-list">{repos.map((repo) =>
            <li key={repo.path}><DesktopIcon name="folder" size={16} />
              <span><strong>{repo.name}</strong><small>{repo.path}</small></span></li>)}</ul>
            : <p className="crew-room-settings-hint">Nenhuma pasta cadastrada no domínio.</p>}
        </fieldset>}

        {section === 'history' && notice && <p className={notice.error ? 'crew-error' : 'crew-room-notice'}
          role={notice.error ? 'alert' : 'status'}>{notice.text}</p>}
        {section === 'history' && <section className="crew-room-history" aria-label="Ações do histórico">
          {historyActions.map((entry) => <div className="crew-room-history-row" key={entry.action}>
            <div><strong>{entry.label}</strong>
              <p>{entry.action === 'delete' && confirmDelete
                ? 'Confirme a exclusão das mensagens de todos os turnos do chat desta conversa.'
                : entry.description}</p></div>
            <div className="crew-room-history-actions">
              {entry.action === 'delete' && confirmDelete && <CrewButton
                disabled={!!busy} onClick={() => setConfirmDelete(false)}>Cancelar</CrewButton>}
              <CrewButton variant={entry.action === 'delete' ? 'danger' : 'secondary'}
                disabled={historyDisabled} onClick={() => void changeHistory(entry)}>
                {busy === entry.action ? 'Aguarde…' : entry.action === 'delete' && confirmDelete ? 'Confirmar exclusão' : entry.button}
              </CrewButton>
            </div>
          </div>)}
        </section>}
      </div>
      <div hidden={section !== 'workspace'}>
        {workspace?.content ?? <p className="crew-room-settings-hint">Workspace indisponível no momento.</p>}
      </div>
    </div>
  </div>;
}
