import { useCallback, useEffect, useRef, useState } from 'react';
import { channelError } from './channels';
import { crew, crewReplyIsLater, type CrewDirectConversation, type CrewTask } from './crew';

type Navigation = { ids: string[]; botId: string | null; selected: string | null; lastByBot: Record<string, string> };
type Submission = { key: string; text: string; repo: string | null; revision: number };
type Draft = { text: string; repo: string | null; revision: number; submission?: Submission };
type Activity = { saving: boolean; error?: string };
type Catalog = { accountId: string; conversations: CrewDirectConversation[]; navigation: Navigation };

export type DirectComposer = {
  conversation: CrewDirectConversation;
  draft: Draft;
  saving: boolean;
  error?: string;
  updateText: (text: string) => void;
  updateRepo: (repo: string) => void;
  readScroll: () => number | null;
  saveScroll: (position: number | null) => void;
  send: (text: string, repo: string | null, retry?: boolean) => Promise<CrewTask>;
};

const navigationKey = (account: string) => `neo-crew-direct:${account}:tabs`;
const conversationKey = (account: string, id: string) => `neo-crew-direct:${account}:${id}`;
const emptyNavigation: Navigation = { ids: [], botId: null, selected: null, lastByBot: {} };
const emptyDraft: Draft = { text: '', repo: null, revision: 0 };

function read<T>(key: string, fallback: T): T {
  const value = localStorage.getItem(key);
  try { return value ? JSON.parse(value) as T : fallback; }
  catch { return fallback; }
}

