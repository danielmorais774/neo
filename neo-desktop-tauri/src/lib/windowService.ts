import { PhysicalPosition, PhysicalSize } from '@tauri-apps/api/dpi';
import {
  availableMonitors,
  currentMonitor,
  getCurrentWindow,
  primaryMonitor,
  type Monitor,
  type Window,
} from '@tauri-apps/api/window';

type Bounds = { x: number; y: number; w: number; h: number };
type StoredBounds = Bounds & { scale?: number };

let restoreBounds: StoredBounds | null = null;
// A janela abre preenchendo a área útil do monitor (src-tauri/src/lib.rs).
// Guardar esse estado explícito permite redimensionar automaticamente quando o
// monitor muda (ex.: desconectar cabo HDMI do QHD e ficar só no MacBook Air),
// em vez de depender só de `fillsArea` contra o monitor novo — que daria falso
// porque a janela ainda estaria com o tamanho do monitor antigo.
let maximized = true;
let userInteractionPending = false;
let maximizeAnimating = false;
let syncingMonitor = false;
let lastToggleAt = 0;

const MAXIMIZE_ANIMATION_MS = 160;
const TOGGLE_DEBOUNCE_MS = 250;

// Tamanhos em pixels lógicos. Abaixo do "pequeno demais" a restauração usa o padrão.
const DEFAULT_RESTORE = { w: 1000, h: 720 };
const TOO_SMALL = { w: 700, h: 600 };

function workAreaBounds(monitor: Monitor): Bounds {
  const area = monitor.workArea;
  return {
    x: area.position.x,
    y: area.position.y,
    w: area.size.width,
    h: area.size.height,
  };
}

function defaultRestore(area: Bounds, scale: number): Bounds {
  const w = Math.min(Math.round(DEFAULT_RESTORE.w * scale), area.w);
  const h = Math.min(Math.round(DEFAULT_RESTORE.h * scale), area.h);
  return centeredIn(area, w, h);
}

function isTooSmall(b: Bounds, scale: number): boolean {
  return b.w < TOO_SMALL.w * scale || b.h < TOO_SMALL.h * scale;
}

function centeredIn(area: Bounds, w: number, h: number): Bounds {
  return {
    x: area.x + Math.round((area.w - w) / 2),
    y: area.y + Math.round((area.h - h) / 2),
    w,
    h,
  };
}

function clamp(value: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, value));
}

function clampToArea(b: Bounds, area: Bounds): Bounds {
  const w = Math.min(b.w, area.w);
  const h = Math.min(b.h, area.h);
  const x = clamp(b.x, area.x, area.x + area.w - w);
  const y = clamp(b.y, area.y, area.y + area.h - h);
  return { x, y, w, h };
}

function fitsInsideArea(b: Bounds, area: Bounds, tol = 8): boolean {
  return (
    b.w <= area.w + tol &&
    b.h <= area.h + tol &&
    b.x >= area.x - tol &&
    b.y >= area.y - tol &&
    b.x + b.w <= area.x + area.w + tol &&
    b.y + b.h <= area.y + area.h + tol
  );
}

function adaptSavedBounds(saved: StoredBounds, area: Bounds, scale: number): Bounds {
  const ratio = saved.scale && saved.scale > 0 ? scale / saved.scale : 1;
  if (Math.abs(ratio - 1) > 0.05) {
    const w = Math.min(Math.round(saved.w * ratio), area.w);
    const h = Math.min(Math.round(saved.h * ratio), area.h);
    return centeredIn(area, w, h);
  }
  return clampToArea(saved, area);
}

const STORE_KEY = 'neo.window.restoreBounds';

function loadStoredBounds(): StoredBounds | null {
  try {
    const raw = localStorage.getItem(STORE_KEY);
    if (!raw) return null;
    const b = JSON.parse(raw) as StoredBounds;
    if (![b.x, b.y, b.w, b.h].every((n) => Number.isFinite(n))) return null;
    return {
      x: b.x,
      y: b.y,
      w: b.w,
      h: b.h,
      scale: Number.isFinite(b.scale) ? b.scale : undefined,
    };
  } catch {
    return null;
  }
}

function storeBounds(b: StoredBounds): void {
  try {
    localStorage.setItem(STORE_KEY, JSON.stringify(b));
  } catch {
    /* sem storage: segue só em memória */
  }
}

function fillsArea(b: Bounds, area: { width: number; height: number }, tol = 12): boolean {
  return Math.abs(b.w - area.width) <= tol && Math.abs(b.h - area.height) <= tol;
}

function fillsWorkArea(b: Bounds, area: Bounds, tol = 12): boolean {
  return (
    Math.abs(b.x - area.x) <= tol &&
    Math.abs(b.y - area.y) <= tol &&
    Math.abs(b.w - area.w) <= tol &&
    Math.abs(b.h - area.h) <= tol
  );
}

