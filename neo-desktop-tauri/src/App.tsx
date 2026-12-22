import { useCallback, useEffect, useRef, useState } from 'react';
import { applySaved } from './lib/headlessLimits';
import { ChatPage, QuickHelpPage } from './pages';
import { WindowService } from './lib';
import type { WindowResizeDirection } from './lib';
import { DevicesTab } from './components/DevicesTab';
import SettingsPage from './components/SettingsPage';
import SessionsSidebar from './components/SessionsSidebar';
import ConversationsPanel from './components/ConversationsPanel';
import ChannelsPanel from './components/ChannelsPanel';
import ChannelView from './components/ChannelView';
import { closeChannel, openChannel, useOpenChannel } from './lib/channels';
import { onExternalInputArrived } from './lib/externalInput';
import { useLiveActive } from './lib/liveStatus';
import AgentActivityPanel from './components/AgentActivityPanel';
import ConversationHeader from './components/ConversationHeader';
import JobsColumn from './components/JobsColumn';
import CrewDesk from './components/CrewDesk';
import CrewTextAutosaves from './components/CrewTextAutosaves';
import DesktopRail, { type DesktopSection } from './components/DesktopRail';
import { crew } from './lib/crew';
import type { OpenTextDocument, UpdateRoomTextDocuments } from './lib/crewFiles';
import { useCrewInbox } from './hooks/useCrewInbox';
import { ColumnSplit, SideColumn } from './components/ChatColumns';
import { useWideLayout } from './hooks/useWideLayout';
import { readColumnOpen, storeColumnOpen } from './lib/chatPrefs';
import { useTheme } from './themes/useTheme';
import './App.css';

const _urlMode = new URLSearchParams(window.location.search).get('mode');

const RESIZE_HANDLES: { direction: WindowResizeDirection; className: string; label: string }[] = [
  { direction: 'North', className: 'resize-handle-n', label: 'Redimensionar pelo topo' },
  { direction: 'South', className: 'resize-handle-s', label: 'Redimensionar pela base' },
  { direction: 'West', className: 'resize-handle-w', label: 'Redimensionar pela esquerda' },
  { direction: 'East', className: 'resize-handle-e', label: 'Redimensionar pela direita' },
  { direction: 'NorthWest', className: 'resize-handle-nw', label: 'Redimensionar pelo canto superior esquerdo' },
  { direction: 'NorthEast', className: 'resize-handle-ne', label: 'Redimensionar pelo canto superior direito' },
  { direction: 'SouthWest', className: 'resize-handle-sw', label: 'Redimensionar pelo canto inferior esquerdo' },
  { direction: 'SouthEast', className: 'resize-handle-se', label: 'Redimensionar pelo canto inferior direito' },
];

