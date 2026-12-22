import { useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import { readPaneSize, storePaneSize } from '../lib/chatPrefs';
import ResizeHandle from './ResizeHandle';

const MIN_PANEL_WIDTH = 260;
const MAX_PANEL_WIDTH = 700;
const MIN_CHAT_WIDTH = 320;

const LABELS = {
  files: 'Arquivos da sala',
  settings: 'Configurações da sala',
  stages: 'Detalhes do trabalho',
  zion: 'Visão do Zion',
};

export type RoomPanel = keyof typeof LABELS;

export default function CrewRoomPanel({ id, side, children }: {
  id: string; side?: RoomPanel; children: ReactNode;
}) {
  const panel = useRef<HTMLElement>(null);
  const [layoutWidth, setLayoutWidth] = useState(0);
  const [requestedWidth, setRequestedWidth] = useState(() => readPaneSize('crewRoomPanel'));

  useLayoutEffect(() => {
    const layout = panel.current?.parentElement;
    if (!layout) return;
    const measure = () => setLayoutWidth(layout.clientWidth);
    const observer = new ResizeObserver(measure);
    observer.observe(layout);
    measure();
    return () => observer.disconnect();
  }, []);

  const overChat = layoutWidth < MIN_PANEL_WIDTH + MIN_CHAT_WIDTH;
  const available = overChat ? layoutWidth : layoutWidth - MIN_CHAT_WIDTH;
  const max = Math.min(available, MAX_PANEL_WIDTH);
  const min = Math.min(MIN_PANEL_WIDTH, max);
  const defaultWidth = overChat ? 380 : Math.max(300, Math.round(layoutWidth * 0.32));
  const width = Math.min(max, Math.max(min, requestedWidth ?? defaultWidth));

  function commitWidth(next: number | null) {
    setRequestedWidth(next);
    storePaneSize('crewRoomPanel', next);
  }

  return <aside ref={panel} className="crew-room-panel" id={id} hidden={!side}
    style={layoutWidth ? { width } : undefined} data-overlay={overChat} aria-label={side && LABELS[side]}>
    {side && max > min && <ResizeHandle axis="col" direction={-1} value={width} min={min} max={max}
      onChange={setRequestedWidth} onCommit={commitWidth} onReset={() => commitWidth(null)}
      label="Largura do painel lateral" className="resize-bar-right crew-room-panel-resize" />}
    {children}
  </aside>;
}