export function useCrewDirectWorkspace(enabled: boolean) {
  const [catalog, setCatalog] = useState<Catalog>();
  const [error, setError] = useState('');
  const [revision, setRevision] = useState(0);
  const [activity, setActivity] = useState<Record<string, Activity>>({});
  const [, draftChanged] = useState(0);
  const requestVersion = useRef(0);
  const sending = useRef(new Set<string>());
  const reload = useCallback(() => {
    requestVersion.current += 1;
    setRevision((current) => current + 1);
  }, []);

  useEffect(() => {
    if (!enabled) return;
    let active = true;
    let timer: number;
    async function load() {
      const version = requestVersion.current;
      try {
        const { account_id: accountId, conversations } = await crew.directConversations();
        if (!active || version !== requestVersion.current) return;
        setCatalog((previous) => {
          const navigation = previous?.accountId === accountId ? previous.navigation
            : read(navigationKey(accountId), emptyNavigation);
          const botsByConversation = new Map(conversations.map(({ id, bot_id }) => [id, bot_id]));
          const ids = navigation.ids.filter((id) => botsByConversation.has(id));
          const botId = navigation.botId ?? botsByConversation.get(navigation.selected ?? '')
            ?? botsByConversation.get(ids[0]) ?? null;
          const selected = navigation.selected && ids.includes(navigation.selected) && botsByConversation.get(navigation.selected) === botId
            ? navigation.selected : ids.find((id) => botsByConversation.get(id) === botId) ?? null;
          return { accountId, conversations, navigation: { ...navigation, ids, botId, selected } };
        });
        setError('');
      } catch (failure) {
        if (active && version === requestVersion.current) setError(channelError(failure));
      } finally {
        if (active) timer = window.setTimeout(() => void load(), 3000);
      }
    }
    void load();
    return () => { active = false; window.clearTimeout(timer); };
  }, [enabled, revision]);

  const account = catalog?.accountId;
  const navigation = catalog?.navigation;
  useEffect(() => {
    if (account && navigation) localStorage.setItem(navigationKey(account), JSON.stringify(navigation));
  }, [account, navigation]);

  function open(conversation: CrewDirectConversation) {
    setCatalog((current) => {
      if (!current || current.accountId !== account) return current;
      const { navigation } = current;
      return {
        ...current,
        conversations: current.conversations.some((item) => item.id === conversation.id)
          ? current.conversations : [conversation, ...current.conversations],
        navigation: {
          ids: navigation.ids.includes(conversation.id) ? navigation.ids : [...navigation.ids, conversation.id],
          botId: conversation.bot_id,
          selected: conversation.id,
          lastByBot: { ...navigation.lastByBot, [conversation.bot_id]: conversation.id },
        },
      };
    });
  }

  function close(id: string) {
    setCatalog((current) => {
      if (!current) return current;
      const { navigation } = current;
      const ids = navigation.ids.filter((item) => item !== id);
      if (navigation.selected !== id) return { ...current, navigation: { ...navigation, ids } };
      const { botId } = navigation;
      const botConversationIds = new Set(current.conversations.filter((item) => item.bot_id === botId).map((item) => item.id));
      const botTabs = navigation.ids.filter((item) => botConversationIds.has(item));
      const index = botTabs.indexOf(id);
      const selected = botTabs[index + 1] ?? botTabs[index - 1] ?? null;
      return { ...current, navigation: {
        ...navigation, ids, selected, lastByBot: botId && selected
          ? { ...navigation.lastByBot, [botId]: selected } : navigation.lastByBot,
      } };
    });
  }

  async function create(botId: string, contextId: string | null) {
    const conversation = await crew.createDirectConversation(botId, contextId);
    open(conversation);
    reload();
  }

  async function rename(id: string, title: string) {
    const result = await crew.renameDirectConversation(id, title);
    setCatalog((current) => current && current.accountId === account ? {
      ...current, conversations: current.conversations.map((item) => item.id === id ? { ...item, title: result.title } : item),
    } : current);
    reload();
  }

  const conversations = catalog?.conversations ?? [];
  const openTabs = (navigation?.ids ?? []).flatMap((id) => {
    const conversation = conversations.find((item) => item.id === id);
    return conversation ? [conversation] : [];
  });
  const activeBotId = navigation?.botId;
  const tabs = openTabs.filter((tab) => tab.bot_id === activeBotId);
  const selected = tabs.find((tab) => tab.id === navigation?.selected);

  function conversationForBot(botId: string) {
    const lastId = navigation?.lastByBot[botId];
    return openTabs.find((item) => item.id === lastId)
      ?? openTabs.find((item) => item.bot_id === botId)
      ?? conversations.find((item) => item.id === lastId)
      ?? conversations.find((item) => item.bot_id === botId);
  }

  function selectBot(botId: string) {
    const conversation = conversationForBot(botId);
    if (conversation) {
      open(conversation);
      return true;
    }
    setCatalog((current) => current && current.accountId === account ? {
      ...current, navigation: { ...current.navigation, botId, selected: null },
    } : current);
    return false;
  }

  function isUnread(conversation: CrewDirectConversation) {
    if (!account || !conversation.last_reply_at) return false;
    const previous = localStorage.getItem(`${conversationKey(account, conversation.id)}:seen`);
    return !previous || crewReplyIsLater(conversation.last_reply_at, previous);
  }

  const markSeen = useCallback((id: string, at: string) => {
    if (!account) return;
    const key = `${conversationKey(account, id)}:seen`;
    const previous = localStorage.getItem(key);
    if (previous && !crewReplyIsLater(at, previous)) return;
    localStorage.setItem(key, at);
    draftChanged((version) => version + 1);
  }, [account]);

  function composer(conversation: CrewDirectConversation): DirectComposer | undefined {
    if (!account) return;
    const key = conversationKey(account, conversation.id);
    const readDraft = () => read(key, emptyDraft);
    const saveDraft = (draft: Draft) => {
      localStorage.setItem(key, JSON.stringify(draft));
      draftChanged((version) => version + 1);
    };
    const update = (patch: Partial<Pick<Draft, 'text' | 'repo'>>) => {
      const draft = readDraft();
      saveDraft({ ...draft, ...patch, revision: draft.revision + 1 });
    };
    async function send(text: string, repo: string | null, retry = false) {
      if (sending.current.has(key)) throw new Error('Envio em andamento.');
      const draft = readDraft();
      const previous = draft.submission;
      const submission = previous && (retry || (previous.text === text && previous.repo === repo))
        ? previous : { key: crypto.randomUUID(), text, repo, revision: draft.revision };
      saveDraft({ ...draft, submission });
      sending.current.add(key);
      setActivity((current) => ({ ...current, [key]: { saving: true } }));
      try {
        const task = await crew.sendDirectConversation(conversation.id, submission.text, submission.key, submission.repo);
        const latest = readDraft();
        if (latest.submission?.key === submission.key) {
          saveDraft({ ...latest, submission: undefined, text: latest.revision === submission.revision ? '' : latest.text });
        }
        setActivity((current) => ({ ...current, [key]: { saving: false } }));
        reload();
        return task;
      } catch (failure) {
        setActivity((current) => ({ ...current, [key]: { saving: false, error: channelError(failure) } }));
        throw failure;
      } finally {
        sending.current.delete(key);
      }
    }
    return {
      conversation, draft: readDraft(), saving: activity[key]?.saving ?? false, error: activity[key]?.error,
      updateText: (text) => update({ text }), updateRepo: (repo) => update({ repo }),
      readScroll: () => read<number | null>(`${key}:scroll`, null),
      saveScroll: (position) => localStorage.setItem(`${key}:scroll`, JSON.stringify(position)),
      send,
    };
  }

  return { conversations, openTabs, tabs, selected, activeBotId, ready: !!catalog, error, open, close, create, rename, reload, selectBot,
    composer, conversationForBot, isUnread, markSeen };
}
