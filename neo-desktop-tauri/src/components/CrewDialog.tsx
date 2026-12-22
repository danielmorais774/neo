import { useEffect, useId, useRef, type ReactNode } from 'react';
import DesktopIcon from './DesktopIcon';
import CrewIconButton from './CrewIconButton';

export function CrewDialogActions({ children }: { children: ReactNode }) {
  return <div className="crew-modal-actions">{children}</div>;
}

export default function CrewDialog({ title, description, icon, children, busy, onClose, className }: {
  title: string; description?: string; icon: Parameters<typeof DesktopIcon>[0]['name'];
  children: ReactNode; busy?: boolean; onClose: () => void; className?: string;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const id = useId();

  useEffect(() => {
    const element = dialog.current;
    const opener = document.activeElement;
    // React tenta o autoFocus na montagem, enquanto o dialog ainda está fechado.
    element?.querySelector('[data-crew-autofocus]:not(:disabled)')?.setAttribute('autofocus', '');
    element?.showModal();
    return () => {
      element?.close();
      if (opener instanceof HTMLElement && opener.isConnected) opener.focus();
    };
  }, []);

  function dismiss() {
    if (!busy) onClose();
  }

  return <dialog ref={dialog} className={className ? `crew-modal ${className}` : 'crew-modal'} aria-labelledby={id}
    aria-describedby={description ? `${id}-description` : undefined}
    onKeyDown={(event) => { if (event.key === 'Escape') event.stopPropagation(); }}
    onCancel={(event) => { event.preventDefault(); dismiss(); }}
    onClick={(event) => { if (event.currentTarget === event.target) dismiss(); }}>
    <div className="crew-modal-inner">
      <div className="crew-modal-header">
        <span className="crew-modal-symbol"><DesktopIcon name={icon} /></span>
        <CrewIconButton icon="close" label="Fechar" size={17} disabled={busy} onClick={dismiss} />
        <div><h3 id={id}>{title}</h3>{description && <p id={`${id}-description`}>{description}</p>}</div>
      </div>
      {children}
    </div>
  </dialog>;
}
