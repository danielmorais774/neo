import DesktopIcon from './DesktopIcon';
import './CrewSettingsLink.css';

export default function CrewSettingsSaveState({ saving, saved, warning }: {
  saving: boolean; saved: boolean; warning: boolean;
}) {
  const [label, tone] = warning ? ['Não salvo', 'warning']
    : saving ? ['Salvando…', 'busy'] : saved ? ['Salvo', 'done'] : ['', ''];
  return <span className={`crew-settings-save-state${tone ? ` crew-settings-save-state--${tone}` : ''}`} role="status" aria-live="polite">
    {tone === 'done' && <DesktopIcon name="check" size={13} />}{label}
  </span>;
}