function App() {
  const [coreStatus, setCoreStatus] = useState<'checking' | 'connected' | 'disconnected'>('checking');
  const [activeTab, setActiveTab] = useState<'chat' | 'devices'>('chat');
  const [settingsOpen, setSettingsOpen] = useState(false);
  const settingsButtonRef = useRef<HTMLButtonElement>(null);
  const [sessionsOpen, setSessionsOpen] = useState(false);
  const { theme, setTheme } = useTheme();
  const [crewEnabled, setCrewEnabled] = useState(false);
  const [roomFiles, setRoomFiles] = useState<Record<string, OpenTextDocument[]>>({});
  const updateRoomFiles = useCallback<UpdateRoomTextDocuments>((room, update) => {
    setRoomFiles((current) => ({ ...current, [room]: update(current[room] ?? []) }));
  }, []);
  const crewInbox = useCrewInbox(crewEnabled);
  const [area, setArea] = useState<'neo' | 'rooms' | 'bots'>(() => {
    const saved = localStorage.getItem('neo-area');
    return saved === 'crew' || saved === 'rooms' ? 'rooms' : saved === 'bots' ? 'bots' : 'neo';
  });
  const [userName, setUserName] = useState(() => localStorage.getItem('neo-desktop-display-name') || 'Você');
  const navigate = useCallback((section: DesktopSection) => {
    setSessionsOpen(false);
    setSettingsOpen(section === 'settings');
    if (section === 'settings') return;
    setActiveTab(section === 'devices' ? 'devices' : 'chat');
    if (section !== 'devices') {
      setArea(section);
      localStorage.setItem('neo-area', section);
    }
  }, []);

  useEffect(() => {
    if (_urlMode === 'quick-help' || coreStatus !== 'connected') return;
    let active = true;
    async function readStatus() {
      try {
        const status = await crew.status();
        if (active) setCrewEnabled(status.enabled);
      } catch {
        // Preserva a seleção durante interrupções do Core.
      }
    }
    void readStatus();
    const timer = window.setInterval(readStatus, 8000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [coreStatus]);
  // Canal aberto no centro (neo-core/docs/canais-plan.md §9): o ChatPage continua
  // montado por baixo, escondido, para não perder o turno da conversa.
  const channelOpen = useOpenChannel();
  // O overlay do Live mora no ChatPage: com o Live aberto, o chat volta à frente
  // (o canal reaparece quando o Live termina).
  const liveActive = useLiveActive();
  // A palavra de despertar também pode abrir o Live enquanto os ajustes estão visíveis.
  const [previousLiveActive, setPreviousLiveActive] = useState(liveActive);
  if (previousLiveActive !== liveActive) {
    setPreviousLiveActive(liveActive);
    if (liveActive) setSettingsOpen(false);
  }
  const showChannel = channelOpen && !liveActive ? channelOpen : null;
  const showCrew = activeTab === 'chat' && crewEnabled && area !== 'neo' && !liveActive;

  // "Abrir no canal" no popup de um aviso do Neo (o Rust já trouxe a janela).
  useEffect(() => {
    const off = window.electronAPI?.onNotificationAction?.((event) => {
      if (event.action_type !== 'open_channel') return;
      const payload = (event.action_payload || {}) as { channel?: string; session_id?: string };
      if (!payload.channel) return;
      navigate('neo');
      openChannel(String(payload.channel), payload.session_id ? String(payload.session_id) : null);
    });
    return () => off?.();
  }, [navigate]);

  // Entrada externa (POST /v1/input, src-tauri/src/entrada.rs): a mensagem entra
  // numa CONVERSA, então o chat vem para a frente — da aba Dispositivos ou de um
  // canal aberto. O ChatPage (que só existe na aba Chat) drena a fila ao montar.
  useEffect(
    () =>
      onExternalInputArrived(() => {
        navigate('neo');
        closeChannel();
      }),
    [navigate]
  );

  // Chat em três colunas (neo-core/docs/desktop-chat-tres-colunas-plan.md): só na
  // aba Chat e só com a janela larga. Abaixo de 960 px a tela é a de sempre.
  const layout = useWideLayout();
  const [leftOpen, setLeftOpen] = useState(() => readColumnOpen('left'));
  const [rightOpen, setRightOpen] = useState(() => readColumnOpen('right'));
  // Na janela média a direita abre POR CIMA do chat e não fica salva: ao mudar de
  // largura ela fecha (ajuste no render, sem efeito — padrão do React).
  const [rightDrawer, setRightDrawer] = useState(false);
  const [drawerLayout, setDrawerLayout] = useState(layout);
  if (drawerLayout !== layout) {
    setDrawerLayout(layout);
    setRightDrawer(false);
  }
  const columns = activeTab === 'chat' && layout !== 'compact';
  const showLeft = columns && leftOpen;
  const showRight = columns && (layout === 'wide' ? rightOpen : rightDrawer);

  const toggleLeft = () => {
    setLeftOpen(!leftOpen);
    storeColumnOpen('left', !leftOpen);
  };
  const setRight = (open: boolean) => {
    if (layout === 'wide') {
      setRightOpen(open);
      storeColumnOpen('right', open);
    } else {
      setRightDrawer(open);
    }
  };

  useEffect(() => {
    if (!rightDrawer) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setRightDrawer(false);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [rightDrawer]);

  const handleWindowDragStart = (event: React.MouseEvent<HTMLElement>) => {
    if (event.button !== 0) return;
    event.preventDefault();
    if (event.detail === 2) {
      void WindowService.toggleMaximize();
      return;
    }
    if (event.detail === 1) {
      void WindowService.startDragging();
    }
  };

  const handleTitlebarDoubleClick = (event: React.MouseEvent<HTMLElement>) => {
    if (event.button !== 0) return;
    event.preventDefault();
    void WindowService.toggleMaximize();
  };

  const handleResizeStart = (direction: WindowResizeDirection) => (event: React.MouseEvent<HTMLDivElement>) => {
    if (event.button !== 0) return;
    event.preventDefault();
    event.stopPropagation();
    WindowService.startResizeDragging(direction);
  };

  console.log('[Neo] App rendering, mode:', _urlMode);

  useEffect(() => {
    console.log('[Neo] App mounted');

    // Tetos do navegador headless: o Rust não persiste, então o que o usuário
    // escolheu na Config é reaplicado aqui, uma vez, no boot.
    void applySaved();

    if (_urlMode === 'quick-help') return;

    let cancelled = false;
    let checking = false;
    const checkCoreStatus = async () => {
      if (checking) return;
      checking = true;
      try {
        const result = await window.electronAPI?.getNeoCoreStatus?.();
        if (!cancelled) setCoreStatus(result?.connected ? 'connected' : 'disconnected');
      } catch {
        if (!cancelled) setCoreStatus('disconnected');
      } finally {
        checking = false;
      }
    };

    void checkCoreStatus();
    const interval = window.setInterval(checkCoreStatus, 8000);
    window.addEventListener('focus', checkCoreStatus);
    window.addEventListener('offline', checkCoreStatus);
    window.addEventListener('online', checkCoreStatus);

    return () => {
      cancelled = true;
      window.clearInterval(interval);
      window.removeEventListener('focus', checkCoreStatus);
      window.removeEventListener('offline', checkCoreStatus);
      window.removeEventListener('online', checkCoreStatus);
    };
  }, []);

  useEffect(() => {
    window.electronAPI?.setNotificationContext(activeTab).catch((err) => {
      console.warn('[Neo] Failed to sync notification context:', err);
    });
  }, [activeTab]);

  if (_urlMode === 'quick-help') return <QuickHelpPage />;

  return (
    <div className="app">
      {/* Floating orbs for glassmorphism background */}
      <div className="bg-orbs">
        <div className="orb orb-1"></div>
        <div className="orb orb-2"></div>
        <div className="orb orb-3"></div>
        <div className="orb orb-4"></div>
        <div className="orb orb-5"></div>
      </div>

      {RESIZE_HANDLES.map((handle) => (
        <div
          key={handle.direction}
          className={`resize-handle ${handle.className}`}
          role="presentation"
          aria-label={handle.label}
          onMouseDown={handleResizeStart(handle.direction)}
        />
      ))}

      <div
        className="window-titlebar"
        onMouseDown={handleWindowDragStart}
        onDoubleClick={handleTitlebarDoubleClick}
      >
        <div
          className="window-controls"
          aria-label="Controles da janela"
          onMouseDown={(event) => event.stopPropagation()}
          onDoubleClick={(event) => event.stopPropagation()}
        >
          <button
            type="button"
            className="window-control window-control-close"
            onClick={() => WindowService.close()}
            aria-label="Fechar"
          />
          <button
            type="button"
            className="window-control window-control-minimize"
            onClick={() => WindowService.minimize()}
            aria-label="Minimizar"
          />
          <button
            type="button"
            className="window-control window-control-maximize"
            onClick={() => WindowService.toggleMaximize()}
            aria-label="Maximizar ou restaurar"
          />
        </div>
        <div className="window-title">Neo Assistant</div>
        {!settingsOpen && activeTab === 'chat' && !showCrew && (
          <div
            className="titlebar-buttons"
            onMouseDown={(event) => event.stopPropagation()}
            onDoubleClick={(event) => event.stopPropagation()}
          >
            {/* Com a coluna de conversas na tela, "Novo chat" e a lista estão nela. */}
            {!showLeft && (
              <button
                className="btn-new-chat-header"
                onClick={() => window.dispatchEvent(new CustomEvent('neo-new-chat'))}
                title="Novo chat"
              >
                <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round">
                  <line x1="12" y1="5" x2="12" y2="19" /><line x1="5" y1="12" x2="19" y2="12" />
                </svg>
                Novo chat
              </button>
            )}
            {!showLeft && (
              <button
                className="btn-sessions-header"
                title="Sessões anteriores"
                onClick={() => setSessionsOpen(!sessionsOpen)}
              >
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M3 12a9 9 0 1 0 3-6.7L3 8" />
                  <polyline points="3 3 3 8 8 8" />
                  <polyline points="12 7 12 12 15.5 14" />
                </svg>
              </button>
            )}
            {columns && (
              <>
                <button
                  type="button"
                  className={`btn-column-toggle${showLeft ? ' active' : ''}`}
                  onClick={toggleLeft}
                  aria-pressed={showLeft}
                  aria-label={showLeft ? 'Esconder conversas' : 'Mostrar conversas'}
                  title={showLeft ? 'Esconder conversas' : 'Mostrar conversas'}
                >
                  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                    <rect x="3" y="3" width="18" height="18" rx="2" />
                    <line x1="9" y1="3" x2="9" y2="21" />
                  </svg>
                </button>
                <button
                  type="button"
                  className={`btn-column-toggle${showRight ? ' active' : ''}`}
                  onClick={() => setRight(!showRight)}
                  aria-pressed={showRight}
                  aria-label={showRight ? 'Esconder segundo plano' : 'Mostrar segundo plano'}
                  title={showRight ? 'Esconder segundo plano' : 'Mostrar segundo plano'}
                >
                  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                    <rect x="3" y="3" width="18" height="18" rx="2" />
                    <line x1="15" y1="3" x2="15" y2="21" />
                  </svg>
                </button>
              </>
            )}
          </div>
        )}
      </div>

      <div className="desktop-shell">
        <DesktopRail
          active={settingsOpen ? 'settings' : activeTab === 'devices' ? 'devices' : showCrew ? area : 'neo'}
          crewEnabled={crewEnabled} coreStatus={coreStatus} pending={crewInbox.length} userName={userName}
          settingsButtonRef={settingsButtonRef} onNavigate={navigate} onProfile={(name) => {
            setUserName(name);
            localStorage.setItem('neo-desktop-display-name', name);
          }}
        />
        {settingsOpen && (
          <SettingsPage
            theme={theme}
            onThemeChange={setTheme}
            onBack={() => {
              setSettingsOpen(false);
              settingsButtonRef.current?.focus();
            }}
          />
        )}
        {/* Mantém a conversa e o trabalho da Oficina montados ao abrir ajustes. */}
        <div className="desktop-workspace" hidden={settingsOpen}>
          <CrewTextAutosaves rooms={roomFiles} updateRoom={updateRoomFiles} />
          {showCrew && <CrewDesk key={area} view={area === 'bots' ? 'bots' : 'rooms'} inbox={crewInbox} userName={userName}
            roomFiles={roomFiles} updateRoomFiles={updateRoomFiles} />}
          <div hidden={showCrew} className={`app-content${columns ? ` app-content--cols layout-${layout}` : ''}`}>
            {activeTab === 'chat' ? (
              <>
                {showLeft ? (
                  <SideColumn
                    side="left"
                    defaultWidth={layout === 'wide' ? 300 : 280}
                    ariaLabel="Conversas e agentes da sessão"
                  >
                    <ColumnSplit
                      top={
                        <div className="left-top-stack">
                          <ChannelsPanel />
                          <ConversationsPanel />
                        </div>
                      }
                      bottom={<AgentActivityPanel />}
                    />
                  </SideColumn>
                ) : null}
                <div className={`chat-center${columns ? ' chat-center--cols' : ''}`}>
                  {showChannel ? <ChannelView key={showChannel.slug} open={showChannel} crewItems={showChannel.slug === "geral" ? crewInbox : []} /> : null}
                  <div className="chat-center-chat" hidden={!!showChannel}>
                    {columns ? <ConversationHeader onShowJobs={() => setRight(true)} /> : null}
                    <ChatPage />
                  </div>
                </div>
                {showRight ? (
                  <SideColumn
                    side="right"
                    defaultWidth={layout === 'wide' ? 340 : 320}
                    ariaLabel="Tarefas em segundo plano"
                    className={layout === 'medium' ? 'side-drawer' : undefined}
                  >
                    <JobsColumn onClose={layout === 'medium' ? () => setRightDrawer(false) : undefined} />
                  </SideColumn>
                ) : null}
              </>
            ) : (
              <DevicesTab />
            )}
          </div>

        </div>
      </div>

      <div role="status">
        {coreStatus === 'disconnected' && (
          <p className="core-offline-banner">
            <span className="core-offline-dot" aria-hidden="true" />
            Sem conexão com o servidor. Tentando reconectar…
          </p>
        )}
      </div>

      <SessionsSidebar
        open={sessionsOpen}
        onClose={() => setSessionsOpen(false)}
        onSelectSession={(sessionId) => {
          setSessionsOpen(false);
          window.dispatchEvent(new CustomEvent('neo-load-session', { detail: { sessionId } }));
        }}
      />
    </div>
  );
}

export default App;
