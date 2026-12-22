import { useId, useRef, useState, type FormEvent } from 'react';
import { channelError } from '../lib/channels';
import { crew, type CrewAgent, type CrewPanelProvider, type CrewWorkspace, type CrewWorkspaceLink } from '../lib/crew';
import { CrewButton, SelectInput, Switch, TextInput } from './CrewFormControls';
import CrewIconButton from './CrewIconButton';
import DesktopIcon from './DesktopIcon';

const validAlias = (alias: string) => /^[A-Za-z0-9][A-Za-z0-9._-]{0,47}$/.test(alias);
const suggestAlias = (name: string) => name.normalize('NFD').replace(/\p{Diacritic}/gu, '')
  .replace(/[^A-Za-z0-9._-]+/g, '-').replace(/^[^A-Za-z0-9]+/, '').slice(0, 48);

const linkGroups = [
  { kind: 'git_repo', title: 'Repositórios Git', icon: 'code', add: 'Vincular repositório', empty: 'Nenhum repositório vinculado.' },
  { kind: 'live_folder', title: 'Pastas ao vivo', icon: 'folder', add: 'Vincular pasta', empty: 'Nenhuma pasta vinculada.' },
] as const;

type LinkKind = CrewWorkspaceLink['kind'];
type Editor =
  | { action: 'linkRepo'; kind: 'git_repo' }
  | { action: 'linkFolder'; kind: 'live_folder'; folder: { id: string; name: string } }
  | { action: 'edit'; kind: LinkKind; link: CrewWorkspaceLink };

type ReaderOption = { id: string; name: string; unavailable?: string };

function FolderReaders({ options, value, onChange }: {
  options: ReaderOption[]; value: string[]; onChange: (ids: string[]) => void;
}) {
  const id = useId();
  const toggle = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState(false);
  const selected = options.filter((bot) => value.includes(bot.id));

  return <div className="crew-field" onKeyDown={(event) => {
    if (event.key !== 'Escape' || !open) return;
    event.preventDefault();
    setOpen(false);
    toggle.current?.focus();
  }}>
    <span className="crew-field-label" id={`${id}-label`}>Bots que podem ler</span>
    <button type="button" ref={toggle} className="crew-control crew-folder-reader-select"
      aria-labelledby={`${id}-label ${id}-selection`} aria-describedby={`${id}-hint`}
      aria-expanded={open && options.length > 0} aria-controls={`${id}-options`}
      disabled={!options.length} onClick={() => setOpen(!open)}>
      <span className="crew-folder-reader-chips" id={`${id}-selection`}>
        {selected.length ? selected.map((bot) => <span className="crew-folder-reader-chip" key={bot.id}>
          <DesktopIcon name="bot" size={13} />{bot.name}
        </span>) : <span>{open ? 'Nenhum bot selecionado' : 'Selecionar bots'}</span>}
      </span>
      <DesktopIcon name="chevron" size={15} />
    </button>
    <span className="crew-field-hint" id={`${id}-hint`}>
      {options.length
        ? 'Os bots selecionados têm acesso de leitura aos arquivos no Mac quando você inclui esta pasta em uma mensagem.'
        : 'Nenhum bot local da sala está habilitado para ler pastas neste Mac.'}
    </span>
    <div className="crew-folder-reader-options" role="group" aria-labelledby={`${id}-label`}
      id={`${id}-options`} hidden={!open || !options.length}>
      {options.map((bot) => {
        const checked = value.includes(bot.id);
        return <button type="button" key={bot.id} aria-pressed={checked} disabled={!checked && !!bot.unavailable}
          onClick={() => {
            if (bot.unavailable) toggle.current?.focus({ preventScroll: true });
            onChange(checked ? value.filter((id) => id !== bot.id) : [...value, bot.id]);
          }}>
          <span className="crew-folder-reader-name">{bot.name}{bot.unavailable && <small>{bot.unavailable}</small>}</span>
          <span className="crew-folder-reader-indicator"><DesktopIcon name={checked ? 'check' : 'plus'} size={14} /></span>
        </button>;
      })}
    </div>
  </div>;
}

