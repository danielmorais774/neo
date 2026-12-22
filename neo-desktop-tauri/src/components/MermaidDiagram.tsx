import { useEffect, useId, useState } from 'react';
import CodeBlock from './CodeBlock';

interface DiagramImage {
  src: string;
  width: number;
  height: number;
}

export default function MermaidDiagram({ source }: { source: string }) {
  const id = `crew-mermaid-${useId().replace(/[^\w-]/g, '')}`;
  const [result, setResult] = useState<{ source: string; image?: DiagramImage }>();

  useEffect(() => {
    let cancelled = false;

    async function render() {
      try {
        const { default: mermaid } = await import('mermaid');
        if (cancelled) return;
        const { svg, width, height } = await mermaid.render(id, source, {
          config: {
            theme: 'dark',
            securityLevel: 'stricter',
            imageLabels: false,
            suppressErrorRendering: true,
          },
        });
        if (!cancelled) {
          const src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
          setResult({ source, image: { src, width: Math.ceil(width), height: Math.ceil(height) } });
        }
      } catch {
        if (!cancelled) setResult({ source });
      }
    }

    void render();
    return () => { cancelled = true; };
  }, [id, source]);

  if (result?.source !== source) return <p className="crew-md-diagram-status" role="status">Renderizando diagrama…</p>;
  if (!result.image) return <div className="crew-md-diagram-fallback">
    <p role="status">Não foi possível renderizar o diagrama Mermaid.</p>
    <CodeBlock><code className="language-mermaid">{source}</code></CodeBlock>
  </div>;

  const title = /^\s*accTitle:[ \t]*(.+)$/m.exec(source)?.[1].trim() || 'Diagrama Mermaid';
  return <div className="crew-md-diagram" role="group" aria-label={title} tabIndex={0}>
    <img {...result.image} alt={title} />
  </div>;
}
