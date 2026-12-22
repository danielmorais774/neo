import { isTauri } from '@tauri-apps/api/core';
import { useEffect, useId, useRef, useState } from 'react';
import type { ComponentProps, ReactNode } from 'react';
import type { AppTheme, NotchTheme } from '../themes/themeTypes';
import { APP_THEMES, NOTCH_THEMES, NOTCH_THEME_LABELS, THEME_LABELS } from '../themes/themeTypes';
import { VIEWER_SHORTCUT_HINTS } from '../lib/viewerShortcuts';
import ArgusAccountsPanel from './ArgusAccountsPanel';
import AudioDevicesPanel from './AudioDevicesPanel';
import CrewProviderSettings from './CrewProviderSettings';
import DesktopIcon from './DesktopIcon';
import HeadlessBrowserPanel from './HeadlessBrowserPanel';
import VoiceEnginesPanel from './VoiceEnginesPanel';
import WakeSettings from './WakeSettings';
import './SettingsPage.css';

const SECTIONS = {
  appearance: {
    title: 'Aparência',
    description: 'Escolha como o Neo Desktop e a ilha da notch aparecem neste dispositivo.',
    icon: 'sparkles',
  },
  audio: {
    title: 'Voz e áudio',
    description: 'Ajuste o microfone, a saída de som e a ativação por voz.',
    icon: 'tune',
  },
  browser: {
    title: 'Navegador',
    description: 'Controle como o Neo navega em segundo plano neste dispositivo.',
    icon: 'devices',
  },
  accounts: {
    title: 'Contas do Argus',
    description: 'Gerencie o acesso do Neo às contas do Google Drive conectadas neste Mac.',
    icon: 'context',
  },
  crewProviders: {
    title: 'Provedores da Oficina',
    description: 'Gerencie as CLIs, os adaptadores ACP e as contas que os bots usam neste Mac.',
    icon: 'code',
  },
  tools: {
    title: 'Ferramentas',
    description: 'Consulte as notas de trabalho e acompanhe as tarefas do Neo.',
    icon: 'folder',
  },
} satisfies Record<string, { title: string; description: string; icon: ComponentProps<typeof DesktopIcon>['name'] }>;

type Section = keyof typeof SECTIONS;
const sectionIds = Object.keys(SECTIONS) as Section[];

interface SettingsPageProps {
  theme: AppTheme;
  onThemeChange: (theme: AppTheme) => void;
  onBack: () => void;
}

