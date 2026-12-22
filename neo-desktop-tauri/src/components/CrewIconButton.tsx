import { useEffect, useState, type ComponentProps, type ComponentPropsWithRef } from 'react';
import { copyToClipboard } from '../lib/clipboard';
import DesktopIcon from './DesktopIcon';

export default function CrewIconButton({ icon, label, size = 16, className = '', ...props }:
  Omit<ComponentPropsWithRef<'button'>, 'children' | 'aria-label'> & {
    icon: ComponentProps<typeof DesktopIcon>['name'];
    label: string;
    size?: number;
  }) {
  return <button type="button" {...props} className={`crew-icon crew-tooltip ${className}`} aria-label={label} data-tooltip={label}>
    <DesktopIcon name={icon} size={size} />
  </button>;
}

export function CrewCopyButton({ text }: { text: string }) {
  const [status, setStatus] = useState('');

  useEffect(() => {
    if (!status) return;
    const timer = window.setTimeout(() => setStatus(''), 2200);
    return () => window.clearTimeout(timer);
  }, [status]);

  return <>
    <CrewIconButton icon={status === 'Mensagem copiada' ? 'check' : 'copy'} label="Copiar" onClick={async (event) => {
      const button = event.currentTarget;
      const copied = await copyToClipboard(text);
      setStatus(copied ? 'Mensagem copiada' : 'Não foi possível copiar a mensagem.');
      if (button.isConnected && document.activeElement === document.body) button.focus();
    }} />
    <span className="crew-copy-status" role="status">{status}</span>
  </>;
}
