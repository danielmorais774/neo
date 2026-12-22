import { invoke } from '@tauri-apps/api/core';

export interface TextDocument {
  id: string;
  path: string;
  text: string;
  revision: string;
}

export interface OpenTextDocument extends TextDocument {
  draft: string;
  previewRequest?: number;
  editedAt?: number;
  saving?: boolean;
  saved?: boolean;
  saveError?: string;
}

export type LoadTextDocument = () => Promise<TextDocument | null>;

export type UpdateTextDocuments = (update: (files: OpenTextDocument[]) => OpenTextDocument[]) => void;
export type UpdateRoomTextDocuments = (room: string, update: Parameters<UpdateTextDocuments>[0]) => void;

export function updateTextDocument(id: string, changes: Partial<OpenTextDocument>) {
  return (files: OpenTextDocument[]) => files.map((file) => file.id === id ? { ...file, ...changes } : file);
}

const TEXT_EXTENSION = /\.(?:md|markdown|txt|text)$/i;

export function textFileName(path: string) {
  return path.split(/[\\/]/).at(-1) || path;
}

export function isMarkdownFile(path: string) {
  return /\.(?:md|markdown)$/i.test(path);
}

export function localTextPath(href: string): string | undefined {
  if (href.startsWith('//')) return;
  let path = href.split(/[?#]/, 1)[0];
  if (/^file:/i.test(path)) {
    const uri = /^file:\/\/(?:localhost)?(\/.*)$/i.exec(path);
    if (!uri) return;
    path = uri[1];
  } else if (/^[a-z][a-z\d+.-]*:/i.test(path)) {
    return;
  }
  try {
    path = decodeURIComponent(path);
  } catch {
    // Inline code sometimes contains a literal percent sign in the name.
  }
  if (TEXT_EXTENSION.test(path)) return path;
}

export type OpenTextLink = (path: string) => void;
export const crewFiles = {
  open: (link?: { domain: string; repo?: string; path: string }) =>
    invoke<TextDocument | null>('crew_open_text', { link }),
  openPlanCopy: (id: string, name: string, text: string) =>
    invoke<TextDocument>('crew_open_plan_copy', { id, name, text }),
  openInVSCode: (id: string) => invoke<void>('crew_open_in_vscode', { id }),
  save: (id: string, revision: string, text: string) =>
    invoke<string>('crew_save_text', { id, revision, text }),
};
