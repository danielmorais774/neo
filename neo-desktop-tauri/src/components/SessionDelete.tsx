// Ações da conversa no histórico: botão direito num item da lista → menu →
// "Copiar ID da sessão" ou "Apagar conversa" → confirmação → DELETE no core
// (sessão + mensagens no Postgres).
//
// Menu e diálogo vão num portal no <body>: a coluna Conversas tem overflow (o
// menu seria cortado) e o App.css força `position: relative` nos filhos de .app.
// O Escape é pego na CAPTURA da janela e parado ali, senão também fecharia a
// gaveta de sessões, que escuta o Escape na própria janela.
//
// O menu e a confirmação também servem aos canais (ChannelsPanel.tsx).

import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import type { SessionWithHumanizedTime } from '../hooks/useSessionManagement';
import { copyToClipboard } from '../lib/clipboard';
import './SessionDelete.css';

const EDGE = 8;

function TrashIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <polyline points="3 6 5 6 21 6" />
      <path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6" />
      <path d="M10 11v6M14 11v6" />
      <path d="M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2" />
    </svg>
  );
}

function CopyIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <rect x="9" y="9" width="11" height="11" rx="2" />
      <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" />
    </svg>
  );
}

function CheckIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <polyline points="20 6 9 17 4 12" />
    </svg>
  );
}

type CopyState = 'idle' | 'copied' | 'error';

const COPY_LABEL: Record<CopyState, string> = {
  idle: 'Copiar ID da sessão',
  copied: 'ID copiado',
  error: 'Não foi possível copiar',
};

/** Escape na captura da janela, parado ali (ver o topo do arquivo). */
function useEscape(onEscape: () => void): void {
  const handler = useRef(onEscape);
  useLayoutEffect(() => {
    handler.current = onEscape;
  });
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return;
      event.stopPropagation();
      event.preventDefault();
      handler.current();
    };
    window.addEventListener('keydown', onKey, true);
    return () => window.removeEventListener('keydown', onKey, true);
  }, []);
}

interface DesktopContextMenuProps {
  x: number;
  y: number;
  ariaLabel: string;
  onClose: () => void;
  onEscape?: () => void;
  children: ReactNode;
}

export function DesktopContextMenu({ x, y, ariaLabel, onClose, onEscape = onClose, children }: DesktopContextMenuProps) {
  const ref = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState({ left: x, top: y });

  // Perto da borda direita/de baixo o menu abre para o outro lado.
  useLayoutEffect(() => {
    const box = ref.current?.getBoundingClientRect();
    if (!box) return;
    setPos({
      left: Math.max(EDGE, Math.min(x, window.innerWidth - box.width - EDGE)),
      top: Math.max(EDGE, Math.min(y, window.innerHeight - box.height - EDGE)),
    });
  }, [x, y]);

  useEscape(onEscape);

  useEffect(() => {
    ref.current?.querySelector('button')?.focus();
    // Clique (esquerdo ou direito) fora fecha. Um botão direito em OUTRO item
    // fecha este e o handler do item abre o novo no mesmo lote do React.
    const outside = (event: Event) => {
      if (ref.current?.contains(event.target as Node)) return;
      onClose();
    };
    window.addEventListener('mousedown', outside, true);
    window.addEventListener('contextmenu', outside, true);
    window.addEventListener('blur', onClose);
    window.addEventListener('resize', onClose);
    document.addEventListener('scroll', onClose, true);
    return () => {
      window.removeEventListener('mousedown', outside, true);
      window.removeEventListener('contextmenu', outside, true);
      window.removeEventListener('blur', onClose);
      window.removeEventListener('resize', onClose);
      document.removeEventListener('scroll', onClose, true);
    };
  }, [onClose]);

  return createPortal(
    <div
      ref={ref}
      className="session-menu"
      role="menu"
      aria-label={ariaLabel}
      style={pos}
      onContextMenu={(event) => event.preventDefault()}
    >
      {children}
    </div>,
    document.body,
  );
}

interface SessionContextMenuProps {
  x: number;
  y: number;
  onDelete: () => void;
  onClose: () => void;
  /** Com ele, o menu ganha "Renomear" acima do apagar. */
  onRename?: () => void;
  /** Com ele, o menu ganha "Copiar ID da sessão" no topo (canais não têm ID). */
  sessionId?: string;
  deleteLabel?: string;
  ariaLabel?: string;
}

