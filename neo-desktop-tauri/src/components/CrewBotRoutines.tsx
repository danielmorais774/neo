import { useEffect, useState } from 'react';
import type { CrewAgent, CrewRoom } from '../lib/crew';
import { scopeName } from './crewBotDraft';
import DesktopIcon from './DesktopIcon';
import { SelectInput, Switch, TextArea, TextInput } from './CrewFormControls';

export interface CrewRoutineDraft {
  name: string;
  request: string;
  schedule_kind: 'once' | 'interval' | 'cron';
  schedule_expr: string;
  timezone: string;
  source: 'none' | 'room';
  room_id: string;
  condition: 'always' | 'mac_online';
  enabled: boolean;
}

export interface CrewRoutine extends CrewRoutineDraft {
  id: string;
  next_run_at: string | null;
  last_status: string;
  paused_reason: string;
}

export interface CrewRoutineHistory {
  id: string;
  status: string;
  result: string | null;
  room_id: string;
  fire_at: string;
  crew_task_id: string | null;
}

export interface CrewPublication {
  room_id: string;
  revision: number;
  current_revision: number;
  include_instructions: boolean;
  profile: {
    name: string;
    handle: string;
    provider: string;
    alias: string;
    title?: string;
    description?: string;
    avatar?: string;
    color?: string;
    instructions?: string;
  };
}

export interface CrewBotAutomationApi {
  routines: (botId: string) => Promise<{ routines: CrewRoutine[] }>;
  createRoutine: (botId: string, data: CrewRoutineDraft) => Promise<CrewRoutine>;
  editRoutine: (botId: string, id: string, data: CrewRoutineDraft | { enabled: boolean }) => Promise<CrewRoutine>;
  deleteRoutine: (botId: string, id: string) => Promise<{ ok: boolean }>;
  routineHistory: (botId: string, id: string) => Promise<{ history: CrewRoutineHistory[] }>;
  publications: (botId: string) => Promise<{ publications: CrewPublication[] }>;
  publishBot: (botId: string, roomId: string, data: { revision: number; include_instructions: boolean }) => Promise<CrewPublication>;
  revokeBot: (botId: string, roomId: string) => Promise<{ ok: boolean }>;
}

const draftDefault: CrewRoutineDraft = {
  name: '', request: '', schedule_kind: 'interval', schedule_expr: '', timezone: 'America/Fortaleza',
  source: 'none', room_id: '', condition: 'always', enabled: false,
};

const statuses: Record<string, string> = {
  queued: 'Na fila', starting: 'Iniciando', running: 'Em andamento', unknown: 'Aguardando o Mac',
  completed: 'Enviado à sala', delivered: 'Entregue', failed: 'Falhou', timeout: 'Prazo esgotado',
  partial: 'Resultado parcial', cancelled: 'Cancelado', deleted: 'Histórico excluído',
};

const dateTime = (value: string) => new Intl.DateTimeFormat('pt-BR', {
  dateStyle: 'short', timeStyle: 'short',
}).format(new Date(value));

function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function run(action: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    setError('');
    try { await action(); }
    catch (reason) { setError(String(reason)); }
    finally { setBusy(false); }
  }
  return { busy, error, setError, run };
}

