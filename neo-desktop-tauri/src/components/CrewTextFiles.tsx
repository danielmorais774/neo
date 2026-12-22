import { useEffect, useEffectEvent, useRef, useState } from 'react';
import { crewFiles, isMarkdownFile, textFileName, updateTextDocument, type OpenTextDocument, type UpdateTextDocuments } from '../lib/crewFiles';
import vscodeIcon from '../assets/vscode.svg';
import CrewMarkdownEditor from './CrewMarkdownEditor';
import DesktopIcon from './DesktopIcon';

function FilePath({ path, name }: { path: string; name: string }) {
  const folders = path.split(/[\\/]/).filter(Boolean).slice(0, -1);
  const extension = name.lastIndexOf('.');
  return <div className="crew-text-path" role="group" aria-label={`Caminho do arquivo: ${path}`} title={path}>
    {folders.length > 0 && <span className="crew-text-path-folders" aria-hidden="true">
      {folders.length > 2 && <span className="crew-text-path-omitted">… /</span>}
      {folders.slice(-2).map((folder, index) => <span className="crew-text-path-part" key={`${index}:${folder}`}>
        <bdi className="crew-text-path-folder" title={folder}>{folder}</bdi>
        <span className="crew-text-path-separator">/</span>
      </span>)}
    </span>}
    <span className="crew-text-path-name" dir="ltr">
      <bdi>{extension > 0 ? name.slice(0, extension) : name}</bdi>
      {extension > 0 && <span>{name.slice(extension)}</span>}
    </span>
  </div>;
}

function TextEditor({ file, updateFiles, closing, onCancelClose, onDiscard }: {
  file: OpenTextDocument; updateFiles: UpdateTextDocuments;
  closing: boolean; onCancelClose: (restoreFocus?: boolean) => void; onDiscard: () => void;
}) {
  const [openError, setOpenError] = useState('');
  const [openingInVSCode, setOpeningInVSCode] = useState(false);
  const name = textFileName(file.path);
  const dirty = file.text !== file.draft;
  const { saving, saveError } = file;

  async function openInVSCode() {
    setOpeningInVSCode(true);
    setOpenError('');
    try {
      await crewFiles.openInVSCode(file.id);
    } catch (error) {
      setOpenError(String(error));
    } finally {
      setOpeningInVSCode(false);
    }
  }

  function change(draft: string) {
    setOpenError('');
    if (closing) onCancelClose();
    updateFiles(updateTextDocument(file.id, { draft, editedAt: Date.now(), saveError: undefined }));
  }

  function saveNow() {
    if (dirty || saving) updateFiles(updateTextDocument(file.id, { editedAt: 0, saveError: undefined }));
  }

  const path = <FilePath path={file.path} name={name} />;
  const vscode = <button type="button" className="crew-icon crew-text-vscode" aria-label="Abrir no VS Code"
    title={dirty ? 'Abrir a versão salva no VS Code' : 'Abrir no VS Code'} disabled={saving || openingInVSCode}
    onClick={() => void openInVSCode()}>
    <img src={vscodeIcon} width={15} height={15} alt="" />
  </button>;

  return <div className="crew-text-form" onKeyDown={(event) => {
    if ((event.metaKey || event.ctrlKey) && !event.altKey && !event.nativeEvent.isComposing && event.key.toLowerCase() === 's') {
      event.preventDefault();
      saveNow();
    }
  }}>
    {isMarkdownFile(file.path)
      ? <CrewMarkdownEditor key={file.previewRequest} value={file.draft} onChange={change} fileName={name} label={`Editar ${name}`}
        initialMode="preview" embeddedHeader={path} embeddedActions={vscode} showTemplate={false} fill />
      : <>
        <div className="crew-text-file-bar">{path}{vscode}</div>
        <textarea className="crew-text-input" aria-label={`Editar ${name}`} value={file.draft}
          spellCheck={false} onChange={(event) => change(event.target.value)} />
      </>}
    {openError && <p className="crew-text-notice crew-error" role="alert">{openError}</p>}
    {saveError && <div className="crew-text-actions">
      <span className="crew-error" role="alert">{saveError}</span>
      <button type="button" className="crew-secondary" onClick={saveNow}>Tentar novamente</button>
    </div>}
    {closing && saveError && <div className="crew-text-actions" role="group" aria-label="Descartar alterações">
      <span>Descartar alterações?</span>
      <button type="button" className="crew-secondary" autoFocus onClick={() => onCancelClose(true)}>Cancelar</button>
      <button type="button" className="crew-primary" onClick={onDiscard}>Descartar</button>
    </div>}
    <div className="crew-text-save-status" role="status">
      {!saveError && (saving ? 'Salvando…' : dirty ? 'Alterações pendentes' : file.saved ? 'Salvo no disco' : '')}
    </div>
  </div>;
}

