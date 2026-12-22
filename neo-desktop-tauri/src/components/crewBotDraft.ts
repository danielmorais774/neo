import { useEffect, useRef, useState } from 'react';
import {
  crew, crewChatProvider,
  type CrewAgent, type CrewBotAccess, type CrewBotProfile, type CrewBotProvider, type CrewModelChoice, type CrewRoom,
} from '../lib/crew';

export const DEFAULT_ACCESS: CrewBotAccess = { memory_policy: 'inherit', memories: [], sources: [], allow_zion: true, allow_repo: true };

export const MEMORY_POLICIES: { value: CrewBotAccess['memory_policy']; label: string; detail: string }[] = [
  { value: 'inherit', label: 'Automática', detail: 'Usa a memória da sala quando ela estiver ligada. Nas conversas diretas, fica sem memória.' },
  { value: 'bot', label: 'Anotações do bot', detail: 'Usa só as anotações abaixo, cada uma no escopo escolhido.' },
  { value: 'room', label: 'Memória da sala', detail: 'Usa as notas de memória da sala em que o bot estiver.' },
  { value: 'off', label: 'Desligada', detail: 'Não recebe memória e não consulta o Zion.' },
];

export function scopeName(roomId: string | null, rooms: CrewRoom[]) {
  return roomId ? rooms.find((room) => room.id === roomId)?.name ?? 'Sala indisponível' : 'Conversas diretas';
}

export type CrewBotSection = 'profile' | 'model' | 'instructions' | 'memory' | 'sources' | 'permissions';

export function accessOf(value?: CrewBotAccess): CrewBotAccess {
  return { ...DEFAULT_ACCESS, ...value };
}

function initialProfile(bot?: CrewAgent): CrewBotProfile {
  return {
    title: bot?.spec.profile?.title ?? '',
    description: bot?.spec.profile?.description ?? '',
    instructions: bot?.spec.profile?.instructions ?? bot?.spec.chat_instructions ?? '',
    avatar: bot?.spec.profile?.avatar ?? null,
    avatar_file_id: bot?.spec.profile?.avatar_file_id,
    color: bot?.spec.profile?.color ?? null,
    models: bot?.spec.profile?.models,
    neo_identity: bot?.spec.profile?.neo_identity,
    access: bot?.spec.access,
  };
}

/** O que cada seção do painel edita, para marcar a seção alterada e salvar tudo de uma vez. */
function sectionValues(name: string, provider: CrewBotProvider, profile: CrewBotProfile): Record<CrewBotSection, unknown> {
  const access = accessOf(profile.access);
  return {
    profile: [name.trim(), profile.title, profile.description, profile.avatar, profile.avatar_file_id ?? null, profile.color],
    model: [provider, profile.models?.primary ?? null, profile.neo_identity ?? null],
    instructions: profile.instructions,
    memory: [access.memory_policy, access.memories],
    sources: access.sources,
    permissions: [access.allow_zion, access.allow_repo],
  };
}

interface DraftValues { name: string; provider: CrewBotProvider; profile: CrewBotProfile }
export type CrewBotSaveStatus = 'idle' | 'saving' | 'saved' | 'error';
/** Espera depois da última edição antes de gravar o perfil do bot. */
const AUTOSAVE_DELAY_MS = 700;

function changedSections(before: DraftValues, after: DraftValues) {
  const left = sectionValues(before.name, before.provider, before.profile);
  const right = sectionValues(after.name, after.provider, after.profile);
  return Object.fromEntries(Object.keys(right).map((key) => [key,
    JSON.stringify(right[key as CrewBotSection]) !== JSON.stringify(left[key as CrewBotSection])])) as Record<CrewBotSection, boolean>;
}

function problemOf({ name, profile }: DraftValues, instructionsLimit?: number): string {
  if (!name.trim()) return 'Dê um nome ao bot.';
  if (instructionsLimit && profile.instructions.length > instructionsLimit)
    return `As instruções passam de ${instructionsLimit.toLocaleString('pt-BR')} caracteres.`;
  if (accessOf(profile.access).memories.some((memory) => !memory.text.trim()))
    return 'Preencha ou remova a anotação de memória vazia.';
  return '';
}

/**
 * Rascunho do bot. Com `autosave`, cada edição válida é gravada sozinha depois de uma pausa curta;
 * as gravações saem uma por vez, sempre com a revisão devolvida pela anterior.
 */
