import { useEffect, useId, useLayoutEffect, useRef, useState, type KeyboardEvent, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import './GlassSelect.css';

const MENU_GAP = 8; // distância entre o gatilho e o menu
const VIEWPORT_MARGIN = 8; // folga mínima até a borda da janela
const MIN_MENU_HEIGHT = 120;
const MIN_MENU_WIDTH = 210;
const MAX_MENU_WIDTH = 360;
const TYPEAHEAD_MS = 500;

export type GlassSelectOption<T extends string> = {
  value: T;
  label: string;
  description?: string;
  icon?: ReactNode;
};

interface GlassSelectProps<T extends string> {
  value: T;
  options: Array<GlassSelectOption<T>>;
  onChange: (value: T) => void;
  disabled?: boolean;
  ariaLabel: string;
  width?: number;
  showLabel?: boolean;
}

function GlassSelect<T extends string>({
  value,
  options,
  onChange,
  disabled,
  ariaLabel,
  width,
  showLabel
}: GlassSelectProps<T>) {
  const [portalTarget, setPortalTarget] = useState<Element | null>(null);
  const open = portalTarget !== null;
  const [activeIndex, setActiveIndex] = useState(0);
  const menuId = useId();
  const rootRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const menuRef = useRef<HTMLDivElement | null>(null);
  const typeahead = useRef({ text: '', time: 0 });
  const [menuStyle, setMenuStyle] = useState<React.CSSProperties | null>(null);

  const close = () => {
    typeahead.current = { text: '', time: 0 };
    setPortalTarget(null);
    setMenuStyle(null);
  };

  const selectedIndex = Math.max(0, options.findIndex(option => option.value === value));
  const selected = options[selectedIndex];
  const activeOption = Math.min(activeIndex, options.length - 1);
  const canOpen = !disabled && options.length > 0;

  function showMenu(index = selectedIndex) {
    setActiveIndex(index);
    setPortalTarget(triggerRef.current?.closest('dialog[open]') ?? document.body);
    triggerRef.current?.focus();
  }

  useEffect(() => {
    if (!open) return;

    const onMouseDown = (e: MouseEvent) => {
      const rootEl = rootRef.current;
      const menuEl = menuRef.current;
      if (!rootEl) return;

      const target = e.target as Node | null;
      if (target && (rootEl.contains(target) || (menuEl && menuEl.contains(target)))) {
        return;
      }
      close();
    };

    window.addEventListener('mousedown', onMouseDown);
    return () => {
      window.removeEventListener('mousedown', onMouseDown);
    };
  }, [open]);

  // Posiciona o menu (portal) MEDINDO o DOM — antes estimava 44px/opção com
  // teto de 400px e não tinha max-height: com a lista de modelos crescendo, o
  // menu real ficava maior que a estimativa e vazava pela borda da janela
  // (opções ocultas, sem scroll). Agora: abre para o lado com mais espaço,
  // ancora pela borda do gatilho (bottom quando abre para cima), limita a
  // altura ao espaço disponível e rola por dentro.
  useLayoutEffect(() => {
    if (!open) return;

    const updatePosition = () => {
      const rootEl = rootRef.current;
      const menuEl = menuRef.current;
      if (!rootEl || !menuEl) return;
      const rect = rootEl.getBoundingClientRect();
      const vw = window.innerWidth;
      const vh = window.innerHeight;

      // scrollHeight é a altura do conteúdo inteiro, mesmo com max-height.
      const naturalH = menuEl.scrollHeight;
      const spaceBelow = vh - rect.bottom - MENU_GAP - VIEWPORT_MARGIN;
      const spaceAbove = rect.top - MENU_GAP - VIEWPORT_MARGIN;
      const showBelow = naturalH <= spaceBelow || spaceBelow >= spaceAbove;
      const maxHeight = Math.max(MIN_MENU_HEIGHT, showBelow ? spaceBelow : spaceAbove);

      const maxWidth = showLabel
        ? Math.min(rect.width, vw - VIEWPORT_MARGIN * 2)
        : Math.max(160, Math.min(MAX_MENU_WIDTH, vw - VIEWPORT_MARGIN * 2));
      const minWidth = showLabel ? maxWidth : Math.min(maxWidth, Math.max(MIN_MENU_WIDTH, rect.width));
      // Aplica os limites ANTES de medir a largura: com max-height a barra de
      // rolagem aparece e alarga o menu — medido sem ela, o menu encostado na
      // borda direita vazava a largura da barra para fora da janela.
      menuEl.style.maxHeight = `${maxHeight}px`;
      menuEl.style.maxWidth = `${maxWidth}px`;
      menuEl.style.minWidth = `${minWidth}px`;
      const width = menuEl.offsetWidth;
      const left = Math.max(
        VIEWPORT_MARGIN,
        Math.min(rect.left, vw - VIEWPORT_MARGIN - width)
      );

      setMenuStyle({
        position: 'fixed',
        left: `${left}px`,
        ...(showBelow
          ? { top: `${rect.bottom + MENU_GAP}px` }
          : { bottom: `${vh - rect.top + MENU_GAP}px` }),
        minWidth: `${minWidth}px`,
        maxWidth: `${maxWidth}px`,
        maxHeight: `${maxHeight}px`,
        zIndex: 9999
      });
    };

    const onScroll = (e: Event) => {
      // Rolar a própria lista não move o gatilho: não recalcula.
      const menuEl = menuRef.current;
      if (menuEl && e.target instanceof Node && menuEl.contains(e.target)) return;
      updatePosition();
    };

    updatePosition();
    window.addEventListener('resize', updatePosition);
    window.addEventListener('scroll', onScroll, true);
    return () => {
      window.removeEventListener('resize', updatePosition);
      window.removeEventListener('scroll', onScroll, true);
    };
  }, [open, options, showLabel]);

  const menuPositioned = menuStyle !== null;
  useLayoutEffect(() => {
    const menuEl = menuRef.current;
    const option = menuEl?.children[activeOption];
    if (!open || !menuPositioned || !menuEl || !(option instanceof HTMLElement)) return;
    const optionBottom = option.offsetTop + option.offsetHeight;
    if (option.offsetTop < menuEl.scrollTop) menuEl.scrollTop = option.offsetTop;
    if (optionBottom > menuEl.scrollTop + menuEl.clientHeight) {
      menuEl.scrollTop = optionBottom - menuEl.clientHeight;
    }
  }, [open, menuPositioned, activeOption]);

  const handleSelect = (next: T) => {
    close();
    onChange(next);
  };

  function handleKeyDown(event: KeyboardEvent<HTMLButtonElement>) {
    if (!canOpen) return;
    switch (event.key) {
      case 'ArrowDown':
      case 'ArrowUp':
      case 'Home':
      case 'End': {
        event.preventDefault();
        const last = options.length - 1;
        let next = selectedIndex;
        if (event.key === 'Home') next = 0;
        else if (event.key === 'End') next = last;
        else if (open) next = Math.min(last, Math.max(0, activeOption + (event.key === 'ArrowDown' ? 1 : -1)));
        if (open) setActiveIndex(next);
        else showMenu(next);
        break;
      }
      case 'Enter':
      case ' ':
        if (open && options[activeOption]) {
          event.preventDefault();
          handleSelect(options[activeOption].value);
        }
        break;
      case 'Escape':
        if (open) {
          event.preventDefault();
          event.stopPropagation();
          close();
        }
        break;
      case 'Tab':
        if (open) close();
        break;
      default: {
        if (event.key.length !== 1 || event.ctrlKey || event.metaKey || event.altKey) break;
        const previous = typeahead.current;
        const letter = event.key.toLocaleLowerCase();
        const prefix = event.timeStamp - previous.time < TYPEAHEAD_MS && previous.text !== letter
          ? previous.text + letter : letter;
        typeahead.current = { text: prefix, time: event.timeStamp };
        const start = open ? activeOption : selectedIndex;
        for (let offset = 1; offset <= options.length; offset += 1) {
          const index = (start + offset) % options.length;
          if (options[index].label.toLocaleLowerCase().startsWith(prefix)) {
            event.preventDefault();
            if (open) setActiveIndex(index);
            else showMenu(index);
            break;
          }
        }
      }
    }
  }

  const menu = (
    <div
      id={menuId}
      ref={menuRef}
      className={`glass-select-menu portal${showLabel ? ' glass-select-menu--field' : ''}`}
      role="listbox"
      aria-label={ariaLabel}
      style={menuStyle ?? { position: 'fixed', left: 0, top: 0, visibility: 'hidden' }}
    >
      {options.map((opt, index) => (
        <button
          id={`${menuId}-${index}`}
          key={opt.value}
          type="button"
          role="option"
          tabIndex={-1}
          aria-selected={opt.value === value}
          className={`glass-select-option${opt.value === value ? ' selected' : ''}${index === activeOption ? ' active' : ''}`}
          title={opt.description ? `${opt.label} — ${opt.description}` : opt.label}
          onMouseDown={(event) => event.preventDefault()}
          onClick={() => handleSelect(opt.value)}
        >
          {opt.icon && <span className="glass-select-option-icon" aria-hidden="true">{opt.icon}</span>}
          <span className="glass-select-option-main">{opt.label}</span>
          {opt.description && (
            <span className="glass-select-option-sub">{opt.description}</span>
          )}
          {opt.value === value && (
            <span className="glass-select-check" aria-hidden="true">✓</span>
          )}
        </button>
      ))}
    </div>
  );

  return (
    <div
      ref={rootRef}
      className={`glass-select${showLabel ? ' glass-select--field' : ''}${!canOpen ? ' disabled' : ''}${open ? ' open' : ''}`}
      style={width ? { width } : undefined}
    >
      {showLabel && <span className="glass-select-field-label" aria-hidden="true">{ariaLabel}</span>}
      <button
        ref={triggerRef}
        type="button"
        className="glass-select-trigger"
        role="combobox"
        aria-label={ariaLabel}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={open ? menuId : undefined}
        aria-activedescendant={open && activeOption >= 0 ? `${menuId}-${activeOption}` : undefined}
        disabled={!canOpen}
        onClick={() => (open ? close() : showMenu())}
        onKeyDown={handleKeyDown}
      >
        {selected?.icon && <span className="glass-select-trigger-icon" aria-hidden="true">{selected.icon}</span>}
        <span className="glass-select-text">
          <span className="glass-select-label">{selected?.label}</span>
          {selected?.description && (
            <span className="glass-select-desc">{selected.description}</span>
          )}
        </span>
        <svg className="glass-select-chevron" width="14" height="14" viewBox="0 0 16 16" aria-hidden="true">
          <path d="m4 6 4 4 4-4" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      </button>

      {portalTarget && createPortal(menu, portalTarget)}
    </div>
  );
}

export default GlassSelect;