function useLoad<T>(load: () => Promise<T>, apply: (value: T) => void, setError: (error: string) => void) {
  const [loading, setLoading] = useState(true);
  useEffect(() => {
    let current = true;
    load().then((value) => { if (current) apply(value); })
      .catch((reason: unknown) => { if (current) setError(String(reason)); })
      .finally(() => { if (current) setLoading(false); });
    return () => { current = false; };
    // A carga roda uma vez por bot; as funções chegam novas a cada render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return loading;
}

export default function CrewBotRoutines({ bot, rooms, api }: {
  bot: CrewAgent;
  rooms: CrewRoom[];
  api: CrewBotAutomationApi;
}) {
  const [routines, setRoutines] = useState<CrewRoutine[]>([]);
  const [publications, setPublications] = useState<CrewPublication[]>([]);
  const { busy, error, setError, run } = useAction();
  const loading = useLoad(() => Promise.all([api.routines(bot.id), api.publications(bot.id)]), ([items, shared]) => {
    setRoutines(items.routines);
    setPublications(shared.publications);
  }, setError);
  const [edit, setEdit] = useState<{ id?: string; draft: CrewRoutineDraft }>();
  const [expanded, setExpanded] = useState<{ id: string; records: CrewRoutineHistory[] }>();

  function update<K extends keyof CrewRoutineDraft>(field: K, value: CrewRoutineDraft[K]) {
    setEdit((current) => current && ({ ...current, draft: { ...current.draft, [field]: value } }));
  }

  function replaceRoutine(saved: CrewRoutine) {
    setRoutines((current) => current.some((item) => item.id === saved.id)
      ? current.map((item) => item.id === saved.id ? saved : item)
      : [saved, ...current]);
  }

  const eligible = rooms.filter((room) => publications.some((item) => item.room_id === room.id)
    || (room.settings.bot_ids ? room.settings.bot_ids.includes(bot.id) : bot.spec.chat_instructions === undefined));

  return <div className="crew-bot-screen-stack crew-bot-automation">
    <p className="crew-bot-lead">Tarefas que o bot executa sozinho e entrega numa sala, uma vez ou em intervalos.</p>
    {loading ? <p role="status" className="crew-bot-empty">Carregando rotinas…</p> : <>
      {routines.length === 0 && !edit && <p className="crew-bot-empty">Nenhuma rotina configurada.</p>}
      {routines.length > 0 && <ul className="crew-bot-cards">{routines.map((routine) => <li key={routine.id} className="crew-bot-card">
        <div className="crew-bot-card-head">
          <strong>{routine.name}</strong>
          <span className={`crew-bot-pill${routine.enabled ? ' crew-bot-pill--on' : ''}`}>{routine.enabled ? 'Ativa' : 'Pausada'}</span>
        </div>
        <p>{scopeName(routine.room_id, rooms)}
          {routine.next_run_at ? ' · Próxima execução ' + dateTime(routine.next_run_at)
            : routine.paused_reason ? ' · ' + routine.paused_reason : ''}
          {routine.last_status ? ' · ' + (statuses[routine.last_status] ?? routine.last_status) : ''}</p>
        <div className="crew-bot-card-actions">
          <button className="crew-secondary" type="button" disabled={busy} onClick={() => void run(async () => {
            replaceRoutine(await api.editRoutine(bot.id, routine.id, { enabled: !routine.enabled }));
          })}>{routine.enabled ? 'Pausar' : 'Ativar'}</button>
          <button className="crew-secondary" type="button" disabled={busy} onClick={() => {
            const { id, name, request, schedule_kind, schedule_expr, timezone, source, room_id, condition, enabled } = routine;
            setEdit({ id, draft: { name, request, schedule_kind, schedule_expr, timezone, source, room_id, condition, enabled } });
          }}>Editar</button>
          <button className="crew-secondary" type="button" disabled={busy} aria-expanded={expanded?.id === routine.id} onClick={() => {
            if (expanded?.id === routine.id) setExpanded(undefined);
            else void run(async () => {
              const { history } = await api.routineHistory(bot.id, routine.id);
              setExpanded({ id: routine.id, records: history });
            });
          }}>{expanded?.id === routine.id ? 'Fechar histórico' : 'Histórico'}</button>
        </div>
        {expanded?.id === routine.id && (expanded.records.length
          ? <ul className="crew-room-list">{expanded.records.map((item) => <li key={item.id}><span>
            {dateTime(item.fire_at)} · {statuses[item.status] ?? item.status}
            {item.result && <small>{item.result}</small>}
          </span></li>)}</ul> : <p>Nenhum disparo registrado.</p>)}
      </li>)}</ul>}
      {!edit && <button type="button" className="crew-secondary crew-bot-add" disabled={busy || eligible.length === 0}
        onClick={() => setEdit({ draft: { ...draftDefault, room_id: eligible[0]?.id ?? '' } })}>
        <DesktopIcon name="plus" size={15} /> Nova rotina
      </button>}
      {!eligible.length && <p className="crew-bot-hint">Adicione o bot a uma sala para configurar uma rotina.</p>}
      {edit && <fieldset className="crew-room-fields crew-bot-card" disabled={busy}>
        <legend className="crew-bot-card-title">{edit.id ? 'Editar rotina' : 'Nova rotina'}</legend>
        <TextInput label="Nome da rotina" maxLength={160} value={edit.draft.name} onChange={(e) => update('name', e.target.value)} />
        <TextArea label="Tarefa" rows={3} maxLength={4000} value={edit.draft.request}
          onChange={(e) => update('request', e.target.value)} />
        <SelectInput label="Entregar na sala" value={edit.draft.room_id} onChange={(e) => update('room_id', e.target.value)}>
          {!eligible.some((room) => room.id === edit.draft.room_id) && <option value="">Escolher sala</option>}
          {eligible.map((room) => <option value={room.id} key={room.id}>{room.name}</option>)}
        </SelectInput>
        <SelectInput label="Fonte" value={edit.draft.source}
          onChange={(e) => update('source', e.target.value as CrewRoutineDraft['source'])}>
          <option value="none">Apenas a tarefa</option><option value="room">Instruções e memórias autorizadas da sala</option>
        </SelectInput>
        <SelectInput label="Frequência" value={edit.draft.schedule_kind} onChange={(e) => {
          update('schedule_kind', e.target.value as CrewRoutineDraft['schedule_kind']);
          update('schedule_expr', '');
        }}>
          <option value="once">Uma vez</option><option value="interval">Por intervalo</option><option value="cron">Cron</option>
        </SelectInput>
        <TextInput label={edit.draft.schedule_kind === 'once' ? 'Data e hora' : edit.draft.schedule_kind === 'interval' ? 'Intervalo' : 'Expressão cron'}
          maxLength={160} type={edit.draft.schedule_kind === 'once' ? 'datetime-local' : 'text'}
          placeholder={edit.draft.schedule_kind === 'interval' ? 'Ex.: 1h' : 'Ex.: 0 9 * * 1-5'}
          value={edit.draft.schedule_expr} onChange={(e) => update('schedule_expr', e.target.value)} />
        <TextInput label="Fuso horário" maxLength={64} value={edit.draft.timezone} onChange={(e) => update('timezone', e.target.value)} />
        <SelectInput label="Condição" value={edit.draft.condition}
          onChange={(e) => update('condition', e.target.value as CrewRoutineDraft['condition'])}>
          <option value="always">A cada horário</option><option value="mac_online">Mac pareado online</option>
        </SelectInput>
        <div className="crew-bot-card-actions">
          {edit.id && <button type="button" className="crew-secondary crew-bot-danger" onClick={() => void run(async () => {
            if (!edit.id) return;
            await api.deleteRoutine(bot.id, edit.id);
            setRoutines((current) => current.filter((item) => item.id !== edit.id));
            setEdit(undefined);
          })}>Excluir</button>}
          <span className="crew-bot-spacer" />
          <button type="button" className="crew-secondary" onClick={() => setEdit(undefined)}>Cancelar</button>
          <button type="button" className="crew-primary" disabled={
            !edit.draft.name.trim() || !edit.draft.request.trim() || !edit.draft.schedule_expr.trim()
            || !edit.draft.timezone.trim() || !eligible.some((room) => room.id === edit.draft.room_id)
          } onClick={() => void run(async () => {
            replaceRoutine(edit.id ? await api.editRoutine(bot.id, edit.id, edit.draft)
              : await api.createRoutine(bot.id, edit.draft));
            setEdit(undefined);
          })}>Salvar rotina</button>
        </div>
      </fieldset>}
    </>}
    {error && <p role="alert" className="crew-error">{error}</p>}
  </div>;
}

export function CrewBotSharing({ bot, rooms, api, onPublicationsChange }: {
  bot: CrewAgent;
  rooms: CrewRoom[];
  api: CrewBotAutomationApi;
  onPublicationsChange?: () => void;
}) {
  const [publications, setPublications] = useState<CrewPublication[]>([]);
  const { busy, error, setError, run } = useAction();
  const loading = useLoad(() => api.publications(bot.id), (shared) => setPublications(shared.publications), setError);
  const [sharing, setSharing] = useState<{ roomId: string; instructions: boolean }>({ roomId: '', instructions: false });

  const revision = bot.spec.profile_revision ?? 0;
  const publishedHere = publications.find((item) => item.room_id === sharing.roomId);

  return <div className="crew-bot-screen-stack crew-bot-automation">
    <p className="crew-bot-lead">Publique uma revisão do perfil numa sala para os participantes conversarem com o bot.</p>
    {loading ? <p role="status" className="crew-bot-empty">Carregando salas publicadas…</p> : <>
      {publications.length > 0 && <section className="crew-bot-block">
        <header><h3>Publicado em</h3><small>{publications.length}</small></header>
        <ul className="crew-bot-rows">{publications.map((item) => <li key={item.room_id}>
          <DesktopIcon name="rooms" size={16} />
          <span><strong>{scopeName(item.room_id, rooms)}</strong>
            <small>Revisão {item.revision}{item.revision !== revision ? ' · perfil atualizado depois' : ''}
              {item.include_instructions ? ' · com instruções' : ''}</small></span>
          <button type="button" className="crew-secondary" disabled={busy}
            onClick={() => setSharing({ roomId: item.room_id, instructions: item.include_instructions })}>Gerenciar</button>
        </li>)}</ul>
      </section>}
      <section className="crew-bot-block">
        <header><h3>{publishedHere ? 'Gerenciar publicação' : 'Publicar numa sala'}</h3></header>
        <fieldset className="crew-room-fields" disabled={busy}>
          <SelectInput label="Sala" value={sharing.roomId} onChange={(e) => {
            const roomId = e.target.value;
            setSharing({ roomId, instructions: publications.find((item) => item.room_id === roomId)?.include_instructions ?? false });
          }}>
            <option value="">Escolher sala</option>
            {rooms.map((room) => <option value={room.id} key={room.id}>{room.name}
              {publications.some((item) => item.room_id === room.id) ? ' · publicado' : ''}</option>)}
          </SelectInput>
          {sharing.roomId && <>
            <Switch label="Publicar as instruções" description="Os participantes da sala poderão ler o AGENT.md publicado."
              checked={sharing.instructions} onChange={(e) => setSharing({ ...sharing, instructions: e.target.checked })} />
            {publishedHere && <details className="crew-room-details">
              <summary>Ver revisão publicada {publishedHere.revision}</summary>
              <div className="crew-room-detail-content">
                <strong>{publishedHere.profile.name}</strong>
                {publishedHere.profile.title && <p>{publishedHere.profile.title}</p>}
                {publishedHere.profile.description && <p>{publishedHere.profile.description}</p>}
                {publishedHere.profile.instructions && <pre className="crew-bot-published-md">{publishedHere.profile.instructions}</pre>}
              </div>
            </details>}
            <div className="crew-bot-card-actions">
              {publishedHere && <button className="crew-secondary crew-bot-danger" type="button" onClick={() => void run(async () => {
                await api.revokeBot(bot.id, sharing.roomId);
                setPublications((current) => current.filter((item) => item.room_id !== sharing.roomId));
                setSharing({ ...sharing, instructions: false });
                onPublicationsChange?.();
              })}>Revogar</button>}
              <span className="crew-bot-spacer" />
              <button className="crew-primary" type="button" disabled={!!publishedHere
                && publishedHere.revision === revision && publishedHere.include_instructions === sharing.instructions}
                onClick={() => void run(async () => {
                  const saved = await api.publishBot(bot.id, sharing.roomId, { revision, include_instructions: sharing.instructions });
                  setPublications((current) => [...current.filter((item) => item.room_id !== saved.room_id), saved]);
                  onPublicationsChange?.();
                })}>{publishedHere ? 'Publicar revisão' : 'Publicar na sala'}</button>
            </div>
          </>}
        </fieldset>
      </section>
    </>}
    {error && <p role="alert" className="crew-error">{error}</p>}
  </div>;
}
