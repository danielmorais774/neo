import { useEffect, useId, useState } from 'react';
import { crew, type CrewAgent, type CrewBotAccess as Access, type CrewBotProvider, type CrewBotSourceOptions, type CrewPanelProvider, type CrewRoom } from '../lib/crew';
import { MEMORY_POLICIES, scopeName } from './crewBotDraft';
import DesktopIcon from './DesktopIcon';
import { ChoiceInput, SearchInput, SelectInput, Switch, TextArea } from './CrewFormControls';

type Update = (update: (access: Access) => Access) => void;
export interface CrewBotSourceCatalog {
  options?: CrewBotSourceOptions; loading: boolean; error: string; reload: () => void;
}

const UNAVAILABLE_LABELS: Record<string, string> = { skills: 'Habilidades', apps: 'Apps', folders: 'Pastas', files: 'Arquivos', tables: 'Tabelas' };

function ScopeSelect({ value, rooms, onChange, disabled, label = 'Onde vale' }: {
  value: string | null; rooms: CrewRoom[]; onChange: (room: string | null) => void; disabled?: boolean; label?: string;
}) {
  return <SelectInput label={label} compact value={value ?? ''} disabled={disabled} onChange={(event) => onChange(event.target.value || null)}>
    <option value="">Conversas diretas</option>
    {value && !rooms.some((room) => room.id === value) && <option value={value}>Sala indisponível</option>}
    {rooms.map((room) => <option key={room.id} value={room.id}>Sala {room.name}</option>)}
  </SelectInput>;
}

export function CrewBotMemory({ access, rooms, limit, disabled, onChange }: {
  access: Access; rooms: CrewRoom[]; limit?: number; disabled?: boolean; onChange: Update;
}) {
  const [draft, setDraft] = useState('');
  const [scope, setScope] = useState<string | null>(null);
  const id = useId();
  const full = limit !== undefined && access.memories.length >= limit;

  function add() {
    const text = draft.trim();
    if (!text || full) return;
    onChange((current) => ({ ...current, memory_policy: 'bot',
      memories: [...current.memories, { id: crypto.randomUUID(), text, room_id: scope }] }));
    setDraft('');
  }

  return <div className="crew-bot-screen-stack">
    <fieldset className="crew-bot-choices" disabled={disabled}>
      <legend>O que o bot lembra</legend>
      {MEMORY_POLICIES.map((policy) => <label key={policy.value} className="crew-bot-choice">
        <ChoiceInput type="radio" name={`${id}-policy`} value={policy.value} checked={access.memory_policy === policy.value}
          onChange={() => onChange((current) => ({ ...current, memory_policy: policy.value }))} />
        <span><strong>{policy.label}</strong><small>{policy.detail}</small></span>
      </label>)}
    </fieldset>

    <section className="crew-bot-block" aria-labelledby={`${id}-notes`}>
      <header>
        <h3 id={`${id}-notes`}>Anotações do bot</h3>
        <small>{access.memories.length}{limit !== undefined && ` de ${limit}`}</small>
      </header>
      {access.memory_policy !== 'bot' && access.memories.length > 0 && <p className="crew-bot-hint">
        As anotações só entram nas conversas com “Anotações do bot” selecionado.
        <button type="button" className="crew-link" disabled={disabled}
          onClick={() => onChange((current) => ({ ...current, memory_policy: 'bot' }))}>Usar anotações</button>
      </p>}
      {access.memories.length === 0 && <p className="crew-bot-empty">Nenhuma anotação. Escreva fatos que o bot deve saber sempre, como preferências e contexto do projeto.</p>}
      <ul className="crew-bot-notes">
        {access.memories.map((memory, index) => <li key={memory.id} className="crew-bot-note">
          <TextArea label={`Anotação ${index + 1}`} hideLabel compact rows={2} maxLength={500} disabled={disabled} value={memory.text}
            aria-invalid={!memory.text.trim() || undefined}
            onChange={(event) => onChange((current) => ({ ...current, memories: current.memories.map((item) =>
              item.id === memory.id ? { ...item, text: event.target.value } : item) }))} />
          <div className="crew-bot-note-meta">
            <ScopeSelect value={memory.room_id} rooms={rooms} disabled={disabled} onChange={(room_id) =>
              onChange((current) => ({ ...current, memories: current.memories.map((item) => item.id === memory.id ? { ...item, room_id } : item) }))} />
            <button type="button" className="crew-icon" aria-label={`Remover anotação ${index + 1}`} title="Remover" disabled={disabled}
              onClick={() => onChange((current) => ({ ...current, memories: current.memories.filter((item) => item.id !== memory.id) }))}>
              <DesktopIcon name="trash" size={15} />
            </button>
          </div>
        </li>)}
      </ul>
      <div className="crew-bot-composer">
        <TextArea label="Nova anotação" hideLabel compact rows={2} maxLength={500} value={draft} disabled={disabled || full}
          placeholder={full ? 'Limite de anotações atingido.' : 'Ex.: O projeto usa Python 3.13 e testes com pytest.'}
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={(event) => { if (event.key === 'Enter' && (event.metaKey || event.ctrlKey)) { event.preventDefault(); add(); } }} />
        <div className="crew-bot-note-meta">
          <ScopeSelect value={scope} rooms={rooms} disabled={disabled || full} onChange={setScope} />
          <button type="button" className="crew-secondary" disabled={disabled || full || !draft.trim()} onClick={add}>Adicionar</button>
        </div>
      </div>
    </section>
  </div>;
}

