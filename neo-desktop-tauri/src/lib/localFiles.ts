// A bolha usa caminhos locais citados na resposta para mostrar cartões do Finder.
// Também aceita o marcador `[[FILE:/caminho/absoluto]]` com legenda opcional.
//
// É o par do botão de download do catálogo: aquele traz um arquivo GERADO NO
// SANDBOX para a máquina; este aponta um arquivo que JÁ ESTÁ nela (o vídeo do
// YouTube baixado pelo yt-dlp do Mac, session-3ed86282). Legenda opcional após `|`.

import { fromMarkdown } from 'mdast-util-from-markdown';
import type { RootContent } from 'mdast';
import { codeLookup } from './codeSpans';

export interface LocalFileRef {
  /** Caminho absoluto (ou `~/…`) no disco do usuário. */
  path: string;
  /** Legenda opcional escrita após `|`. */
  caption?: string;
  /** A bolha só mostra o cartão quando o arquivo inferido é confirmado no disco. */
  inferred?: true;
}

export interface ExtractedLocalFiles {
  /** Texto sem os marcadores, pronto para o markdown. */
  text: string;
  /** Arquivos citados, com prioridade para os marcadores explícitos. */
  files: LocalFileRef[];
}

// Caixa e espaços em volta de FILE/`:` tolerados, como no `[[IMAGE:…]]`. A
// diferença: o corpo vai até o `]]`, não até o primeiro `]`, porque o yt-dlp põe
// o id entre colchetes no nome (`taca-lê pau … [nRuiacgrY0w].mp4`). Em troca,
// o corpo não atravessa linha: um marcador sem fechamento morre no fim da
// linha em vez de engolir o resto da resposta.
const BODY = String.raw`((?:[^\]\n]|\](?!\]))*?)`;
const MARKER_RE = new RegExp(String.raw`\[\[\s*FILE\s*:\s*` + BODY + String.raw`\s*\]\]`, 'gi');
const DANGLING_RE = /\[\[\s*FILE\s*:(?:[^\]\n]|\](?!\]))*$/gim;

/** Caminho do sandbox do cérebro (container na VPS), não do disco do usuário. */
export function isSandboxPath(path: string): boolean {
  return /^\/workspace(\/|$)/.test(path.trim());
}

/** Caminho absoluto ou `~/…`: o único formato que o cartão sabe conferir no disco. */
export function isLocalPath(path: string): boolean {
  return /^(\/|~\/)/.test(path.trim());
}

function parseMarkerBody(body: string): LocalFileRef | null {
  const raw = (body || '').trim();
  if (!raw) return null;
  const pipe = raw.indexOf('|');
  const path = (pipe >= 0 ? raw.slice(0, pipe) : raw).trim().replace(/^["'`]|["'`]$/g, '');
  const caption = pipe >= 0 ? raw.slice(pipe + 1).trim() : '';
  if (!path) return null;
  return { path, caption: caption || undefined };
}

function inferredPath(text: string): string | null {
  const path = text.trim();
  return isLocalPath(path) && !path.startsWith('//')
    && !isSandboxPath(path) && !/\p{Cc}/u.test(path) ? path : null;
}

function pathFromLink(url: string): string | null {
  if (!isLocalPath(url)) return null;
  try {
    return inferredPath(decodeURIComponent(url));
  } catch {
    return inferredPath(url);
  }
}

function inferFilesFromMarkdown(text: string, files: LocalFileRef[], seen: Set<string>): void {
  if (!text.includes('/')) return;
  const definitions = new Map<string, string>();
  const citations: Array<() => string | null> = [];

  const visit = (node: RootContent) => {
    switch (node.type) {
      case 'definition':
        if (!definitions.has(node.identifier)) definitions.set(node.identifier, node.url);
        return;
      case 'link':
        citations.push(() => pathFromLink(node.url));
        return;
      case 'linkReference':
        citations.push(() => pathFromLink(definitions.get(node.identifier) ?? ''));
        return;
      case 'inlineCode':
        citations.push(() => inferredPath(node.value));
        return;
      case 'paragraph': {
        const [child] = node.children;
        if (node.children.length === 1 && child?.type === 'text') {
          citations.push(() => inferredPath(child.value));
          return;
        }
        break;
      }
    }
    if ('children' in node) node.children.forEach(visit);
  };

  fromMarkdown(text).children.forEach(visit);
  for (const getPath of citations) {
    const path = getPath();
    if (!path || seen.has(path)) continue;
    seen.add(path);
    files.push({ path, inferred: true });
  }
}

/**
 * Separa os marcadores do texto e reúne os arquivos locais para os cartões.
 * Em respostas do Neo, também extrai caminhos locais citados no Markdown.
 */
export function extractLocalFiles(content: string, inferFromMarkdown = false): ExtractedLocalFiles {
  if (!content.includes('[[') && !inferFromMarkdown) return { text: content, files: [] };

  // Marcador que começa dentro de código (`inline` ou bloco) é citação: fica no
  // texto como o modelo escreveu (ver lib/codeSpans.ts).
  const inCode = codeLookup(content);
  const files: LocalFileRef[] = [];
  const seen = new Set<string>();
  let removed = false;
  let text = content.replace(MARKER_RE, (all: string, body: string, offset: number) => {
    if (inCode(offset)) return all;
    removed = true;
    const ref = parseMarkerBody(body);
    // `/workspace/…` é o sandbox da VPS: nunca existe neste disco, e o arquivo
    // já chega pelo botão de download do catálogo. Sem cartão (seria sempre
    // "Não achei o arquivo"); o neo-core já tira o marcador, isto cobre o
    // histórico salvo antes disso.
    // Idem para o que nem é caminho (o `[[FILE:<file_id>]]` da session-b4708de0).
    if (ref && (isSandboxPath(ref.path) || !isLocalPath(ref.path))) return '';
    if (ref && !seen.has(ref.path)) {
      seen.add(ref.path);
      files.push(ref);
    }
    return '';
  });

  const inCodeNow = removed ? codeLookup(text) : inCode;
  let dangling = false;
  text = text.replace(DANGLING_RE, (all: string, offset: number) => {
    if (inCodeNow(offset)) return all;
    dangling = true;
    return '';
  });

  if (inferFromMarkdown) inferFilesFromMarkdown(text, files, seen);
  if (removed || dangling) {
    text = text
      .split('\n')
      .map((line) => line.replace(/[ \t]+$/, ''))
      .filter((line, idx, arr) => line.trim() !== '' || (idx > 0 && arr[idx - 1].trim() !== ''))
      .join('\n')
      .trim();
  }

  return { text, files };
}

/** Só o texto, sem marcadores — para TTS/legenda (o caminho não é falado). */
export function stripLocalFileMarkers(content: string): string {
  return extractLocalFiles(content).text;
}

/** "Finder" no Mac, "Explorer" no Windows: o nome que a pessoa reconhece. */
export function fileManagerName(platform: string = navigator.platform || ''): string {
  const p = platform.toLowerCase();
  if (p.includes('mac')) return 'Finder';
  if (p.includes('win')) return 'Explorer';
  return 'gerenciador de arquivos';
}
