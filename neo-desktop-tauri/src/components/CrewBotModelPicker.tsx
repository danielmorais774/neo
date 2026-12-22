import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { channelError } from '../lib/channels';
import { CREW_BOT_PROVIDER_LABEL, CREW_PROVIDERS_CHANGED, crew, type CrewAgentProbe, type CrewBotModelOptions, type CrewBotProvider, type CrewModelChoice } from '../lib/crew';
import CrewProviderIcon from './CrewProviderIcon';
import DesktopIcon from './DesktopIcon';
import { ChoiceInput, SearchInput, SelectInput } from './CrewFormControls';
import './CrewBotModelPicker.css';

const PROVIDER_ORDER: CrewBotProvider[] = ['claude', 'codex', 'neo'];
const EFFORT_LABELS: Record<string, string> = {
  none: 'Nenhum', minimal: 'Mínimo', low: 'Baixo', medium: 'Médio', high: 'Alto',
  xhigh: 'Muito alto', max: 'Máximo',
};

type Catalog = { status: 'loading' } | { status: 'ready'; options: CrewBotModelOptions } | { status: 'error'; detail: string };
type ModelId = Pick<CrewModelChoice, 'provider' | 'model'>;

const GAP = 10;
const PICKER_WIDTH = 380;
const PICKER_HEIGHT = 432;
const MIN_SIDE_WIDTH = 270;
const MIN_VERTICAL_HEIGHT = 230;

function clamp(value: number, min: number, max: number) {
  return Math.min(Math.max(value, min), Math.max(min, max));
}

function pickerPlacement(rect: DOMRect, viewportWidth: number, viewportHeight: number) {
  const width = Math.min(PICKER_WIDTH, viewportWidth - 2 * GAP);
  const height = Math.min(PICKER_HEIGHT, viewportHeight - 2 * GAP);
  const left = rect.left - 2 * GAP;
  const right = viewportWidth - rect.right - 2 * GAP;
  const above = rect.top - 2 * GAP;
  const below = viewportHeight - rect.bottom - 2 * GAP;
  const verticalSpace = Math.max(above, below);
  const side = left >= Math.min(width, MIN_SIDE_WIDTH) ? 'left' : 'right';
  const sideSpace = side === 'left' ? left : right;

  if (sideSpace >= width || (sideSpace >= MIN_SIDE_WIDTH && (side === 'left' || verticalSpace < height))) {
    const sideWidth = Math.min(width, sideSpace);
    const x = side === 'left' ? rect.left - GAP - sideWidth : rect.right + GAP;
    return { x, width: sideWidth, height, side };
  }

  const x = clamp(rect.left, GAP, viewportWidth - GAP - width);
  if (verticalSpace >= Math.min(MIN_VERTICAL_HEIGHT, height)) {
    return { x, width, height: Math.min(height, verticalSpace), side: above > below ? 'above' : 'below' } as const;
  }

  return { x, width, height, side: 'overlap' } as const;
}

function sameModel(a: ModelId | null, b: ModelId | null) {
  return a?.provider === b?.provider && a?.model === b?.model;
}

function normalize(text: string) {
  return text.toLocaleLowerCase('pt-BR').normalize('NFD').replace(/\p{Diacritic}/gu, '').trim();
}