export function CrewBotSources({ access, rooms, catalog, disabled, onChange }: {
  access: Access; rooms: CrewRoom[]; catalog: CrewBotSourceCatalog; disabled?: boolean; onChange: Update;
}) {
  const [scope, setScope] = useState<string | null>(null);
  const [query, setQuery] = useState('');
  const id = useId();
  const { options } = catalog;
  const limit = options?.limits.sources;
  const full = limit !== undefined && access.sources.length >= limit;
  const term = query.trim().toLocaleLowerCase('pt-BR');
  const available = (options?.sources ?? []).filter((source) =>
    !access.sources.some((item) => item.kind === source.kind && item.id === source.id && item.room_id === scope)
    && (!term || source.name.toLocaleLowerCase('pt-BR').includes(term)));
  const unavailable = options ? Object.entries(UNAVAILABLE_LABELS)
    .filter(([kind]) => options.capabilities[kind]?.available === false).map(([, label]) => label) : [];

  return <div className="crew-bot-screen-stack">
    <p className="crew-bot-lead">O bot só lê os arquivos e as tabelas vinculados aqui, e cada fonte vale apenas no escopo escolhido.</p>
    <section className="crew-bot-block" aria-labelledby={`${id}-linked`}>
      <header>
        <h3 id={`${id}-linked`}>Vinculadas</h3>
        <small>{access.sources.length}{limit !== undefined && ` de ${limit}`}</small>
      </header>
      {access.sources.length === 0 ? <p className="crew-bot-empty">Nenhuma fonte vinculada.</p> : <ul className="crew-bot-rows">
        {access.sources.map((source, index) => {
          const item = options?.sources.find((entry) => entry.kind === source.kind && entry.id === source.id);
          const name = item?.name ?? `${source.kind === 'file' ? 'Arquivo' : 'Tabela'} ${source.id.slice(0, 8)}`;
          return <li key={`${source.kind}:${source.id}:${source.room_id}`}>
            <DesktopIcon name={source.kind === 'file' ? 'file' : 'table'} size={16} />
            <span><strong>{name}</strong><small>{source.kind === 'file' ? 'Arquivo' : 'Tabela'} · {scopeName(source.room_id, rooms)}</small></span>
            <button type="button" className="crew-icon" aria-label={`Desvincular ${name}`} title="Desvincular" disabled={disabled}
              onClick={() => onChange((current) => ({ ...current, sources: current.sources.filter((_, position) => position !== index) }))}>
              <DesktopIcon name="close" size={15} />
            </button>
          </li>;
        })}
      </ul>}
    </section>

    <section className="crew-bot-block" aria-labelledby={`${id}-add`}>
      <header><h3 id={`${id}-add`}>Vincular fonte</h3></header>
      {catalog.loading && !options && <p role="status" className="crew-bot-empty">Consultando arquivos e tabelas…</p>}
      {catalog.error && <p role="alert" className="crew-error">{catalog.error}
        <button type="button" className="crew-link" onClick={catalog.reload}>Tentar de novo</button></p>}
      {options && <>
        <ScopeSelect label="Disponível em" value={scope} rooms={rooms} disabled={disabled || full} onChange={setScope} />
        <SearchInput label="Buscar arquivo ou tabela" placeholder="Buscar arquivo ou tabela" value={query}
          disabled={disabled} onChange={(event) => setQuery(event.target.value)} />
        {full && <p className="crew-bot-hint">Limite de {limit} fontes atingido. Desvincule uma para adicionar outra.</p>}
        {available.length === 0 ? <p className="crew-bot-empty">{options.sources.length === 0
          ? 'Nenhum arquivo de texto ou tabela na sua conta.' : term ? 'Nada encontrado.' : 'Todas as fontes já estão vinculadas neste escopo.'}</p>
          : <ul className="crew-bot-rows crew-bot-rows--catalog">
            {available.map((source) => <li key={`${source.kind}:${source.id}`}>
              <DesktopIcon name={source.kind === 'file' ? 'file' : 'table'} size={16} />
              <span><strong>{source.name}</strong><small>{source.kind === 'file' ? 'Arquivo' : 'Tabela'}</small></span>
              <button type="button" className="crew-secondary" disabled={disabled || full} aria-label={`Vincular ${source.name}`}
                onClick={() => onChange((current) => ({ ...current,
                  sources: [...current.sources, { kind: source.kind, id: source.id, room_id: scope }] }))}>Vincular</button>
            </li>)}
          </ul>}
      </>}
    </section>
    {unavailable.length > 0 && <p className="crew-bot-footnote">Ainda indisponível nesta Oficina: {unavailable.join(', ')}.</p>}
  </div>;
}