async function resolveTargetMonitor(): Promise<Monitor | null> {
  const [cur, list] = await Promise.all([
    currentMonitor().catch(() => null),
    availableMonitors().catch(() => [] as Monitor[]),
  ]);
  if (cur) {
    if (list.length === 0) return cur;
    const curArea = workAreaBounds(cur);
    const stillConnected = list.some((m) => fillsWorkArea(workAreaBounds(m), curArea, 4));
    if (stillConnected) return cur;
  }
  const primary = await primaryMonitor().catch(() => null);
  return primary ?? list[0] ?? cur ?? null;
}

async function readWindowBounds(win: Window): Promise<Bounds> {
  const [pos, size] = await Promise.all([win.outerPosition(), win.outerSize()]);
  return { x: pos.x, y: pos.y, w: size.width, h: size.height };
}

async function applyBoundsImmediate(win: Window, target: Bounds): Promise<void> {
  await win.setPosition(new PhysicalPosition(target.x, target.y));
  await win.setSize(new PhysicalSize(target.w, target.h));
  // Ao migrar entre monitores com scaleFactor diferente (ex.: QHD HDMI 1x →
  // MacBook Air Retina 2x), o `setPosition` atualiza o `backingScaleFactor` da
  // NSWindow; conferimos e reaplicamos caso o primeiro `setSize` tenha usado a
  // escala anterior.
  const actual = await readWindowBounds(win);
  if (!fillsWorkArea(actual, target)) {
    await win.setPosition(new PhysicalPosition(target.x, target.y));
    await win.setSize(new PhysicalSize(target.w, target.h));
  }
}

async function syncWindowToMonitor(): Promise<void> {
  if (maximizeAnimating || syncingMonitor) return;
  syncingMonitor = true;
  try {
    const win = getCurrentWindow();
    const monitor = await resolveTargetMonitor();
    if (!monitor) return;
    const area = workAreaBounds(monitor);
    const current = await readWindowBounds(win);
    if (maximized) {
      if (!fillsWorkArea(current, area)) {
        await applyBoundsImmediate(win, area);
      }
    } else if (!fitsInsideArea(current, area)) {
      const clamped = clampToArea(current, area);
      await applyBoundsImmediate(win, clamped);
    }
  } catch {
    /* ignora */
  } finally {
    syncingMonitor = false;
  }
}

let syncTimers: ReturnType<typeof setTimeout>[] = [];
function scheduleMonitorSync(): void {
  for (const t of syncTimers) clearTimeout(t);
  // Duas passadas: uma imediata após o evento de tela e outra após o macOS
  // assentar a barra de menus/notch e o Dock no monitor restante.
  syncTimers = [
    setTimeout(() => void syncWindowToMonitor(), 80),
    setTimeout(() => void syncWindowToMonitor(), 380),
  ];
}

// Guarda onde a janela esteve por último fora do tamanho cheio, para o
// "restaurar" voltar para lá mesmo depois de reabrir o app (que abre cheio).
let trackTimer: ReturnType<typeof setTimeout> | null = null;
function scheduleTrack(): void {
  if (trackTimer) clearTimeout(trackTimer);
  trackTimer = setTimeout(async () => {
    if (maximizeAnimating || syncingMonitor) return;
    try {
      const win = getCurrentWindow();
      const monitor = await resolveTargetMonitor();
      // Não usar win.isMaximized(): em janela sem borda o tao responde "sim"
      // só por o tamanho bater com a área útil (o app abre assim).
      if (!monitor) return;
      const area = workAreaBounds(monitor);
      const b = await readWindowBounds(win);

      if (userInteractionPending) {
        userInteractionPending = false;
        if (fillsWorkArea(b, area)) {
          maximized = true;
        } else {
          maximized = false;
          if (!fillsArea(b, monitor.workArea.size) && !isTooSmall(b, monitor.scaleFactor)) {
            const next: StoredBounds = { ...b, scale: monitor.scaleFactor };
            restoreBounds = next;
            storeBounds(next);
          }
        }
        return;
      }

      // Movimento/redimensionamento vindo do sistema (ex.: cabo HDMI desconectado):
      // se estava maximizada, reajusta para o monitor atual sem sobrescrever restoreBounds.
      if (maximized && !fillsWorkArea(b, area)) {
        await syncWindowToMonitor();
      } else if (!maximized && !fitsInsideArea(b, area)) {
        await syncWindowToMonitor();
      }
    } catch {
      /* ignora */
    }
  }, 350);
}

