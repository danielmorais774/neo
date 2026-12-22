import { useRef, useState, type FormEvent } from 'react';
import { channelError } from '../lib/channels';
import { crew, type CrewAgent, type CrewDomain, type CrewMessageRef, type CrewTask } from '../lib/crew';
import CrewIconButton, { CrewCopyButton } from './CrewIconButton';
import CrewTaskCard from './CrewTaskCard';
import DesktopIcon from './DesktopIcon';
import { TextArea } from './CrewFormControls';

export default function CrewMessageActions({
  reference, roomId, threadId, asides, agents, repos, repo, onReply, onAside, onPromote, onDetails,
}: {
  reference: CrewMessageRef; roomId: string; threadId: string; asides: CrewTask[];
  agents: CrewAgent[]; repos: CrewDomain['repos']; repo: string;
  onReply?: (reference: CrewMessageRef) => void;
  onAside: (task: CrewTask) => void;
  onPromote: (id: string, promotedAt: string) => void;
  onDetails?: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [asking, setAsking] = useState(false);
  const [draft, setDraft] = useState('');
  const [busy, setBusy] = useState(false);
  const [promoting, setPromoting] = useState<string>();
  const [error, setError] = useState('');
  const submission = useRef<string | null>(null);
  const askButton = useRef<HTMLButtonElement>(null);

  async function send(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!draft.trim() || busy) return;
    setBusy(true);
    setError('');
    try {
      const key = submission.current ??= crypto.randomUUID();
      const task = await crew.sendChat(roomId, draft.trim(), key, null, null, repo || null,
        { thread_id: threadId, aside_of: reference.id });
      onAside(task);
      setDraft('');
      setAsking(false);
      askButton.current?.focus();
      submission.current = null;
    } catch (cause) {
      setError(channelError(cause));
    } finally {
      setBusy(false);
    }
  }

  async function promote(id: string) {
    setPromoting(id);
    setError('');
    try {
      const result = await crew.promoteAside(roomId, threadId, id);
      onPromote(id, result.aside_promoted_at);
    } catch (cause) {
      setError(channelError(cause));
    } finally {
      setPromoting(undefined);
    }
  }

  return <div className="crew-message-actions">
    <div className="crew-message-actions-row" role="group" aria-label={`Ações da mensagem de ${reference.name}`}>
      {onReply && <CrewIconButton icon="reply" label="Responder" onClick={() => onReply(reference)} />}
      <CrewIconButton ref={askButton} icon="question" label="Tirar dúvida" aria-expanded={asking && open} onClick={() => {
        setError('');
        setOpen(true);
        setAsking(true);
      }} />
      {onDetails && <CrewIconButton icon="numbered" label="Ver detalhes" onClick={onDetails} />}
      <CrewCopyButton text={reference.text} />
    </div>
    {(asking || asides.length > 0) && <details className="crew-asides" open={open}
      onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary><DesktopIcon name="question" size={14} />
        {asides.length === 0 ? 'Dúvida avulsa' : asides.length === 1 ? '1 dúvida avulsa' : `${asides.length} dúvidas avulsas`}
        <DesktopIcon name="chevron" size={12} />
      </summary>
      {open && <div className="crew-aside-content">
        {asides.map((task) => <div className="crew-aside-turn" key={task.id}>
          <div className="crew-bubble">{task.request}</div>
          {task.aside_promoted_at ? <small className="crew-message-author">Trazida para a conversa</small> :
            <CrewTaskCard task={task} repos={repos} agents={agents} live={[]} canApprove={false}
              onAsidePromote={() => void promote(task.id)} promotingAside={promoting !== undefined} />}
        </div>)}
        {asking && <form className="crew-aside-form" onSubmit={(event) => void send(event)}>
          <TextArea label="Dúvida avulsa" hideLabel compact placeholder="Sua dúvida…" autoFocus rows={1} maxLength={20000} value={draft} disabled={busy}
            onChange={(event) => { setDraft(event.target.value); submission.current = null; }} />
          <CrewIconButton icon="close" label="Cancelar dúvida" disabled={busy}
            onClick={() => { setAsking(false); setError(''); askButton.current?.focus(); }} />
          <CrewIconButton type="submit" icon="send" label={busy ? 'Enviando dúvida…' : 'Enviar dúvida'}
            className="crew-icon-primary" disabled={!draft.trim() || busy} />
        </form>}
        {error && <p role="alert" className="crew-error">{error}</p>}
      </div>}
    </details>}
  </div>;
}
