import type { ComponentProps, ReactNode } from 'react';
import DesktopIcon from './DesktopIcon';
import './CrewSettingsLink.css';

type Leading = { avatar: ReactNode; icon?: never } | { avatar?: never; icon: ComponentProps<typeof DesktopIcon>['name'] };

export default function CrewSettingsLink({ section, title, detail, icon, avatar, onClick }: Leading & {
  section: string; title: string; detail: string; onClick: () => void;
}) {
  return <button type="button" data-nav={section}
    className={icon ? 'crew-settings-link' : 'crew-settings-link crew-settings-link--identity'} onClick={onClick}>
    {icon ? <span className="crew-settings-link-icon"><DesktopIcon name={icon} size={17} /></span> : avatar}
    <span className="crew-settings-link-text"><strong>{title}</strong><small>{detail}</small></span>
    <DesktopIcon name="chevron" size={15} />
  </button>;
}