try {
  const w = getCurrentWindow();
  if (w.label === 'main') {
    restoreBounds = loadStoredBounds();
    void (async () => {
      try {
        const monitor = await resolveTargetMonitor();
        if (!monitor) return;
        const b = await readWindowBounds(w);
        maximized = fillsArea(b, monitor.workArea.size);
      } catch {
        /* ignora */
      }
    })();
    void w.onResized(scheduleTrack);
    void w.onMoved(scheduleTrack);
    void w.onScaleChanged(() => {
      userInteractionPending = false;
      scheduleMonitorSync();
    });
    void w.onFocusChanged(({ payload: focused }) => {
      if (focused && !userInteractionPending) {
        void syncWindowToMonitor();
      }
    });
    void w.listen('display-changed', () => {
      userInteractionPending = false;
      scheduleMonitorSync();
    });
  }
} catch {
  /* fora do Tauri */
}

async function animateBounds(win: Window, from: Bounds, to: Bounds): Promise<void> {
  const start = performance.now();
  const lerp = (a: number, b: number, t: number) => Math.round(a + (b - a) * t);
  for (;;) {
    const raw = Math.min(1, (performance.now() - start) / MAXIMIZE_ANIMATION_MS);
    const t = 1 - Math.pow(1 - raw, 3); // ease-out
    const next: Bounds = {
      x: lerp(from.x, to.x, t),
      y: lerp(from.y, to.y, t),
      w: lerp(from.w, to.w, t),
      h: lerp(from.h, to.h, t),
    };
    await Promise.all([
      win.setSize(new PhysicalSize(next.w, next.h)),
      win.setPosition(new PhysicalPosition(next.x, next.y)),
    ]);
    if (raw >= 1) return;
    await new Promise((resolve) => requestAnimationFrame(() => resolve(null)));
  }
}

export type WindowResizeDirection =
  | 'East'
  | 'North'
  | 'NorthEast'
  | 'NorthWest'
  | 'South'
  | 'SouthEast'
  | 'SouthWest'
  | 'West';

export class WindowService {
  static minimize(): void {
    getCurrentWindow().minimize().catch((error) => {
      console.warn('[Neo] Failed to minimize window:', error);
    });
  }

  /**
   * Maximiza a partir de onde a janela está (cresce para os lados por igual),
   * em vez do zoom nativo, que sem decoração joga a janela no canto antes.
   */
  static async toggleMaximize(): Promise<void> {
    const now = performance.now();
    if (maximizeAnimating || now - lastToggleAt < TOGGLE_DEBOUNCE_MS) return;
    lastToggleAt = now;
    maximizeAnimating = true;
    userInteractionPending = false;
    try {
      const win = getCurrentWindow();
      // Nada de isMaximized()/unmaximize() nativos: sem borda, o tao acha que a
      // janela cheia está "maximizada" e o unmaximize joga ela num quadro fixo
      // (800x600 em 50,50). Cheio ou não é decidido aqui, pelo estado + tamanho.
      const monitor = await resolveTargetMonitor();
      if (!monitor) return;
      const target = workAreaBounds(monitor);
      const current = await readWindowBounds(win);
      if (maximized && fillsWorkArea(current, target)) {
        maximized = false;
        const saved = restoreBounds ?? loadStoredBounds();
        const candidate = saved ? adaptSavedBounds(saved, target, monitor.scaleFactor) : null;
        const back =
          candidate &&
          !isTooSmall(candidate, monitor.scaleFactor) &&
          !fillsArea(candidate, monitor.workArea.size)
            ? candidate
            : defaultRestore(target, monitor.scaleFactor);
        await animateBounds(win, current, back);
      } else {
        if (!fillsArea(current, monitor.workArea.size) && !isTooSmall(current, monitor.scaleFactor)) {
          const next: StoredBounds = { ...current, scale: monitor.scaleFactor };
          restoreBounds = next;
          storeBounds(next);
        }
        maximized = true;
        await animateBounds(win, current, target);
        await applyBoundsImmediate(win, target);
      }
    } catch (error) {
      console.warn('[Neo] Failed to toggle maximize:', error);
    } finally {
      maximizeAnimating = false;
    }
  }

  static async startDragging(): Promise<void> {
    userInteractionPending = true;
    await getCurrentWindow().startDragging().catch((error) => {
      userInteractionPending = false;
      console.warn('[Neo] Failed to start dragging window:', error);
    });
    scheduleTrack();
  }

  static async startResizeDragging(direction: WindowResizeDirection): Promise<void> {
    userInteractionPending = true;
    await getCurrentWindow().startResizeDragging(direction).catch((error) => {
      userInteractionPending = false;
      console.warn('[Neo] Failed to start resizing window:', error);
    });
    scheduleTrack();
  }

  static close(): void {
    getCurrentWindow().close().catch((error) => {
      console.warn('[Neo] Failed to close window:', error);
    });
  }

  static async getMode(): Promise<'tooltip' | 'agent'> {
    return await window.electronAPI?.getWindowMode();
  }
}
