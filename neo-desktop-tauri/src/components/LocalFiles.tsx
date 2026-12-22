// Cartão de arquivo local com nome, tamanho e "Mostrar no Finder".
// O Rust confere que o arquivo existe. Um marcador explícito conserva o cartão
// de erro quando o caminho falha.
//
// Só "mostrar na pasta", sem "abrir": o caminho é escrito pelo modelo, e abrir
// com o app padrão executaria um `.command`/`.sh` que ele apontasse. Revelar no
// Finder não executa nada; abrir fica a um duplo clique, com a pessoa vendo.

import { useEffect, useState } from 'react';
import type { LocalFileInfo } from '../lib/tauriApi';
import { fileManagerName, isSandboxPath, type LocalFileRef } from '../lib/localFiles';
import './LocalFiles.css';

type LoadState =
  | { status: 'loading' }
  | { status: 'ready'; info: LocalFileInfo }
  | { status: 'error'; message: string };

function humanSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

const ICONES: Array<[RegExp, string]> = [
  [/\.(mp4|mov|mkv|webm|avi|m4v)$/i, '🎬'],
  [/\.(mp3|m4a|wav|flac|ogg|opus|aac)$/i, '🎵'],
  [/\.(png|jpe?g|gif|webp|heic|bmp|svg)$/i, '🖼'],
  [/\.(zip|rar|7z|tar|gz|xz|dmg)$/i, '🗜'],
  [/\.pdf$/i, '📕'],
];

function iconFor(name: string): string {
  return ICONES.find(([re]) => re.test(name))?.[1] ?? '📄';
}

function baseName(path: string): string {
  const parts = path.split(/[\\/]/);
  return parts[parts.length - 1] || path;
}

function useLocalFileStates(files: LocalFileRef[]): Map<string, LoadState> | undefined {
  const [entry, setEntry] = useState<{ files: LocalFileRef[]; states: Map<string, LoadState> }>();

  useEffect(() => {
    let alive = true;
    const api = window.electronAPI;
    const record = (path: string, state: LoadState) => {
      if (!alive) return;
      setEntry(current => {
        const states = new Map(current?.files === files ? current.states : undefined);
        states.set(path, state);
        return { files, states };
      });
    };
    for (const { path } of files) {
      const load = api?.statLocalFile
        ? api.statLocalFile(path)
        : Promise.reject(new Error('Este app não sabe mostrar arquivos locais (build antigo).'));
      void load.then(
        info => record(path, { status: 'ready', info }),
        (error: unknown) => record(path, {
          status: 'error',
          message: error instanceof Error ? error.message : String(error),
        }),
      );
    }
    return () => {
      alive = false;
    };
  }, [files]);

  return entry?.files === files ? entry.states : undefined;
}

function LocalFileCard({ file, state }: { file: LocalFileRef; state: LoadState }) {
  const [revealError, setRevealError] = useState<string | null>(null);
  const gerenciador = fileManagerName();

  if (state.status === 'error') {
    return (
      <div className="local-file-card local-file-error">
        <span className="local-file-icon">⚠</span>
        <div className="local-file-body">
          <span className="local-file-name">Não achei o arquivo</span>
          <span className="local-file-detail">{state.message}</span>
          <code className="local-file-path">{file.path}</code>
        </div>
      </div>
    );
  }

  const name = state.status === 'ready' ? state.info.name : baseName(file.path);
  const realPath = state.status === 'ready' ? state.info.path : file.path;

  const reveal = () => {
    setRevealError(null);
    window.electronAPI
      ?.revealInFolder?.(realPath)
      .catch((err: unknown) => setRevealError(err instanceof Error ? err.message : String(err)));
  };

  return (
    <div className="local-file-card" title={realPath}>
      <span className="local-file-icon">{iconFor(name)}</span>
      <div className="local-file-body">
        <span className="local-file-name">{file.caption || name}</span>
        <span className="local-file-detail">
          {state.status === 'ready' ? humanSize(state.info.sizeBytes) : 'conferindo…'}
          {' · '}
          <span className="local-file-dir">{realPath}</span>
        </span>
        {revealError && <span className="local-file-detail local-file-reveal-error">{revealError}</span>}
      </div>
      <button
        type="button"
        className="local-file-reveal"
        disabled={state.status !== 'ready'}
        onClick={reveal}
      >
        Mostrar no {gerenciador}
      </button>
    </div>
  );
}

function LocalFiles({ files }: { files: LocalFileRef[] }) {
  const states = useLocalFileStates(files);
  const explicitPending = files.some(file => !file.inferred && !states?.has(file.path));
  const seen = new Set<string>();
  const cards = [];
  for (const file of files) {
    const state = states?.get(file.path) ?? { status: 'loading' };
    // Aguarda os marcadores explícitos para preservar a legenda se, por exemplo,
    // um deles usar ~/ e o link citar o mesmo arquivo pelo caminho absoluto.
    if (file.inferred && (explicitPending || state.status !== 'ready' || isSandboxPath(state.info.path))) {
      continue;
    }
    if (state.status === 'ready') {
      if (seen.has(state.info.path)) continue;
      seen.add(state.info.path);
    }
    cards.push(<LocalFileCard key={file.path} file={file} state={state} />);
  }
  if (!cards.length) return null;
  return (
    <div className="local-file-list">
      {cards}
    </div>
  );
}

export default LocalFiles;