function CrewBotMacAccess({ bot, provider, disabled, onSaved }: {
  bot: CrewAgent; provider: CrewPanelProvider; disabled?: boolean; onSaved: (bot: CrewAgent) => void;
}) {
  const botId = bot.id;
  const [enabled, setEnabled] = useState<boolean>();
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [confirm, setConfirm] = useState<'disable' | 'readonly' | 'writer'>();

  useEffect(() => {
    let active = true;
    void crew.botFullAccess(botId, provider)
      .then((value) => { if (active) setEnabled(value); })
      .catch((reason: unknown) => { if (active) setError(String(reason)); });
    return () => { active = false; };
  }, [botId, provider]);

  async function change(next: boolean) {
    setSaving(true);
    setError('');
    try {
      setEnabled(await crew.setBotFullAccess(botId, provider, next));
    } catch (reason) {
      setError(String(reason));
    } finally {
      setSaving(false);
    }
  }

  async function saveProfile(profile: 'readonly' | 'writer') {
    setSaving(true);
    setError('');
    try {
      if (enabled) {
        const active = await crew.setBotFullAccess(botId, provider, false);
        setEnabled(active);
      }
      onSaved(await crew.setPermissionProfile(bot, profile));
    } catch (reason) {
      setError(String(reason));
    } finally {
      setSaving(false);
      setConfirm(undefined);
    }
  }

  return <>
    <fieldset className="crew-bot-choices" disabled={disabled || saving || enabled === undefined}>
      <legend>Perfil de execução</legend>
      {bot.spec.permission_profile === 'reviewer' && <p>Revisor atribuído pelo Planejador.</p>}
      <button type="button" className="crew-secondary" aria-pressed={bot.spec.permission_profile === 'readonly'}
        onClick={() => enabled ? setConfirm('readonly') : void saveProfile('readonly')}>Leitura</button>
      <button type="button" className="crew-secondary" aria-pressed={bot.spec.permission_profile === 'writer'}
        onClick={() => enabled ? setConfirm('writer') : void saveProfile('writer')}>Dev local</button>
    </fieldset>
    <Switch label="Acesso total a este Mac" checked={enabled === true}
      description={<>
        <span>O bot pode executar comandos, acessar e alterar arquivos e abrir aplicativos com as permissões da sua conta, sem pedir aprovação a cada ação.</span>
        <span>O Workspace limita as ferramentas gerenciadas. O shell pode acessar o que a conta local permite.</span>
        {saving && <span role="status">Salvando permissão neste Mac…</span>}
        {enabled === undefined && !error && <span role="status">Consultando a permissão…</span>}
      </>}
      disabled={disabled || saving || enabled === undefined} onChange={(event) => {
        if (event.target.checked) void change(true);
        else setConfirm('disable');
      }} />
    {confirm && <div className="crew-bot-note-box" role="group" aria-label="Confirmar revogação local">
      <span>Revogar o acesso total e encerrar o turno do bot neste Mac?</span>
      <button type="button" className="crew-primary" disabled={saving} onClick={() => {
        if (confirm === 'disable') { setConfirm(undefined); void change(false); }
        else void saveProfile(confirm);
      }}>Confirmar revogação</button>
      <button type="button" className="crew-secondary" disabled={saving} onClick={() => setConfirm(undefined)}>Cancelar</button>
    </div>}
    {error && <p className="crew-bot-hint crew-error" role="alert">{error}</p>}
  </>;
}

