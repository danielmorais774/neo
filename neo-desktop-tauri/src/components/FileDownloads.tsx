import { useState } from 'react';
import type { GeneratedFile } from '../types/message';
import './MessageBubble.css';

function humanFileSize(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

/**
 * Botão de baixar arquivo que o Neo entregou, fora do balão do chat: os blocos dos
 * canais (repasse da tarefa à parte, docs/bots-sessao-filha-plan.md). Mesmo
 * download e mesma aparência do `MessageBubble` (comando `download_generated_file`).
 */
export default function FileDownloads({ files }: { files?: GeneratedFile[] | null }) {
  const [baixando, setBaixando] = useState<string | null>(null);
  const lista = (files || []).filter((f) => f && f.id);
  if (!lista.length) return null;

  const baixar = async (f: GeneratedFile) => {
    setBaixando(f.id);
    try {
      await window.electronAPI?.downloadGeneratedFile(f.id, f.name);
    } catch (err) {
      // "cancelled" = ele fechou o "Salvar como" sem escolher: não é erro.
      if (err !== 'cancelled') console.error('[FileDownloads] download falhou:', err);
    } finally {
      setBaixando(null);
    }
  };

  return (
    <div className="message-file-list">
      {lista.map((f) => (
        <button
          key={f.id}
          type="button"
          className="message-file-download"
          title={`Baixar ${f.name}`}
          disabled={baixando === f.id}
          onClick={() => void baixar(f)}
        >
          {baixando === f.id ? '⏳' : '⬇'} {f.name}
          <span className="message-file-download-size">{humanFileSize(Number(f.sizeBytes || 0))}</span>
        </button>
      ))}
    </div>
  );
}