// Any button can open the picker via popoverTarget={id}.
export default function CrewBotModelPicker({ id, provider, value, probes = [], disabled = false, onChange }: {
  id: string; provider: CrewBotProvider; value: CrewModelChoice | null;
  probes?: CrewAgentProbe[]; disabled?: boolean;
  onChange: (provider: CrewBotProvider, choice: CrewModelChoice | null) => void;
}) {
  const [browsing, setBrowsing] = useState(provider);
  const [query, setQuery] = useState('');
  const [catalogs, setCatalogs] = useState<Partial<Record<CrewBotProvider, Catalog>>>({});
  const [anchor, setAnchor] = useState<Element | null>(null);
  const popover = useRef<HTMLDivElement>(null);
  const searchInput = useRef<HTMLInputElement>(null);
  const catalogRevision = useRef(0);

  useEffect(() => {
    const invalidateCatalog = () => {
      catalogRevision.current += 1;
      setCatalogs({});
    };
    window.addEventListener(CREW_PROVIDERS_CHANGED, invalidateCatalog);
    return () => window.removeEventListener(CREW_PROVIDERS_CHANGED, invalidateCatalog);
  }, []);

  useLayoutEffect(() => {
    const panel = popover.current;
    if (!panel || !anchor) return;

    const place = (event?: Event) => {
      if (event?.target instanceof Node && panel.contains(event.target)) return;
      if (!panel.matches(':popover-open')) return;
      const rect = anchor.getBoundingClientRect();
      const bounds = document.documentElement;
      if (!anchor.isConnected || rect.width === 0 || rect.bottom <= 0 || rect.top >= bounds.clientHeight) {
        panel.hidePopover();
        return;
      }
      const { x, width, height, side } = pickerPlacement(rect, bounds.clientWidth, bounds.clientHeight);
      panel.style.setProperty('--picker-left', `${x}px`);
      panel.style.setProperty('--picker-width', `${width}px`);
      panel.style.setProperty('--picker-height', `${height}px`);
      const panelHeight = panel.offsetHeight;
      const preferredTop = side === 'overlap' ? rect.top + (rect.height - panelHeight) / 2 : rect.top;
      const y = side === 'below' ? rect.bottom + GAP : clamp(preferredTop, GAP, bounds.clientHeight - GAP - panelHeight);
      panel.style.setProperty('--picker-top', side === 'above' ? 'auto' : `${y}px`);
      panel.style.setProperty('--picker-bottom', side === 'above' ? `${bounds.clientHeight - rect.top + GAP}px` : 'auto');
    };

    place();
    const observer = new ResizeObserver(() => place());
    observer.observe(anchor);
    observer.observe(panel);
    window.addEventListener('resize', place);
    window.addEventListener('scroll', place, true);
    return () => {
      observer.disconnect();
      window.removeEventListener('resize', place);
      window.removeEventListener('scroll', place, true);
      for (const property of ['left', 'top', 'bottom', 'width', 'height']) panel.style.removeProperty(`--picker-${property}`);
    };
  }, [anchor]);

  async function loadCatalog(agent: CrewBotProvider) {
    const revision = catalogRevision.current;
    setCatalogs((current) => ({ ...current, [agent]: { status: 'loading' } }));
    try {
      const options = await crew.botModelOptions(agent);
      if (revision === catalogRevision.current) {
        setCatalogs((current) => ({ ...current, [agent]: { status: 'ready', options } }));
      }
    } catch (error) {
      if (revision === catalogRevision.current) {
        setCatalogs((current) => ({ ...current, [agent]: { status: 'error', detail: channelError(error) } }));
      }
    }
  }

  const catalog = catalogs[browsing];
  const options = catalog?.status === 'ready' ? catalog.options : undefined;
  const currentCatalog = catalogs[provider];
  const currentChoice = currentCatalog?.status === 'ready'
    ? currentCatalog.options.choices.find((item) => sameModel(item, value)) : undefined;
  const activeLabel = CREW_BOT_PROVIDER_LABEL[browsing];
  const probe = probes.find((item) => item.provider === browsing);
  const selected = provider === browsing ? value : null;
  const defaultChoice = options?.default
    ? options.choices.find((item) => sameModel(item, options.default)) : undefined;
  const search = normalize(query);
  const matches = options?.choices.filter((item) => normalize(`${item.label} ${item.model}`).includes(search)) ?? [];
  const efforts = provider === browsing ? currentChoice?.efforts ?? [] : [];
  const showEffort = !!selected && (efforts.length > 0 || !!selected.effort);

  function select(choice: ModelId | null) {
    onChange(browsing, choice && { provider: choice.provider, model: choice.model, effort: null });
  }

  return <div id={id} ref={popover} className="crew-bot-model-popover" data-anchored={anchor ? '' : undefined}
    popover="auto" role="dialog" aria-label="Provedor e modelo"
    onToggle={(event) => {
      if (event.newState === 'closed') {
        setAnchor(null);
        return;
      }
      const active = document.activeElement;
      const trigger = active instanceof HTMLButtonElement && active.popoverTargetElement === event.currentTarget ? active : null;
      setAnchor(event.nativeEvent.source ?? trigger ??
        document.querySelector(`button[popovertarget="${CSS.escape(id)}"]:not([popovertargetaction="hide"])`));
      setBrowsing(provider);
      setQuery('');
      if (!catalogs[provider] || catalogs[provider]?.status === 'error') void loadCatalog(provider);
      searchInput.current?.focus({ preventScroll: true });
    }}>
    <header className="crew-bot-catalog-heading">
      <CrewProviderIcon provider={browsing} />
      <div>
        <strong>{activeLabel}</strong>
        <small>{probe?.version ?? (browsing === 'neo' ? 'Servidor' : 'CLI')}</small>
      </div>
      <button type="button" className="crew-bot-model-close" popoverTarget={id} popoverTargetAction="hide"
        aria-label="Fechar seletor de modelos" title="Fechar"><DesktopIcon name="close" size={16} /></button>
    </header>
    <div role="group" aria-label="Provedores" className="crew-bot-provider-list">
      {PROVIDER_ORDER.map((agent) => <button key={agent} type="button"
        className="crew-bot-provider"
        aria-pressed={browsing === agent} disabled={disabled}
        onClick={() => {
          setBrowsing(agent);
          setQuery('');
          if (!catalogs[agent]) void loadCatalog(agent);
        }}><CrewProviderIcon provider={agent} />{CREW_BOT_PROVIDER_LABEL[agent]}</button>)}
    </div>
    <div className="crew-bot-model-search">
      <SearchInput ref={searchInput} label="Pesquisar modelos" placeholder="Pesquisar modelos" value={query}
        disabled={disabled} onChange={(event) => setQuery(event.target.value)} />
    </div>
    <div key={browsing} className="crew-bot-model-list" role="group" aria-label={`Modelos · ${activeLabel}`}>
      {!search && (options || provider === browsing) && <label className="crew-bot-model-option">
        <ChoiceInput type="radio" name={`${id}-model`} checked={provider === browsing && !value} disabled={disabled} onChange={() => select(null)} />
        <span>Padrão {browsing === 'neo' ? 'do Neo' : 'da CLI'}{defaultChoice && <small>{defaultChoice.label}</small>}</span>
        <DesktopIcon name="check" size={16} />
      </label>}
      {catalog?.status === 'loading' && <p role="status">Consultando modelos…</p>}
      {catalog?.status === 'error' && <div className="crew-bot-catalog-error">
        <p role="status">{catalog.detail}</p>
        <button type="button" disabled={disabled} onClick={() => void loadCatalog(browsing)}>Tentar novamente</button>
      </div>}
      {options && !matches.length && <p role="status">{search ? 'Nenhum modelo encontrado.' : 'O provedor não anunciou modelos.'}</p>}
      {matches.map((item) => <label className="crew-bot-model-option" key={JSON.stringify([item.provider, item.model])}>
        <ChoiceInput type="radio" name={`${id}-model`} checked={sameModel(selected, item)} disabled={disabled} onChange={() => select(item)} />
        <span>{item.label}</span>
        <DesktopIcon name="check" size={16} />
      </label>)}
    </div>
    {showEffort && <div className="crew-bot-model-effort"><span aria-hidden="true"><DesktopIcon name="tune" size={16} /> Esforço</span>
      <SelectInput label="Esforço" hideLabel compact value={selected.effort ?? ''} disabled={disabled || !currentChoice} onChange={(event) =>
        onChange(browsing, { ...selected, effort: event.target.value || null })}>
        <option value="">Padrão</option>
        {selected.effort && !efforts.includes(selected.effort) && <option value={selected.effort}>{EFFORT_LABELS[selected.effort] ?? selected.effort}</option>}
        {efforts.map((effort) => <option key={effort} value={effort}>{EFFORT_LABELS[effort] ?? effort}</option>)}
      </SelectInput>
    </div>}
  </div>;
}