export default function CrewTextFiles({ files, selected, updateFiles, onSelect, onPick, onClose, loading, error }: {
  files: OpenTextDocument[]; selected?: string; updateFiles: UpdateTextDocuments;
  onSelect: (id: string | undefined) => void; onPick: () => void; onClose: () => void; loading: boolean; error: string;
}) {
  const active = files.some((file) => file.id === selected) ? selected : files.at(-1)?.id;
  const [closing, setClosing] = useState<string>();
  const activeTab = useRef<HTMLButtonElement>(null);
  const openButton = useRef<HTMLButtonElement>(null);
  const restoreTabFocus = useRef(false);
  useEffect(() => {
    activeTab.current?.parentElement?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
    if (restoreTabFocus.current) {
      restoreTabFocus.current = false;
      (activeTab.current ?? openButton.current)?.focus({ preventScroll: true });
    }
  }, [active, closing, files.length]);

  function cancelClose(restoreFocus = false) {
    restoreTabFocus.current = restoreFocus;
    setClosing(undefined);
  }

  function removeTab(id: string) {
    if (id === active) {
      const index = files.findIndex((file) => file.id === id);
      onSelect((files[index + 1] ?? files[index - 1])?.id);
    }
    cancelClose(true);
    updateFiles((current) => current.filter((file) => file.id !== id));
  }

  function requestClose(file: OpenTextDocument) {
    if (!file.saving && file.text === file.draft) {
      removeTab(file.id);
      return;
    }
    onSelect(file.id);
    setClosing(file.id);
    if (!file.saveError) updateFiles(updateTextDocument(file.id, { editedAt: 0 }));
  }

  const closeReady = files.find((file) => file.id === closing && !file.saving && file.text === file.draft)?.id;
  const closeSavedTab = useEffectEvent((id: string) => {
    if (id === closeReady) removeTab(id);
  });
  useEffect(() => {
    if (!closeReady) return;
    const frame = window.requestAnimationFrame(() => closeSavedTab(closeReady));
    return () => window.cancelAnimationFrame(frame);
  }, [closeReady]);

  return <div className="crew-text-files">
    <div className="crew-text-header">
      {files.length > 0 ? <div className="crew-text-tabs" role="group" aria-label="Arquivos abertos">
        {files.map((file) => {
          const name = textFileName(file.path);
          return <div key={file.id} className="crew-text-tab" data-active={file.id === active}>
            <button ref={file.id === active ? activeTab : undefined} className="crew-text-tab-select"
              type="button" aria-pressed={file.id === active} title={file.path} onClick={() => {
                if (file.id !== active) cancelClose();
                onSelect(file.id);
              }}>
              <DesktopIcon name={isMarkdownFile(file.path) ? 'code' : 'file'} size={14} />
              <span className="crew-text-tab-name">{name}</span>
              {(file.saving || file.text !== file.draft) && <span aria-label="Alterações não salvas">●</span>}
            </button>
            <button type="button" className="crew-text-tab-close" aria-label={`Fechar ${name}`} title={`Fechar ${name}`}
              onClick={() => requestClose(file)}>
              <DesktopIcon name="close" size={13} />
            </button>
          </div>;
        })}
      </div> : <h3>Arquivos</h3>}
      <button ref={openButton} type="button" className="crew-icon" title="Abrir arquivo" aria-label="Abrir arquivo"
        disabled={loading} onClick={onPick}><DesktopIcon name="plus" size={17} /></button>
      <button type="button" className="crew-icon" title="Fechar painel" aria-label="Fechar painel" onClick={onClose}>
        <DesktopIcon name="close" size={17} />
      </button>
    </div>
    {!files.length && !loading && <div className="crew-text-empty">
      <button type="button" className="crew-primary" onClick={onPick}>Abrir arquivo de texto</button>
    </div>}
    {files.map((file) => <div key={file.id} className="crew-text-page" hidden={file.id !== active}>
      <TextEditor file={file} updateFiles={updateFiles}
        closing={file.id === active && file.id === closing} onCancelClose={cancelClose} onDiscard={() => removeTab(file.id)} />
    </div>)}
    {loading && <p className="crew-text-notice" role="status">Abrindo arquivo…</p>}
    {error && <p className="crew-text-notice crew-error" role="alert">{error}</p>}
  </div>;
}
