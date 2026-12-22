import { useId, useRef, useState, type KeyboardEvent, type ReactElement } from 'react';
import DesktopIcon from './DesktopIcon';
import CrewMarkdownPreview from './CrewMarkdownPreview';
import './CrewMarkdownEditor.css';

type Format = 'heading' | 'bold' | 'italic' | 'list' | 'numbered' | 'code' | 'link';

const TEMPLATE = `# Papel
Você é ...

## Como responder
- Responda em português, em frases curtas.
-

## O que evitar
-
`;

/** Troca o trecho [start, end) mantendo o desfazer nativo quando o WebView permite. */
function replaceRange(area: HTMLTextAreaElement, start: number, end: number, text: string, onChange: (value: string) => void) {
  area.focus();
  area.setSelectionRange(start, end);
  if (!document.execCommand('insertText', false, text)) {
    area.setRangeText(text, start, end, 'end');
    onChange(area.value);
  }
}

function lineBounds(value: string, start: number, end: number) {
  const from = value.lastIndexOf('\n', start - 1) + 1;
  const next = value.indexOf('\n', end > start && value[end - 1] === '\n' ? end - 1 : end);
  return [from, next === -1 ? value.length : next] as const;
}

export default function CrewMarkdownEditor({
  value, onChange, fileName, limit, disabled, label, fill = false, placeholder, hint,
  initialMode = 'edit', showTemplate = true, embeddedHeader, embeddedActions,
}: {
  value: string; onChange: (value: string) => void; fileName: string; limit?: number; disabled?: boolean;
  label: string; fill?: boolean; placeholder?: string; hint?: string;
  initialMode?: 'edit' | 'preview'; showTemplate?: boolean; embeddedHeader?: ReactElement; embeddedActions?: ReactElement;
}) {
  const [mode, setMode] = useState(initialMode);
  const area = useRef<HTMLTextAreaElement>(null);
  const id = useId();
  const over = limit !== undefined && value.length > limit;
  const editing = mode === 'edit';
  const modeAction = editing ? 'Mudar para prévia' : 'Mudar para editor';
  const showStatus = !embeddedHeader || limit !== undefined || !!hint;

  function format(kind: Format) {
    const element = area.current;
    if (!element || disabled) return;
    const { selectionStart: start, selectionEnd: end, value: text } = element;
    const selected = text.slice(start, end);
    const wrap = (mark: string, sample: string) => {
      const inner = selected || sample;
      replaceRange(element, start, end, mark + inner + mark, onChange);
      element.setSelectionRange(start + mark.length, start + mark.length + inner.length);
    };
    if (kind === 'bold') return wrap('**', 'texto');
    if (kind === 'italic') return wrap('_', 'texto');
    if (kind === 'code') {
      if (!selected.includes('\n')) return wrap('`', 'código');
      const block = '```\n' + selected.replace(/\n$/, '') + '\n```';
      replaceRange(element, start, end, block, onChange);
      return;
    }
    if (kind === 'link') {
      const label = selected || 'texto';
      replaceRange(element, start, end, `[${label}](https://)`, onChange);
      const url = start + label.length + 3;
      element.setSelectionRange(url, url + 8);
      return;
    }
    const [from, to] = lineBounds(text, start, end);
    const lines = text.slice(from, to).split('\n');
    const prefix = kind === 'heading' ? /^#{1,6}\s/ : kind === 'list' ? /^[-*]\s/ : /^\d+\.\s/;
    const remove = lines.every((line) => prefix.test(line));
    const next = lines.map((line, index) => remove ? line.replace(prefix, '')
      : (kind === 'heading' ? '## ' : kind === 'list' ? '- ' : `${index + 1}. `) + line.replace(/^(?:#{1,6}|[-*]|\d+\.)\s/, '')).join('\n');
    replaceRange(element, from, to, next, onChange);
    element.setSelectionRange(from, from + next.length);
  }

  function shortcut(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (!(event.metaKey || event.ctrlKey) || event.altKey || event.shiftKey) return;
    const kind = ({ b: 'bold', i: 'italic', k: 'link' } as const)[event.key.toLowerCase()];
    if (!kind) return;
    event.preventDefault();
    format(kind);
  }

  const tools: { kind: Format; label: string; keys?: string; icon?: Parameters<typeof DesktopIcon>[0]['name']; text?: string }[] = [
    { kind: 'heading', label: 'Título', text: 'H' },
    { kind: 'bold', label: 'Negrito', keys: '⌘B', text: 'B' },
    { kind: 'italic', label: 'Itálico', keys: '⌘I', text: 'I' },
    { kind: 'list', label: 'Lista', icon: 'list' },
    { kind: 'numbered', label: 'Lista numerada', icon: 'numbered' },
    { kind: 'code', label: 'Código', icon: 'code' },
    { kind: 'link', label: 'Link', keys: '⌘K', icon: 'link' },
  ];

  const toolbar = editing && <div className="crew-md-tools" role="toolbar" aria-label="Formatação" aria-controls={id}>
    {tools.map((tool) => <button key={tool.kind} type="button" className={`crew-md-tool crew-md-tool--${tool.kind}`}
      aria-label={tool.label} title={tool.keys ? `${tool.label} (${tool.keys})` : tool.label} disabled={disabled}
      onMouseDown={(event) => event.preventDefault()} onClick={() => format(tool.kind)}>
      {tool.icon ? <DesktopIcon name={tool.icon} size={15} /> : tool.text}
    </button>)}
  </div>;

  return <div className={`crew-md${fill ? ' crew-md--fill' : ''}${embeddedHeader ? ' crew-md--embedded' : ''}`}>
    {embeddedHeader ? <div className="crew-text-file-bar">
      {embeddedHeader}
      {toolbar}
      <button type="button" className="crew-icon crew-md-toggle" aria-label={modeAction} title={modeAction} aria-controls={id}
        onClick={() => setMode(editing ? 'preview' : 'edit')}>
        <DesktopIcon name={editing ? 'eye' : 'edit'} size={16} />
      </button>
      {embeddedActions}
    </div> : <>
      <div className="crew-md-bar">
        <span className="crew-md-file"><DesktopIcon name="file" size={14} />{fileName}</span>
        <div className="crew-md-modes" role="group" aria-label="Modo do editor">
          <button type="button" aria-pressed={editing} onClick={() => setMode('edit')}>Editar</button>
          <button type="button" aria-pressed={!editing} onClick={() => setMode('preview')}>Visualizar</button>
        </div>
      </div>
      {toolbar}
    </>}
    {editing ? <textarea id={id} ref={area} className="crew-md-input" aria-label={label} spellCheck value={value}
      aria-invalid={over || undefined} aria-describedby={showStatus ? `${id}-status` : undefined}
      placeholder={placeholder} disabled={disabled} onKeyDown={shortcut} onChange={(event) => onChange(event.target.value)} />
    : <CrewMarkdownPreview id={id} fileName={fileName} value={value} />}
    {showStatus && <div id={`${id}-status`} className="crew-md-status">
      <span>{hint}</span>
      <span className={over ? 'crew-md-over' : undefined}>
        {value.length.toLocaleString('pt-BR')}{limit !== undefined && ` / ${limit.toLocaleString('pt-BR')}`}
      </span>
    </div>}
    {showTemplate && !value.trim() && editing && !disabled && <button type="button" className="crew-secondary crew-md-template"
      onClick={() => { onChange(TEMPLATE); requestAnimationFrame(() => area.current?.focus()); }}>
      Começar com um modelo
    </button>}
  </div>;
}