export function CrewBotPermissions({ access, bot, provider, rooms, initialRoomId, disabled, onChange, onSaved }: {
  access: Access; bot: CrewAgent; provider: CrewBotProvider; rooms: CrewRoom[]; initialRoomId?: string;
  disabled?: boolean; onChange: Update; onSaved: (bot: CrewAgent) => void;
}) {
  const [roomId, setRoomId] = useState(initialRoomId ?? '');
  const [scope, setScope] = useState<{ room: string; data: Awaited<ReturnType<typeof crew.botWorkspaceAccess>> }>();
  const [scopeError, setScopeError] = useState('');
  useEffect(() => {
    if (!roomId) return;
    let active = true;
    void crew.botWorkspaceAccess(bot.id, roomId).then((data) => {
      if (active) { setScope({ room: roomId, data }); setScopeError(''); }
    }).catch((reason) => { if (active) setScopeError(String(reason)); });
    return () => { active = false; };
  }, [bot.id, bot.spec.profile_revision, roomId]);
  const effective = scope?.room === roomId ? scope.data : undefined;

  return <div className="crew-bot-screen-stack">
    <div className="crew-switch-group">
      <Switch label="Consultar o Zion da sala" checked={access.allow_zion} disabled={disabled}
        description={<>
          <span>Busca memórias do domínio da sala para responder. Não vale em conversas diretas.</span>
          {access.memory_policy === 'off' && access.allow_zion && <span className="crew-bot-warning">Sem efeito enquanto a memória estiver desligada.</span>}
        </>}
        onChange={(event) => onChange((current) => ({ ...current, allow_zion: event.target.checked }))} />
      <Switch label="Ler o repositório da sala" checked={access.allow_repo} disabled={disabled}
        description="Recebe uma cópia do commit escolhido na conversa, só para leitura. Desligado, a conversa com repositório é recusada."
        onChange={(event) => onChange((current) => ({ ...current, allow_repo: event.target.checked }))} />
      {provider !== 'neo' && <CrewBotMacAccess key={`${bot.id}:${provider}`} bot={bot} provider={provider}
        disabled={disabled} onSaved={onSaved} />}
    </div>
    {!!rooms.length && <section className="crew-bot-block">
      <header><h3>Acesso efetivo na sala</h3></header>
      <ScopeSelect value={roomId || null} rooms={rooms} onChange={(room) => setRoomId(room ?? '')} />
      {roomId && scopeError && <p className="crew-error" role="alert">{scopeError}</p>}
      {effective?.host === 'offline' && <p role="status">Mac offline</p>}
      {effective && (effective.resources.length ? <ul className="crew-bot-rows">{effective.resources.map((item) =>
        <li key={item.resource_id}><span><strong>{item.alias}</strong>
          <small>{item.available
            ? item.pre_selecionado ? 'Leitura pré-selecionada' : 'Leitura quando selecionado'
            : 'Indisponível'}{item.available && item.mode === 'read_or_edit' && ' · Edição após aprovação da tarefa'}</small>
        </span></li>)}</ul> : <p>Nenhum recurso do Workspace disponível para este bot.</p>)}
    </section>}
    <p className="crew-bot-note-box"><DesktopIcon name="shield" size={16} />
      <span>{provider === 'neo'
        ? 'O acesso local ao Mac está disponível para bots com Claude ou Codex.'
        : 'Rotinas, publicações e painéis de consulta seguem as permissões da Oficina.'}</span></p>
  </div>;
}
