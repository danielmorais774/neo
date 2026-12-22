import { useEffect, useState } from 'react';
import type { Ref } from 'react';
import DesktopIcon from './DesktopIcon';
import NeoMark from './NeoMark';

export type DesktopSection = 'neo' | 'rooms' | 'bots' | 'devices' | 'settings';

const entries = [
  { id: 'neo', label: 'Chat do Neo', icon: 'chat' },
  { id: 'rooms', label: 'Salas da Oficina', icon: 'rooms' },
  { id: 'bots', label: 'Bots', icon: 'bot' },
  { id: 'devices', label: 'Dispositivos', icon: 'devices' },
] as const;

export default function DesktopRail({ active, crewEnabled, coreStatus, pending, userName, settingsButtonRef, onNavigate, onProfile }: {
  active: DesktopSection; crewEnabled: boolean; coreStatus: 'checking' | 'connected' | 'disconnected';
  pending: number; userName: string;
  settingsButtonRef: Ref<HTMLButtonElement>;
  onNavigate: (section: DesktopSection) => void; onProfile: (name: string) => void;
}) {
  const [profileOpen, setProfileOpen] = useState(false);

  useEffect(() => {
    if (!profileOpen) return;
    const close = (event: KeyboardEvent) => { if (event.key === 'Escape') setProfileOpen(false); };
    document.addEventListener('keydown', close);
    return () => document.removeEventListener('keydown', close);
  }, [profileOpen]);

  const connection = { connected: 'Conectado', disconnected: 'Desconectado', checking: 'Verificando conexão' }[coreStatus];

  return <aside className="desktop-rail" aria-label="Barra lateral do Neo">
    <div className="desktop-rail-brand" title={`Neo Assistant · ${connection}`} role="img" aria-label={`Neo Assistant, ${connection}`}>
      <NeoMark size={30} />
      <span className={`desktop-rail-indicator ${coreStatus}`} />
    </div>
    <nav aria-label="Navegação principal">
      {entries.filter(({ id }) => crewEnabled || (id !== 'rooms' && id !== 'bots')).map(({ id, label, icon }) => (
        <button type="button" key={id} aria-current={active === id ? 'page' : undefined}
          title={label} aria-label={id === 'rooms' && pending ? `${label}, ${pending} pendências` : label}
          onClick={() => { setProfileOpen(false); onNavigate(id); }}>
          <DesktopIcon name={icon} />
          {id === 'rooms' && pending > 0 && <span className="desktop-rail-count">{pending > 99 ? '99+' : pending}</span>}
        </button>
      ))}
    </nav>
    <div className="desktop-rail-footer">
      <button ref={settingsButtonRef} type="button" title="Configurações" aria-label="Configurações"
        aria-current={active === 'settings' ? 'page' : undefined}
        onClick={() => { setProfileOpen(false); onNavigate('settings'); }}><DesktopIcon name="settings" /></button>
      <button type="button" title="Perfil" aria-label="Perfil" aria-expanded={profileOpen}
        onClick={() => setProfileOpen(!profileOpen)}>
        <span className="desktop-profile-icon">{userName.slice(0, 1).toLocaleUpperCase('pt-BR')}</span>
      </button>
      {profileOpen && <form className="desktop-profile" aria-label="Perfil no Desktop" onSubmit={(event) => {
        event.preventDefault();
        const value = new FormData(event.currentTarget).get('name');
        if (typeof value === 'string' && value.trim()) {
          onProfile(value.trim());
          setProfileOpen(false);
        }
      }}>
        <strong>Seu perfil</strong>
        <label>Nome neste dispositivo<input name="name" defaultValue={userName} maxLength={40} autoFocus required /></label>
        <button type="submit">Salvar</button>
      </form>}
    </div>
  </aside>;
}