export default function CrewWorkspaceSettings({ roomId, workspace, readers, readOnly, onChange }: {
  roomId: string; workspace: CrewWorkspace; readers: (CrewAgent & { provider: CrewPanelProvider })[];
  readOnly: boolean; onChange: () => void;
}) {
  const headingId = useId();
  const editorTrigger = useRef<HTMLButtonElement>(null);
  const [editor, setEditor] = useState<Editor>();
  const [choice, setChoice] = useState('');
  const [candidateResource, setCandidateResource] = useState('');
  const [alias, setAlias] = useState('');
  const [preselected, setPreselected] = useState(false);
  const [readerIds, setReaderIds] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<{ kind: LinkKind; message: string }>();
  const candidates = workspace.candidates.map((item) => ({ ...item, value: `candidate:${item.id}` }));
  const resources = workspace.resources.filter((item) => item.kind === 'git_repo'
    && !workspace.links.some((link) => link.resource_id === item.id))
    .map((item) => ({ ...item, value: item.id, pre_selecionado: false }));
  const repositoryChoices = [...candidates, ...resources];
  const selected = repositoryChoices.find((item) => item.value === choice);

  const folderProviders = workspace.live_folder_providers ?? ['claude'];
  const offeredReaders = readers.filter((bot) =>
    workspace.host !== 'online' || (workspace.live_folders && folderProviders.includes(bot.provider)));
  const readerOptions: ReaderOption[] = offeredReaders.map(({ id, name }) => ({ id, name }));
  for (const id of readerIds) {
    if (readerOptions.some((bot) => bot.id === id)) continue;
    const bot = readers.find((bot) => bot.id === id);
    readerOptions.push(bot
      ? { id, name: bot.name, unavailable: 'Leitura indisponível neste Mac' }
      : { id, name: 'Bot indisponível', unavailable: 'Fora dos bots locais habilitados na sala' });
  }

  const canLinkRepo = workspace.host === 'online' && !readOnly;
  const canLinkFolder = workspace.host === 'online' && workspace.live_folders;

  function openEditor(next: Editor, trigger: HTMLButtonElement) {
    editorTrigger.current = trigger;
    setChoice('');
    setCandidateResource('');
    setAlias(next.action === 'edit' ? next.link.alias : next.action === 'linkFolder' ? suggestAlias(next.folder.name) : '');
    setPreselected(next.action === 'edit' && next.link.pre_selecionado);
    setReaderIds(next.action === 'edit' ? next.link.reader_ids : []);
    setError(undefined);
    setEditor(next);
  }

  function restoreFocus(trigger: HTMLButtonElement | null) {
    requestAnimationFrame(() => {
      if (trigger?.isConnected && !trigger.disabled) trigger.focus({ preventScroll: true });
    });
  }

  function closeEditor() {
    setEditor(undefined);
    setReaderIds([]);
    setError(undefined);
    restoreFocus(editorTrigger.current);
  }

  async function change(kind: LinkKind, operation: () => Promise<unknown>, afterSuccess?: () => void) {
    setBusy(true);
    setError(undefined);
    try {
      await operation();
      afterSuccess?.();
      onChange();
    } catch (cause) {
      setError({ kind, message: channelError(cause) });
    } finally {
      setBusy(false);
    }
  }

  async function chooseFolder(trigger: HTMLButtonElement) {
    setBusy(true);
    setError(undefined);
    try {
      const folder = await crew.chooseWorkspaceFolder();
      if (folder) openEditor({ action: 'linkFolder', kind: 'live_folder', folder }, trigger);
      else restoreFocus(trigger);
    } catch (cause) {
      setError({ kind: 'live_folder', message: channelError(cause) });
      restoreFocus(trigger);
    } finally {
      setBusy(false);
    }
  }

  function chooseRepo(value: string) {
    const item = repositoryChoices.find((entry) => entry.value === value);
    setChoice(value);
    setCandidateResource(value.startsWith('candidate:') ? crypto.randomUUID() : '');
    setAlias(item ? suggestAlias(item.name) : '');
    setPreselected(item?.pre_selecionado ?? false);
    setError(undefined);
  }

  const editedResource = editor?.action === 'edit' ? editor.link.resource_id : undefined;
  const aliasTaken = workspace.links.some((link) =>
    link.resource_id !== editedResource && link.alias.toLowerCase() === alias.toLowerCase());
  const aliasError = alias && !validAlias(alias)
    ? 'Comece com uma letra ou número. Use apenas letras sem acento, números, ponto, hífen ou sublinhado.'
    : aliasTaken ? 'Este alias já está em uso na sala.' : undefined;
  const canSave = validAlias(alias) && !aliasTaken && !!editor && (
    editor.action === 'edit'
    || (editor.action === 'linkRepo' && canLinkRepo && !!selected)
    || (editor.action === 'linkFolder' && canLinkFolder && readerIds.length > 0
      && readerIds.every((id) => offeredReaders.some((bot) => bot.id === id)))
  );

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!editor || busy || !canSave) return;
    if (editor.action === 'edit') {
      const link = editor.link;
      const readersChanged = link.kind === 'live_folder'
        && (readerIds.length !== link.reader_ids.length || readerIds.some((id) => !link.reader_ids.includes(id)));
      void change(editor.kind, () => crew.editWorkspaceLink(roomId, link.resource_id, {
        alias, pre_selecionado: preselected, revision: link.revision,
        ...(readersChanged && { reader_ids: readerIds }),
      }), closeEditor);
    } else if (editor.action === 'linkFolder') {
      void change(editor.kind, () => crew.linkLiveFolder(roomId, {
        resource_id: editor.folder.id, name: editor.folder.name, alias, reader_ids: readerIds,
      }), closeEditor);
    } else if (selected) {
      const isCandidate = choice.startsWith('candidate:');
      void change(editor.kind, () => crew.linkWorkspace(roomId, {
        resource_id: isCandidate ? candidateResource : selected.id,
        ...(isCandidate && { candidate_id: selected.id }),
        alias, pre_selecionado: preselected,
      }), closeEditor);
    }
  }

  return <div className="crew-workspace-fields">
    {workspace.host === 'offline' && <p className="crew-room-settings-hint" role="status">Conecte o Mac para criar vínculos no Workspace.</p>}
    {workspace.host === 'unsupported' && <p className="crew-room-settings-hint" role="status">O Workspace está indisponível nesta versão do host.</p>}
    {linkGroups.map(({ kind, title, icon, add, empty }) => {
      const links = workspace.links.filter((link) => link.kind === kind);
      const id = `${headingId}-${kind}`;
      const open = editor?.kind === kind;
      const adding = open && editor.action !== 'edit';
      const repoPicker = open && editor.action === 'linkRepo' && repositoryChoices.length > 0;
      const showFields = open && (editor.action !== 'linkRepo' || !!selected);
      const resourceName = open && (editor.action === 'edit' ? editor.link.name : editor.action === 'linkFolder' && editor.folder.name);
      return <section className="crew-workspace-fields crew-workspace-group" key={kind} aria-labelledby={id}>
        <header className="crew-workspace-group-header">
          <h4 id={id}><DesktopIcon name={icon} size={17} />{title}</h4>
          {(kind !== 'git_repo' || !readOnly) && <CrewIconButton icon="plus" label={add} className="crew-workspace-add"
            aria-expanded={adding} aria-controls={adding ? `${id}-editor` : undefined}
            disabled={busy || !(kind === 'git_repo' ? canLinkRepo : canLinkFolder)}
            onClick={(event) => {
              if (adding) closeEditor();
              else if (kind === 'git_repo') openEditor({ action: 'linkRepo', kind }, event.currentTarget);
              else void chooseFolder(event.currentTarget);
            }} />}
        </header>
        {open && <form id={`${id}-editor`} key={editor.action === 'edit' ? editor.link.resource_id : editor.action}
          onSubmit={submit} onKeyDown={(event) => {
            if (event.key !== 'Escape' || event.defaultPrevented || busy) return;
            event.preventDefault();
            closeEditor();
          }}>
          <fieldset className="crew-workspace-fields crew-workspace-editor" aria-labelledby={`${id}-editor-title`} disabled={busy}>
            <div className="crew-workspace-editor-heading">
              <strong id={`${id}-editor-title`}>{editor.action === 'edit' ? 'Editar vínculo' : add}</strong>
              {resourceName && <small>{resourceName}</small>}
            </div>
            {repoPicker && <SelectInput label="Repositório" value={choice} autoFocus onChange={(event) => chooseRepo(event.target.value)}>
              <option value="">Selecione um repositório</option>
              {candidates.length > 0 && <optgroup label="Candidatos do Zion">{candidates.map((item) =>
                <option key={item.value} value={item.value}>{item.name}</option>)}</optgroup>}
              {resources.length > 0 && <optgroup label="Recursos da conta">{resources.map((item) =>
                <option key={item.value} value={item.value}>{item.name}</option>)}</optgroup>}
            </SelectInput>}
            {editor.action === 'linkRepo' && !repoPicker &&
              <p className="crew-room-settings-hint">Nenhum repositório disponível para vincular a esta sala.</p>}
            {showFields && <>
              <TextInput label="Alias" value={alias} maxLength={48} autoFocus={editor.action !== 'linkRepo'}
                error={aliasError}
                onChange={(event) => setAlias(event.target.value)} />
              {kind === 'git_repo'
                ? <Switch label="Pré-selecionar na conversa" checked={preselected}
                  description="Inclui este repositório na seleção inicial das opções de envio da sala."
                  onChange={(event) => setPreselected(event.target.checked)} />
                : <FolderReaders options={readerOptions} value={readerIds} onChange={setReaderIds} />}
            </>}
            <div className="crew-workspace-editor-actions">
              <CrewButton autoFocus={!showFields && !repoPicker} onClick={closeEditor}>Cancelar</CrewButton>
              {(showFields || repoPicker) && <CrewButton type="submit" variant="primary" disabled={!canSave}>
                {editor.action === 'edit' ? 'Salvar vínculo' : 'Confirmar vínculo'}
              </CrewButton>}
            </div>
          </fieldset>
        </form>}
        {error?.kind === kind && <p className="crew-error" role="alert">{error.message}</p>}
        {kind === 'live_folder' && workspace.host === 'online' && !workspace.live_folders &&
          <p className="crew-room-settings-hint">Esta versão do host não oferece pastas ao vivo.</p>}
        {links.length ? <ul className="crew-room-list crew-room-settings-list crew-workspace-links">{links.map((link) =>
          <li key={link.resource_id}>
            <span>
              <strong>{link.alias}</strong>
              <small>{link.name !== link.alias && `${link.name} · `}{link.available ? 'Disponível' : 'Indisponível'}</small>
            </span>
            <div className="crew-workspace-link-actions">
              <CrewButton aria-label={`Editar ${link.alias}`} disabled={busy} onClick={(event) =>
                openEditor({ action: 'edit', kind, link }, event.currentTarget)}>Editar</CrewButton>
              <CrewButton aria-label={`Desvincular ${link.alias}`} disabled={busy} onClick={() =>
                void change(kind, () => crew.removeWorkspaceLink(roomId, link.resource_id, link.revision),
                  editor?.action === 'edit' && editor.link.resource_id === link.resource_id ? closeEditor : undefined)}>Desvincular</CrewButton>
            </div>
          </li>)}</ul> : <p className="crew-room-settings-hint crew-workspace-empty">{empty}</p>}
      </section>;
    })}
  </div>;
}
