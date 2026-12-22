import { useContext } from 'react';
import ReactMarkdown, { defaultUrlTransform } from 'react-markdown';
import remarkGfm from 'remark-gfm';
import rehypeHighlight from 'rehype-highlight';
import type { Components, ExtraProps } from 'react-markdown';
import type { Nodes, Root, RootContent } from 'mdast';
import CodeBlock from './CodeBlock';
import InlineImages from './InlineImages';
import MermaidDiagram from './MermaidDiagram';
import type { InlineImageRef } from '../lib/inlineImages';
import { localTextPath } from '../lib/crewFiles';
import { CrewFileLinks } from './CrewFileLinks';
import './RichMarkdown.css';

/** Corrige só o separador de tabela, fora de blocos de código. */
function normalizeTables(source: string): string {
  let fence = '';
  return source.split('\n').map(line => {
    const marker = line.match(/^\s*(`{3,}|~{3,})/);
    if (marker) {
      if (!fence) fence = marker[1][0];
      else if (marker[1][0] === fence) fence = '';
      return line;
    }
    if (fence || !line.includes('|')) return line;
    const cells = line.trim().replace(/^\|/, '').replace(/\|$/, '').split('|');
    if (cells.length > 1 && cells.every(c => /^\s*:?-+:?\s*$/.test(c))) {
      return '| ' + cells.map(c => (c.trim().startsWith(':') ? ':' : '') + '---' + (c.trim().endsWith(':') ? ':' : '')).join(' | ') + ' |';
    }
    return line;
  }).join('\n');
}

function shortUrl(text: string): string {
  try {
    const url = new URL(text);
    return url.hostname + (url.pathname === '/' ? '' : url.pathname.length > 36 ? url.pathname.slice(0, 33) + '…' : url.pathname);
  } catch { return text; }
}

const components: Components = {
  table: ({ children }) => <div className="table-scroll-wrapper rich-markdown-table"><table>{children}</table></div>,
  pre: ({ children, className }) => <CodeBlock className={className}>{children}</CodeBlock>,
  a: ({ href, children }) => (
    <a href={href} title={href} onClick={event => {
      event.preventDefault();
      if (href) void window.electronAPI?.openExternalUrl?.(href)?.catch(() => {});
    }}>{typeof children === 'string' && /^https?:\/\//.test(children) ? shortUrl(children) : children}</a>
  ),
  // Mantém a política de mídia do app: URLs de páginas não fazem fetch no webview.
  img: ({ alt }) => alt ? <em>[imagem: {alt}]</em> : null,
  td: ({ children, node, style, ...props }) => {
    type TextNode = { value?: string; children?: TextNode[] };
    const plain = (n: TextNode): string => n.value ?? (n.children ?? []).map(plain).join('');
    const value = plain(node as unknown as TextNode).trim();
    const numeric = /^(?:R\$|\$|€|£)?\s*[+-]?\d[\d.,\s]*(?:%|ms|s|GB|TB)?$/.test(value);
    return <td {...props} style={{ ...style, ...(numeric ? { textAlign: 'right', fontVariantNumeric: 'tabular-nums' } : {}) }}>{children}</td>;
  },
};

function remarkCrewTextLinks() {
  function visit(node: Nodes) {
    if (!('children' in node) || node.type === 'link' || node.type === 'linkReference') return;
    const children: RootContent[] = node.children;
    children.forEach((child, index) => {
      if (child.type === 'inlineCode' && localTextPath(child.value)) {
        children[index] = { type: 'link', url: child.value, children: [child] };
      } else visit(child);
    });
  }
  return (tree: Root) => visit(tree);
}

type MarkdownElement = NonNullable<ExtraProps['node']>;

function markdownText(node: MarkdownElement | MarkdownElement['children'][number]): string {
  if (node.type === 'text') return node.value;
  return node.type === 'element' ? node.children.map(markdownText).join('') : '';
}

const mermaidCodeBlock: NonNullable<Components['pre']> = ({ children, className, node }) => {
  const code = node?.children.find((child): child is MarkdownElement => child.type === 'element' && child.tagName === 'code');
  const classes = code?.properties.className;
  if (code && Array.isArray(classes) && classes.some((item) => String(item).toLowerCase() === 'language-mermaid')) {
    return <MermaidDiagram source={markdownText(code)} />;
  }
  return <CodeBlock className={className}>{children}</CodeBlock>;
};

function researchHeading(Heading: 'h1' | 'h2'): NonNullable<Components['h2']> {
  return function ResearchHeading({ node, children, ...props }) {
    const title = node ? markdownText(node).trim().toLowerCase() : '';
    const icon = /^resposta\b/.test(title)
      ? 'M3 6h18M3 10h12M3 14h18M3 18h12'
      : /^fontes\b/.test(title)
        ? 'M12 6v14M12 6C9 4 6 4 3 5v14c3-1 6-1 9 1 3-2 6-2 9-1V5c-3-1-6-1-9 1Z'
        : 'm12 3 9 5-9 5-9-5 9-5ZM3 12l9 5 9-5M3 16l9 5 9-5';

    return (
      <Heading {...props} className="research-heading">
        <svg className="research-heading-icon" aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
          <path d={icon} />
        </svg>
        <span>{children}</span>
      </Heading>
    );
  };
}

const researchComponents: Components = {
  ...components,
  h1: researchHeading('h1'),
  h2: researchHeading('h2'),
};

interface RichMarkdownProps {
  children: string;
  evidenceImages?: InlineImageRef[];
  research?: boolean;
  mermaid?: boolean;
}

export default function RichMarkdown({ children, evidenceImages = [], research = false, mermaid = false }: RichMarkdownProps) {
  const openFile = useContext(CrewFileLinks);
  const base = research ? researchComponents : components;
  const rendered: Components = { ...base };
  if (mermaid) rendered.pre = mermaidCodeBlock;
  if (openFile) {
    const Link = components.a as Exclude<Components['a'], string | undefined>;
    rendered.a = ({ href, children, ...props }) => {
      const path = href && localTextPath(href);
      return path
        ? <button type="button" className="crew-text-link" title={path} onClick={() => openFile(path)}>{children}</button>
        : <Link {...props} href={href}>{children}</Link>;
    };
  }
  if (evidenceImages.length) {
    rendered.img = ({ src, alt }) => {
      const image = evidenceImages.find(ref => ref.source === src || ref.source.replace(/\(/g, '%28').replace(/\)/g, '%29') === src);
      return image ? <div className="delivery-thumbnail"><InlineImages images={[image]} /></div> : alt ? <em>[imagem: {alt}]</em> : null;
    };
  }
  return <ReactMarkdown remarkPlugins={openFile ? [remarkGfm, remarkCrewTextLinks] : [remarkGfm]}
    rehypePlugins={[rehypeHighlight]} components={rendered}
    urlTransform={(url, key) => openFile && key === 'href' && localTextPath(url) ? url : defaultUrlTransform(url)}>
    {normalizeTables(children)}
  </ReactMarkdown>;
}