export function SessionContextMenu({
  x,
  y,
  onDelete,
  onClose,
  onRename,
  sessionId,
  deleteLabel = 'Apagar conversa',
  ariaLabel = 'Ações da conversa',
}: SessionContextMenuProps) {
  const [copyState, setCopyState] = useState<CopyState>('idle');
  const closeTimer = useRef<number | null>(null);

  useEffect(() => () => {
    if (closeTimer.current !== null) window.clearTimeout(closeTimer.current);
  }, []);

  const handleCopyId = async () => {
    if (!sessionId) return;
    const ok = await copyToClipboard(sessionId);
    setCopyState(ok ? 'copied' : 'error');
    // O rótulo troca por um instante e o menu fecha sozinho depois do feedback.
    closeTimer.current = window.setTimeout(onClose, ok ? 1100 : 2200);
  };

  return (
    <DesktopContextMenu x={x} y={y} ariaLabel={ariaLabel} onClose={onClose}>
      {sessionId ? (
        <button
          type="button"
          role="menuitem"
          className={`session-menu-item${copyState === 'copied' ? ' session-menu-copied' : ''}${copyState === 'error' ? ' session-menu-danger' : ''}`}
          onClick={() => void handleCopyId()}
          title={sessionId}
        >
          {copyState === 'copied' ? <CheckIcon /> : <CopyIcon />}
          {COPY_LABEL[copyState]}
        </button>
      ) : null}
      {onRename ? (
        <button type="button" role="menuitem" className="session-menu-item" onClick={onRename}>
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M12 20h9 M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z" />
          </svg>
          Renomear
        </button>
      ) : null}
      <button type="button" role="menuitem" className="session-menu-item session-menu-danger" onClick={onDelete}>
        <TrashIcon />
        {deleteLabel}
      </button>
    </DesktopContextMenu>
  );
}

interface DeleteDialogProps {
  heading: string;
  name: string;
  children: ReactNode;
  /** Apaga; um erro (a frase do core) fica no diálogo. */
  onConfirm: () => Promise<void>;
  onCancel: () => void;
  confirmLabel?: string;
  busyLabel?: string;
}

export function DeleteDialog({
  heading,
  name,
  children,
  onConfirm,
  onCancel,
  confirmLabel = 'Apagar',
  busyLabel = 'Apagando…',
}: DeleteDialogProps) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const cancelRef = useRef<HTMLButtonElement>(null);

  // Foco no Cancelar: um Enter distraído não apaga nada.
  useEffect(() => {
    cancelRef.current?.focus();
  }, []);

  useEscape(() => {
    if (!busy) onCancel();
  });

  const confirm = async () => {
    setBusy(true);
    setError(null);
    try {
      await onConfirm();
    } catch (err) {
      // O core manda a frase pronta (ex.: o 409 de tarefa em andamento).
      setError(err instanceof Error ? err.message : String(err));
      setBusy(false);
    }
  };

  return createPortal(
    <div
      className="session-dialog-overlay"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget && !busy) onCancel();
      }}
    >
      <div
        className="session-dialog"
        role="alertdialog"
        aria-modal="true"
        aria-labelledby="session-dialog-heading"
        aria-describedby="session-dialog-body"
      >
        <h3 id="session-dialog-heading">{heading}</h3>
        <p className="session-dialog-name" title={name}>{name}</p>
        <div id="session-dialog-body" className="session-dialog-body">
          {children}
        </div>
        {error && (
          <p className="session-dialog-error" role="alert">
            {error}
          </p>
        )}
        <div className="session-dialog-actions">
          <button ref={cancelRef} type="button" className="session-dialog-cancel" onClick={onCancel} disabled={busy}>
            Cancelar
          </button>
          <button type="button" className="session-dialog-delete" onClick={() => void confirm()} disabled={busy}>
            <TrashIcon />
            {busy ? busyLabel : confirmLabel}
          </button>
        </div>
      </div>
    </div>,
    document.body,
  );
}

interface DeleteSessionDialogProps {
  session: SessionWithHumanizedTime;
  isCurrent: boolean;
  onCancel: () => void;
  onDeleted: (sessionId: string) => void;
}

export function DeleteSessionDialog({ session, isCurrent, onCancel, onDeleted }: DeleteSessionDialogProps) {
  const count = session.message_count;

  return (
    <DeleteDialog
      heading="Apagar conversa?"
      name={session.title || 'Conversa sem título'}
      onCancel={onCancel}
      onConfirm={async () => {
        const api = window.electronAPI;
        if (!api?.deleteSession) throw new Error('Sem a ponte do app (rodando fora do Tauri?)');
        await api.deleteSession(session.session_id);
        onDeleted(session.session_id);
      }}
    >
      <p>
        {count === 1 ? 'A mensagem desta conversa será apagada' : `As ${count} mensagens desta conversa serão apagadas`}
        {' '}do Neo. Não dá para desfazer.
      </p>
      {isCurrent && <p>É a conversa aberta agora: o chat passa para uma conversa nova.</p>}
    </DeleteDialog>
  );
}