export default function SettingsPage({ theme, onThemeChange, onBack }: SettingsPageProps) {
  const [section, setSection] = useState<Section>('appearance');
  const titleRef = useRef<HTMLHeadingElement>(null);
  const [notchTheme, setNotchTheme] = useState<NotchTheme | null>(null);
  const [savingNotch, setSavingNotch] = useState(false);
  const [notchError, setNotchError] = useState('');
  const current = SECTIONS[section];
  const isMacDesktop = isTauri() && navigator.userAgent.includes('Mac OS X');

  useEffect(() => {
    titleRef.current?.focus();
    let active = true;
    // A ilha roda em outro processo e lê o tema do disco.
    window.electronAPI?.getNotchTheme().then((theme) => {
      if (active) setNotchTheme(theme);
    }).catch(() => {});
    return () => { active = false; };
  }, []);

  async function changeNotchTheme(next: NotchTheme) {
    const api = window.electronAPI;
    if (!api || savingNotch) return;
    setSavingNotch(true);
    setNotchError('');
    try {
      setNotchTheme(await api.setNotchTheme(next));
    } catch (error) {
      console.error('[Neo] Falha ao trocar o tema da ilha:', error);
      setNotchError('Não foi possível trocar o tema da ilha. Tente novamente.');
    } finally {
      setSavingNotch(false);
    }
  }

  const panels: Record<Section, ReactNode> = {
    appearance: (
      <>
        <div className="settings-section">
          <div className="settings-section-title">
            <h3 id="settings-desktop-theme">Tema do aplicativo</h3>
            <p>O tema muda na hora e fica salvo neste dispositivo.</p>
          </div>
          <fieldset className="theme-options" aria-labelledby="settings-desktop-theme">
            {APP_THEMES.map((option) => (
              <ThemeOption
                key={option}
                name="desktop-theme"
                label={THEME_LABELS[option]}
                selected={theme === option}
                onSelect={() => onThemeChange(option)}
              >
                <span className={`theme-preview theme-preview-${option}`}>
                  <span className="theme-preview-window"><span /></span>
                </span>
              </ThemeOption>
            ))}
          </fieldset>
        </div>
        {notchTheme && (
          <div className="settings-section">
            <div className="settings-section-title">
              <h3 id="settings-notch-theme">Ilha da notch</h3>
              <p>Visual da ilha nativa no topo da tela.</p>
            </div>
            <fieldset className="theme-options island-options" aria-labelledby="settings-notch-theme" disabled={savingNotch}>
              {NOTCH_THEMES.map((option) => (
                <ThemeOption
                  key={option}
                  name="notch-theme"
                  label={NOTCH_THEME_LABELS[option]}
                  selected={notchTheme === option}
                  onSelect={() => void changeNotchTheme(option)}
                >
                  <span className={`theme-preview island-preview island-preview-${option}`}>
                    <span className="island-preview-pill" />
                  </span>
                </ThemeOption>
              ))}
            </fieldset>
            {notchError && <p className="settings-error" role="alert">{notchError}</p>}
          </div>
        )}
      </>
    ),
    audio: (
      <>
        <div className="settings-section">
          <div className="settings-section-title">
            <h3>Dispositivos de áudio</h3>
            <p>Microfone e alto-falante usados no Modo Live.</p>
          </div>
          <AudioDevicesPanel />
        </div>
        <WakeSettings />
        <div className="settings-section">
          <div className="settings-section-title">
            <h3>Motores de voz</h3>
            <p>Ative ou desative a transcrição e a síntese de voz na GPU do PC gamer.</p>
          </div>
          <VoiceEnginesPanel />
        </div>
      </>
    ),
    browser: (
      <div className="settings-section">
        <div className="settings-section-title">
          <h3>Navegador headless local</h3>
          <p>Roda nesta máquina, sem abrir uma janela, usando a mesma conexão que o seu navegador.</p>
        </div>
        <HeadlessBrowserPanel />
      </div>
    ),
    accounts: <ArgusAccountsPanel />,
    crewProviders: <CrewProviderSettings />,
    tools: (
      <div className="settings-section settings-actions">
        <SettingsAction
          icon="book"
          title="Abrir o caderno"
          description="Leia as notas que o Neo registra entre os turnos de uma tarefa."
          shortcut={VIEWER_SHORTCUT_HINTS.workingMemory}
          onOpen={() => window.electronAPI?.openWorkingMemoryWindow()}
        />
        <SettingsAction
          icon="code"
          title="Abrir tarefas em segundo plano"
          description="Acompanhe o andamento, veja os resultados e cancele tarefas."
          shortcut={VIEWER_SHORTCUT_HINTS.jobs}
          onOpen={() => window.electronAPI?.openJobsWindow()}
        />
      </div>
    ),
  };

  return (
    <section className="settings-page" aria-labelledby="settings-title">
      <header className="settings-page-header">
        <button type="button" className="settings-back" onClick={onBack} aria-label="Voltar à tela anterior" title="Voltar">
          <DesktopIcon name="back" size={18} />
        </button>
        <h1 id="settings-title" ref={titleRef} tabIndex={-1}>Configurações</h1>
      </header>
      <div className="settings-layout">
        <nav className="settings-nav" aria-label="Seções de configurações">
          {sectionIds.filter((id) => isMacDesktop || (id !== 'accounts' && id !== 'crewProviders')).map((id) => (
            <button
              key={id}
              type="button"
              aria-current={section === id ? 'page' : undefined}
              onClick={() => setSection(id)}
            >
              <DesktopIcon name={SECTIONS[id].icon} size={17} />
              {SECTIONS[id].title}
            </button>
          ))}
        </nav>
        <div className="settings-content" key={section}>
          <section className="settings-panel" aria-labelledby="settings-panel-title">
            <header className="settings-panel-header">
              <h2 id="settings-panel-title">{current.title}</h2>
              <p>{current.description}</p>
            </header>
            {panels[section]}
          </section>
        </div>
      </div>
    </section>
  );
}

function ThemeOption({ name, label, selected, children, onSelect }: {
  name: string;
  label: { title: string; description: string };
  selected: boolean;
  children: ReactNode;
  onSelect: () => void;
}) {
  const descriptionId = useId();
  return (
    <label className="theme-option">
      <input type="radio" name={name} checked={selected} onChange={onSelect}
        aria-label={label.title} aria-describedby={descriptionId} />
      <span className="theme-option-art" aria-hidden="true">{children}</span>
      <span className="theme-option-copy">
        <span className="theme-option-name">
          <strong>{label.title}</strong>
          {selected && <span className="theme-check"><DesktopIcon name="check" size={13} /></span>}
        </span>
        <small id={descriptionId}>{label.description}</small>
      </span>
    </label>
  );
}

function SettingsAction({ icon, title, description, shortcut, onOpen }: {
  icon: ComponentProps<typeof DesktopIcon>['name'];
  title: string;
  description: string;
  shortcut: string;
  onOpen: () => Promise<unknown> | undefined;
}) {
  return (
    <button type="button" className="settings-action" onClick={() => {
      void onOpen()?.catch((error) => console.error('[Neo] Falha ao abrir a ferramenta:', error));
    }}>
      <span className="settings-action-icon"><DesktopIcon name={icon} size={18} /></span>
      <span className="settings-action-copy">
        <strong>{title}</strong>
        <small>{description}</small>
      </span>
      <kbd>{shortcut}</kbd>
      <DesktopIcon name="chevron" size={15} />
    </button>
  );
}
