import { useCallback, useId, useRef, useState } from 'react';
import DesktopIcon from './DesktopIcon';
import RichMarkdown from './RichMarkdown';

interface Heading {
  element: HTMLHeadingElement;
  label: string;
  level: number;
}

export default function CrewMarkdownPreview({ id, fileName, value }: { id: string; fileName: string; value: string }) {
  const outlineId = useId();
  const [headings, setHeadings] = useState<Heading[]>([]);
  const [outlineOpen, setOutlineOpen] = useState(false);
  const body = useRef<HTMLElement | null>(null);
  const attachPreview = useCallback((element: HTMLElement | null) => {
    body.current = element;
    if (!element) return;
    const nodes = value.trim() ? element.querySelectorAll<HTMLHeadingElement>('h1, h2, h3, h4, h5, h6') : [];
    setHeadings(Array.from(nodes, (heading) => ({
      element: heading,
      label: (heading.textContent ?? '').trim().replace(/\s+/g, ' '),
      level: Number(heading.tagName[1]),
    })).filter(({ element, label }) => label && !element.matches('.sr-only, [hidden], [aria-hidden="true"]')));
  }, [value]);
  const firstLevel = Math.min(...headings.map(({ level }) => level));

  function jumpTo(heading: HTMLHeadingElement) {
    const preview = body.current;
    if (!preview) return;
    const offset = heading.getBoundingClientRect().top - preview.getBoundingClientRect().top;
    preview.scrollTop += offset - 12;
    heading.tabIndex = -1;
    heading.focus({ preventScroll: true });
    setOutlineOpen(false);
  }

  return <div className="crew-md-reader" id={id}>
    {headings.length > 0 && <aside className="crew-md-outline" data-expanded={outlineOpen}>
      <button type="button" className="crew-md-outline-toggle" aria-expanded={outlineOpen} aria-controls={outlineId}
        onClick={() => setOutlineOpen(!outlineOpen)}>
        <DesktopIcon name="list" size={15} />
        Sumário
        <DesktopIcon name="chevron" size={15} />
      </button>
      <nav id={outlineId} aria-label="Sumário" className="crew-md-outline-nav">
        <div className="crew-md-outline-title" aria-hidden="true">Sumário</div>
        <ul>
          {headings.map(({ element, label, level }, index) => <li key={index}
            style={{ paddingInlineStart: (level - firstLevel) * 9 }}>
            <button type="button" onClick={() => jumpTo(element)}>{label}</button>
          </li>)}
        </ul>
      </nav>
    </aside>}
    <article ref={attachPreview} className="crew-md-preview" tabIndex={0} aria-label={`Visualização de ${fileName}`}>
      {value.trim() ? <RichMarkdown mermaid>{value}</RichMarkdown> : <p className="crew-md-empty">Nada escrito ainda.</p>}
    </article>
  </div>;
}