export function useCrewBotDraft(bot?: CrewAgent, autosave?: { onSaved: (bot: CrewAgent) => void; instructionsLimit?: number }) {
  const [initial] = useState<DraftValues>(() => ({
    name: bot?.name ?? '', provider: (bot ? crewChatProvider(bot) : 'claude') as CrewBotProvider, profile: initialProfile(bot),
  }));
  const [name, setName] = useState(initial.name);
  const [provider, setProvider] = useState(initial.provider);
  const [profile, setProfile] = useState(initial.profile);
  const [saved, setSaved] = useState(initial);
  const [status, setStatus] = useState<CrewBotSaveStatus>('idle');
  const [saving, setSaving] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [avatarName, setAvatarName] = useState('');
  const [error, setError] = useState('');
  const latestBot = useRef(bot);
  const inFlight = useRef(false);
  const queued = useRef<DraftValues | null>(null);
  const pending = useRef<DraftValues | null>(null);
  const onSaved = useRef(autosave?.onSaved);

  const values: DraftValues = { name, provider, profile };
  const changed = changedSections(saved, values);
  const dirty = Object.values(changed).some(Boolean);
  const issue = problemOf(values, autosave?.instructionsLimit);
  const enabled = !!autosave && !!bot;

  useEffect(() => {
    if (bot && (bot.spec.profile_revision ?? 0) >= (latestBot.current?.spec.profile_revision ?? 0)) {
      latestBot.current = bot;
    }
  }, [bot]);

  async function persist(next: DraftValues) {
    if (inFlight.current) { queued.current = next; return; }
    const current = latestBot.current;
    if (!current) return;
    inFlight.current = true;
    pending.current = null;
    setStatus('saving');
    let failed = false;
    try {
      // Um bot sem acesso explícito só ganha acesso quando memória, fonte ou permissão mudam.
      const access = current.spec.access || JSON.stringify(accessOf(next.profile.access)) !== JSON.stringify(DEFAULT_ACCESS)
        ? next.profile.access : undefined;
      const updated = await crew.editBot(current, {
        ...next.profile, access, name: next.name.trim(),
        ...(next.provider !== crewChatProvider(current) ? { provider: next.provider } : {}),
      });
      latestBot.current = updated;
      setSaved(next);
      setError('');
      setStatus('saved');
      onSaved.current?.(updated);
    } catch (reason) {
      failed = true;
      setError(String(reason));
      setStatus('error');
    } finally {
      inFlight.current = false;
      const following = queued.current;
      queued.current = null;
      if (following && !failed) void persist(following);
    }
  }

  const valuesKey = JSON.stringify(values);
  const savedKey = JSON.stringify(saved);
  useEffect(() => {
    onSaved.current = autosave?.onSaved;
    if (!enabled || !dirty || issue) {
      pending.current = null;
      return;
    }
    const next = JSON.parse(valuesKey) as DraftValues;
    pending.current = next;
    const timer = window.setTimeout(() => void persist(next), AUTOSAVE_DELAY_MS);
    return () => window.clearTimeout(timer);
    // persist só lê refs e setters; os valores entram pela chave.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [enabled, dirty, issue, valuesKey, savedKey]);

  // Fechar o painel no meio da espera não perde a última edição.
  useEffect(() => () => {
    const next = pending.current;
    if (next) void persist(next);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function setField<K extends keyof CrewBotProfile>(field: K, value: CrewBotProfile[K]) {
    setProfile((current) => ({ ...current, [field]: value }));
  }

  function setAccess(update: (access: CrewBotAccess) => CrewBotAccess) {
    setProfile((current) => ({ ...current, access: update(accessOf(current.access)) }));
  }

  function selectModel(nextProvider: CrewBotProvider, choice: CrewModelChoice | null) {
    const previous = profile.models?.primary ?? null;
    if (nextProvider === provider && previous?.provider === choice?.provider &&
      previous?.model === choice?.model && previous?.effort === choice?.effort) return;
    setProvider(nextProvider);
    setField('models', choice ? { primary: choice, reserves: [], policy: 'off' } : null);
  }

  async function uploadAvatar() {
    setUploading(true);
    setError('');
    try {
      const api = window.electronAPI;
      const [path] = await api.pickAttachmentFiles();
      if (!path) return;
      if (!/\.(?:png|jpe?g|webp)$/i.test(path)) throw new Error('Escolha uma imagem PNG, JPEG ou WebP.');
      const file = await api.uploadAttachment(path);
      setAvatarName(file.name);
      setField('avatar_file_id', file.id);
    } catch (reason) {
      setError(String(reason));
      setStatus('error');
    } finally {
      setUploading(false);
    }
  }

  function removeAvatarImage() {
    setAvatarName('');
    setField('avatar_file_id', null);
  }

  /** Tenta de novo a última edição que falhou ao gravar. */
  function retry() {
    if (enabled && dirty && !issue) void persist(values);
  }

  /** Criação explícita, usada pelo diálogo Novo bot. */
  async function create(onCreated: (bot: CrewAgent) => void) {
    if (saving || uploading) return;
    const problem = problemOf(values);
    if (problem) { setError(problem); return; }
    setSaving(true);
    setError('');
    const access = changed.memory || changed.sources || changed.permissions ? profile.access : undefined;
    try {
      onCreated(await crew.createBot({ ...profile, access, name: name.trim(), provider }));
    } catch (reason) {
      setError(String(reason));
      setSaving(false);
    }
  }

  return {
    savedAvatarFileId: saved.profile.avatar_file_id, name, setName, provider, profile, setField, setAccess, selectModel,
    uploadAvatar, removeAvatarImage, avatarName, uploading, saving, error,
    changed, dirty, issue, status, retry, create,
  };
}

export type CrewBotDraft = ReturnType<typeof useCrewBotDraft>;
