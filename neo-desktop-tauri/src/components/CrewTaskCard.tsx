import { useEffect, useState } from 'react';
import type { ReactNode } from 'react';
import {
  crew, crewAvatarKind, crewChatProvider, crewProviderAvatar,
  type CrewAction, type CrewActivityRun, type CrewAgent, type CrewAvatarKind, type CrewBotProfile, type CrewDomain, type CrewMessageRef, type CrewPanelRun, type CrewReplyModel,
  type CrewRun, type CrewTask, type CrewReview, type CrewTaskWorkspace, type CrewWorkspace, type CrewFolderRead,
} from '../lib/crew';

import { CrewActionCard } from './CrewInbox';
import CrewAvatar from './CrewAvatar';
import CrewIconButton, { CrewCopyButton } from './CrewIconButton';
import CrewDialog, { CrewDialogActions } from './CrewDialog';
import CrewExecutionActivity, { CrewLiveTimer } from './CrewExecutionActivity';
import DesktopIcon from './DesktopIcon';
import RichMarkdown from './RichMarkdown';
import CrewCoordinatedDelivery from './CrewCoordinatedDelivery';
import CrewTaskResources, { CrewPinnedResources } from './CrewTaskResources';
import { CrewButton, ChoiceInput, SelectInput } from './CrewFormControls';

const STATUS: Record<string, string> = {
  proposed: 'Proposta', queued: 'Na fila', starting: 'Iniciando', running: 'Em execução', asking: 'Aguardando resposta',
  delivered: 'Entregue', partial: 'Entrega parcial', failed: 'Falhou',
  cancelled: 'Cancelada', unknown: 'Aguardando confirmação do Mac', candidate: 'Verificando entrega', reviewed: 'Revisão recebida', resumed: 'Sessão retomada', merged: 'Branch integrado',
  accepted: 'Despacho recebido', answer: 'Resposta recebida', tool_call: 'Ferramenta iniciada', consulted: 'Consulta respondida',
  tool_edit: 'Edição solicitada', tool_read: 'Leitura solicitada',
};

const ACTIVE = ['queued', 'starting', 'running', 'asking', 'unknown', 'candidate'];

function quotaTime(value: string) {
  return new Date(value).toLocaleString('pt-BR', {
    day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit', timeZoneName: 'short',
  });
}

type RelayDetailsProps = {
  relay: NonNullable<CrewTask['relay']>; request?: string | null;
  result?: { answer: string | null; reason: string | null } | null;
};

function RelayDetails({ relay, request, result, children }: RelayDetailsProps & { children?: ReactNode }) {
  const [open, setOpen] = useState(false);
  const received = result?.answer || result?.reason;
  return <div className="crew-relay-details" data-open={open}>
    <div className="crew-relay-row">
      {children}
      <div className="crew-message-tools" role="group" aria-label="Ações da mensagem">
        <button type="button" className="crew-message-tool" aria-expanded={open} aria-label="Detalhes do repasse"
          title="Detalhes do repasse" onClick={() => setOpen(!open)}>
          <DesktopIcon name="context" size={16} />
        </button>
      </div>
    </div>
    {open && <dl>
      {request && <div><dt>{relay.from} enviou para {relay.to}</dt><dd>{request}</dd></div>}
      {received && <div>
        <dt>{result?.answer ? `${relay.to} respondeu a ${relay.from}` : `Resultado da consulta a ${relay.to}`}</dt>
        <dd>{received}</dd>
      </div>}
    </dl>}
  </div>;
}

const replyTime = new Intl.DateTimeFormat('pt-BR', { hour: '2-digit', minute: '2-digit' });

export function CrewAgentReply({ agent, kind, text, relayDetails, profile, botId, model, actions, at, activity, children }: {
  agent: string; kind: CrewAvatarKind; text: string; relayDetails?: RelayDetailsProps | null; profile?: Partial<CrewBotProfile>;
  botId?: string; model?: CrewReplyModel | null; actions?: ReactNode; at?: string | null; activity?: CrewActivityRun[]; children?: ReactNode;
}) {
  const bubble = <div className="crew-bubble"><RichMarkdown mermaid>{text}</RichMarkdown></div>;
  const colorClass = profile?.color ? ` crew-bot-color--${profile.color}` : '';
  return <div className={`crew-message crew-message--agent${relayDetails ? ' crew-message--relay' : ''}${colorClass}`}>
    <CrewAvatar name={agent} kind={kind} profile={profile} botId={botId} size="small" />
    <div>
      <span className="crew-message-author">
        <strong title={model?.effort && model.effort !== 'default' ? `Esforço: ${model.effort}` : undefined}>{agent}</strong>
        {model?.model && (model.reserve || (model.model !== 'default' && model.model !== profile?.models?.primary?.model)) &&
          <small title={model.reserve ? 'O modelo principal estava indisponível' : undefined}>
            {' · '}{model.model}{model.reserve && ' · Reserva'}
          </small>}
        {at && <time dateTime={at}>{replyTime.format(new Date(at))}</time>}
      </span>
      {activity && <CrewExecutionActivity runs={activity} />}
      {relayDetails ? <RelayDetails {...relayDetails}>{bubble}</RelayDetails> : bubble}
      {children}
      {actions ?? <div className="crew-message-actions-row" role="group" aria-label={`Ações da mensagem de ${agent}`}>
        <CrewCopyButton text={text} />
      </div>}
    </div>
  </div>;
}

export default function CrewTaskCard({
  task, repos, workspace, canApprove, live, onResume, agent, direct, agents, replyActions, onReplyShown, onAsidePromote, promotingAside,
}: {
  task: CrewTask; repos: CrewDomain['repos']; canApprove: boolean; live: CrewAction[];
  workspace?: CrewWorkspace;
  onResume?: (id: string) => void;
  agent?: CrewAgent;
  direct?: CrewAgent;
  agents: CrewAgent[];
  replyActions?: (reference: CrewMessageRef) => ReactNode;
  onReplyShown?: (at: string) => void;
  onAsidePromote?: () => void;
  promotingAside?: boolean;
}) {
  const [repoName, setRepoName] = useState('');
  const [checked, setChecked] = useState<CrewReview>();
  const [selection, setSelection] = useState<CrewTaskWorkspace>({ edit: '', read: [] });
  const [reopened, setReopened] = useState<number>();
  const [assignment, setAssignment] = useState<CrewRun | null>(null);
  const [panel, setPanel] = useState<CrewPanelRun>();
  const [author, setAuthor] = useState<{ name: string; provider: string }>();
  const [submitted, setSubmitted] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [detail, setDetail] = useState<'activity' | 'diff' | 'merge'>();
  const [loadError, setLoadError] = useState('');
  const [diff, setDiff] = useState<string>();
  const [folderReads, setFolderReads] = useState<CrewFolderRead[]>([]);
  const [rereading, setRereading] = useState('');
  const [livePreview, setLivePreview] = useState<{ receipt: CrewFolderRead; text: string }>();
  const reportedStatus = panel?.status ?? assignment?.status ?? (submitted ? 'queued' : reopened ? 'proposed' : task.status);
  const activity = panel?.activity ?? assignment?.activity ?? [];
  const taskRequests = live.filter((item) => item.task_id === task.id
    || panel?.answers.some((answer) => answer.child_id === item.task_id));
  const questions = taskRequests.filter((item) => item.kind === 'question');
  const hasQuestion = questions.length > 0;
  const activeRuns = activity.filter((run) => !run.ended_at && ['running', 'starting', 'asking', 'unknown'].includes(run.status));
  const currentRun = activeRuns.findLast((run) => run.status === 'running') ?? activeRuns.at(-1);
  const status = reportedStatus === 'queued' && currentRun ? currentRun.status : reportedStatus;
  const visibleActivity = task.recipe === 'panel' && !panel?.reply_author && panel?.answers.some((opinion) => opinion.answer)
    ? activity.filter((run) => !panel.answers.some((opinion) => opinion.child_id === run.task_id && opinion.answer))
    : activity;
  const responder = author ?? agent;
  const activeNames = [...new Set(activeRuns.map((run) => run.name))].join(', ');
  const activityAuthors = task.recipe === 'panel'
    ? activeNames || direct?.name || (panel?.answers.length === 1 ? panel.answers[0].name : undefined)
    : currentRun?.name ?? direct?.name ?? responder?.name;
  const choices = task.requested_repo ? repos.filter((item) => item.name === task.requested_repo) : repos;
  const repo = choices.find((item) => item.name === repoName)?.name ?? choices[0]?.name;
  const active = ACTIVE.includes(status);
  const running = status === 'running';
  const withReview = task.recipe === 'build_review' || task.recipe === 'plan_phase';
  const resumed = task.recipe === 'resume';
  const consultation = task.recipe === 'consultation';
  const head = assignment?.result?.head_sha;
  const review = assignment?.result?.review;
  const answer = assignment?.result?.answer ?? assignment?.result?.reply;
  const pendingBots = panel?.answers.filter((opinion) => opinion.status === 'queued' && !opinion.quota
      && !activeRuns.some((run) => run.task_id === opinion.child_id))
    .map((opinion) => opinion.name ?? (opinion.provider === 'claude' ? 'Claude' : 'Codex'));
  const finished = ['delivered', 'merged'].includes(status);
  const delivery = finished && task.recipe !== 'panel';
  const localActions = finished && assignment && !resumed && !consultation;
  const hasActivity = !activity.length && !!assignment?.events.length;
  const canMerge = status === 'delivered' && review?.verdict === 'approve' && !!head && !assignment?.workspace;
  const replyAuthor = panel?.reply_author;
  const relayResult = panel?.consultation;
  const profileFor = (id?: string) => agents.find((member) => member.id === id)?.spec.profile;
  // A cara de quem respondeu vem do bot pelo id. O cérebro só entra quando o bot não é conhecido.
  const kindFor = (id: string | undefined, provider: string) => {
    const member = agents.find((item) => item.id === id);
    return member ? crewAvatarKind(member) : crewProviderAvatar(provider);
  };
  const responderKind = author ? crewProviderAvatar(author.provider) : agent ? crewAvatarKind(agent) : 'neo';
  const summaryAgent = direct ?? (agent && crewChatProvider(agent) === 'neo' ? agent : undefined);
  const summaryName = replyAuthor?.name ?? panel?.summary_author_name ?? summaryAgent?.name ?? 'Neo';
  const consultationFallback = status === 'partial' && !panel?.summary ? relayResult?.answer : null;
  const legacyConsultation = task.relay && !replyAuthor ? panel?.answers[0] : undefined;
  const relayDetails = task.relay && (panel?.forwarded_request || relayResult || legacyConsultation?.answer || legacyConsultation?.reason)
    ? { relay: task.relay, request: panel?.forwarded_request, result: relayResult ?? legacyConsultation } : null;
  const legacyRelayReply = !panel?.summary && legacyConsultation?.answer;
  const showControls = task.recipe !== 'panel' || active || taskRequests.length > 0 || !!error
    || !['delivered', 'partial'].includes(status) || !!panel?.reason || !!panel?.answers.some((opinion) => opinion.reason);

  const panelReply = !!(panel?.summary || consultationFallback || (!replyAuthor && panel?.answers.some((opinion) => opinion.answer)));
  const replyShown = panel ? ['delivered', 'partial'].includes(panel.status) && panelReply : delivery;

  useEffect(() => {
    if (replyShown && task.finished_at) onReplyShown?.(task.finished_at);
  }, [onReplyShown, replyShown, task.finished_at]);

  useEffect(() => {
    if (status === 'proposed' && !checked) return;
    let valid = true;
    let timer: number | undefined;
    async function load() {
      try {
        const result = await crew.execution(task.id);
        if (!valid) return;
        setLoadError('');
        setAssignment(result.assignment);
        if (result.panel) setPanel(result.panel);
        if (result.author) setAuthor(result.author);
      } catch {
        if (valid) setLoadError('Não foi possível carregar a execução.');
      } finally {
        if (valid && (active || checked)) timer = window.setTimeout(load, active ? 1000 : 2000);
      }
    }
    void load();
    return () => {
      valid = false;
      if (timer !== undefined) window.clearTimeout(timer);
    };
  }, [task.id, task.revision, status, active, checked]);

  const taskWorkspace = workspace?.workspace_multi_root && workspace.links.some((item) => item.kind === 'git_repo')
    && (task.recipe === 'solo' || task.recipe === 'build_review') ? workspace : undefined;
  const ready = taskWorkspace ? !!selection.edit && selection.read.length + (selection.edit_more?.length ?? 0) + 1 <= taskWorkspace.chat_repo_limit : !!repo;
  const revision = reopened ?? task.revision;

  async function action(kind: 'preview' | 'approve' | 'stop' | 'merge' | 'rescope') {
    if (busy) return;
    if ((kind === 'preview' || kind === 'approve') && !ready) return;
    setBusy(true);
    setError('');
    try {
      if (kind === 'preview') setChecked(await crew.preview(task.id, revision,
        taskWorkspace ? undefined : repo, taskWorkspace ? selection : undefined));
      if (kind === 'approve' && checked) {
        await crew.approve(task.id, revision, taskWorkspace ? undefined : repo,
          checked.fingerprint, taskWorkspace ? selection : undefined);
        setSubmitted(true);
        setChecked(undefined);
      }
      if (kind === 'rescope') {
        const result = await crew.reviewWorkspace(task.id, revision);
        setReopened(result.revision);
        setAssignment(null);
        setSubmitted(false);
        setChecked(undefined);
      }
      if (kind === 'merge' && head && detail === 'merge') {
        await crew.merge(task.id, task.revision, head);
        setAssignment((current) => current ? { ...current, status: 'merged' } : current);
        setDetail(undefined);
      }
      if (kind === 'stop') {
        await crew.stop(task.id, revision);
        if (status === 'proposed') setChecked(undefined);
        if (assignment) setAssignment({ ...assignment, stop_requested: true });
        if (panel) setPanel({ ...panel, stop_requested: true });
      }
    } catch (problem) {
      if (kind === 'approve') setChecked(undefined);
      setError(String(problem));
    } finally {
      setBusy(false);
    }
  }

  async function reread(receipt: CrewFolderRead) {
    setRereading(receipt.id);
    setError('');
    try {
      const { text, ...read } = await crew.rereadFolder(task.id, receipt.id);
      const current = { ...read, bot: receipt.bot };
      setFolderReads((items) => [...items, current]);
      setLivePreview({ receipt: current, text });
    } catch (cause) { setError(String(cause)); }
    finally { setRereading(''); }
  }

  async function local(operation: 'diff' | 'workspace' | 'history' | 'terminal') {
    if (!assignment) return;
    setError('');
    try {
      const result = await crew.local(operation, assignment.result?.source_assignment ?? assignment.id);
      if (operation === 'diff') { setDiff(result); setDetail('diff'); }
    } catch (problem) {
      setError(String(problem));
    }
  }

  async function setQuotaResume(childId: string, autoResume: boolean, retryNow = false) {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      setPanel(await crew.setQuotaResume(task.id, task.revision, childId, autoResume, retryNow));
    } catch (problem) {
      setError(String(problem));
    } finally {
      setBusy(false);
    }
  }

  function actions() {
    if (!hasActivity && !localActions && !assignment?.zion_session_id && !review?.zion_session_id && !canMerge) return null;
    return <div className="crew-delivery-tools" role="group" aria-label="Ações da entrega">
      {localActions && <>
        <CrewIconButton icon="diff" label="Ver diff" onClick={() => void local('diff')} />
        <CrewIconButton icon="code" label="Abrir no VS Code" onClick={() => void local('workspace')} />
        <CrewIconButton icon="clock" label="Abrir histórico local" onClick={() => void local('history')} />
        <CrewIconButton icon="terminal" label="Retomar no Terminal" onClick={() => void local('terminal')} />
      </>}
      {onResume && assignment?.zion_session_id && <CrewIconButton icon="layers" label="Sessão de execução"
        onClick={() => onResume(assignment.zion_session_id!)} />}
      {onResume && review?.zion_session_id && <CrewIconButton icon="shield" label="Sessão da revisão"
        onClick={() => onResume(review.zion_session_id!)} />}
      {hasActivity && <CrewIconButton icon="list" label="Histórico da execução" onClick={() => setDetail('activity')} />}
      {canMerge && <button type="button" className="crew-secondary" onClick={() => setDetail('merge')}>Trazer branch…</button>}
    </div>;
  }

  const coordinatedDelivery = assignment?.result?.deliveries && <CrewCoordinatedDelivery taskId={task.id} revision={task.revision}
        deliveries={assignment.result.deliveries} integration={assignment.result.integration}
        passed={assignment.result.composition_test?.passed}
        canIntegrate={canApprove && status === 'delivered' && review?.verdict === 'approve'} />;

  return <>
    {!delivery && answer && <CrewAgentReply at={task.finished_at} agent={responder?.name ?? 'Oficina'} kind={responderKind} text={answer}
      profile={agent?.spec.profile} botId={agent?.id} activity={activity} />}
    {!replyAuthor && panel?.answers.map((opinion) => opinion.answer && <CrewAgentReply at={opinion.answered_at ?? task.finished_at} key={opinion.child_id ?? opinion.agent_id ?? opinion.provider}
      agent={opinion.name ?? direct?.name ?? (opinion.provider === 'claude' ? 'Claude' : 'Codex')}
      kind={kindFor(opinion.agent_id ?? direct?.id, opinion.provider)} text={opinion.answer} profile={profileFor(opinion.agent_id) ?? direct?.spec.profile}
      botId={opinion.agent_id ?? direct?.id} model={opinion.model}
      activity={activity.filter((run) => run.task_id === opinion.child_id)}
      actions={opinion.child_id && replyActions?.({
        id: opinion.child_id, name: opinion.name ?? (opinion.provider === 'claude' ? 'Claude' : 'Codex'),
        text: opinion.answer, agentId: opinion.agent_id,
      })}
      relayDetails={legacyRelayReply && opinion === legacyConsultation ? relayDetails : null} />)}
    {relayResult && consultationFallback && <CrewAgentReply at={task.finished_at} agent={relayResult.agent} kind={kindFor(relayResult.agent_id, relayResult.provider)}
      text={consultationFallback} profile={profileFor(relayResult.agent_id)} botId={relayResult.agent_id}
      model={relayResult.model} relayDetails={relayDetails} activity={activity} />}
    {panel?.summary && <CrewAgentReply at={task.finished_at} agent={summaryName}
      kind={kindFor(replyAuthor?.id ?? summaryAgent?.id, replyAuthor?.provider ?? 'neo')} text={panel.summary}
      profile={replyAuthor ? profileFor(replyAuthor.id) : summaryAgent?.spec.profile}
      botId={replyAuthor?.id ?? summaryAgent?.id} model={panel.model} relayDetails={relayDetails} activity={visibleActivity}
      actions={panel.summary_id && replyActions?.({
        id: panel.summary_id, name: summaryName, text: panel.summary,
        agentId: replyAuthor?.id ?? task.owner_agent_id,
      })} />}
    {onAsidePromote && replyShown && <CrewIconButton icon="promote" label="Trazer para a conversa" className="crew-aside-promote"
      disabled={promotingAside} onClick={onAsidePromote} />}
    {!!panel?.workspace?.length && <details className="crew-task-card">
      <summary>Workspace · {panel.workspace.length} {panel.workspace.length === 1 ? 'repositório' : 'repositórios'}</summary>
      <ul>{panel.workspace.map((resource) => <li key={resource.resource_id}>{resource.alias}{' '}
        <code title={resource.sha}>{resource.sha.slice(0, 12)}</code></li>)}</ul>
    </details>}
    {!!panel?.folder_reads?.length && <details className="crew-task-card">
      <summary>Leituras de pastas ao vivo</summary>
      <ul className="crew-activity-list">{[...new Map([...panel.folder_reads, ...folderReads].map((item) => [item.id, item])).values()]
        .map((item) => <li key={item.id}>
          <span>{item.bot} · {item.alias}/{item.path}</span>{' '}
          <code title={item.sha256}>{item.sha256.slice(0, 12)}</code>{' '}
          <time dateTime={item.read_at} title={`Modificado em ${quotaTime(item.mtime)}`}>{quotaTime(item.read_at)}</time>{' '}
          <button type="button" className="crew-secondary" disabled={!!rereading}
            onClick={() => void reread(item)}>{rereading === item.id ? 'Relendo…' : 'Reler'}</button>
        </li>)}</ul>
    </details>}
    {delivery ? <article className="crew-delivery">
      <header>
        <CrewAvatar name={responder?.name ?? 'Oficina'} kind={responderKind} size="small" />
        <div className="crew-delivery-author">
          <strong>{responder?.name ?? 'Oficina'}</strong>
          <span>{resumed ? 'Retomou a sessão' : consultation ? 'Respondeu à consulta' : 'Entregou a execução'}
            {review?.verdict === 'approve' && ' · Revisado por Codex'}</span>
        </div>
        <span className="crew-delivery-badge"><DesktopIcon name="check" size={13} />{STATUS[status]}</span>
        {actions()}
      </header>
      <div className="crew-delivery-activity"><CrewExecutionActivity runs={activity} /></div>
      {answer ? <div className="crew-delivery-answer"><RichMarkdown mermaid>{answer}</RichMarkdown></div>
        : assignment && <p className="crew-delivery-note">{head ? 'Confira a entrega abaixo.' : 'A execução foi concluída.'}
          {' '}O texto final do agente não ficou registrado nesta entrega.</p>}
      {coordinatedDelivery}
      {head && !coordinatedDelivery && <footer><span>Commit</span><code title={head}>{head.slice(0, 12)}</code>
        {task.requested_repo && <span>{task.requested_repo}</span>}</footer>}
    </article> : showControls && <div className="crew-task-card" data-status={status}>
      <div className="crew-task-line">
        <span className="crew-task-status">{(active || status === 'proposed') && <i className={active ? 'crew-working' : 'crew-pending'} />}
          {running ? <CrewLiveTimer runs={activity} /> : STATUS[status] ?? status}
          {activityAuthors && <span>· {activityAuthors}</span>}
        </span>
        {actions()}
        {status === 'proposed' && <button type="button" className="crew-secondary crew-stop" disabled={busy} onClick={() => void action('stop')}>Cancelar</button>}
        {active && !panel?.stop_requested && !assignment?.stop_requested && (
          <button type="button" className="crew-secondary crew-stop" disabled={busy} onClick={() => void action('stop')}>Parar</button>
        )}
      </div>
      {questions.map((item) => <CrewActionCard key={item.id} item={item} />)}
      {!answer && !panel?.summary && !consultationFallback &&
        <CrewExecutionActivity runs={visibleActivity} live={active} hasQuestion={hasQuestion} />}
      {withReview && assignment && active && !running && <p>{assignment.attempt % 2 === 0 ? 'Codex está revisando as alterações.' :
        assignment.attempt === 1 ? 'Claude está trabalhando na proposta.' : 'Claude está fazendo os ajustes da revisão.'}</p>}
      {active && !direct && !!pendingBots?.length && <p>Aguardando início de {pendingBots.join(', ')}.</p>}
      {panel?.answers.map(({ quota, child_id: childId, name, provider }) => {
        if (!quota || !childId) return null;
        const bot = direct?.name ?? name ?? (provider === 'claude' ? 'Claude' : 'Codex');
        return <div className="crew-quota-notice" key={childId} data-exhausted={quota.kind === 'exhausted'}>
          <div role="status">
            <strong>{quota.kind === 'exhausted' ? `Cota de ${bot} esgotada`
              : quota.threshold_pct != null ? `Limite preventivo de ${quota.threshold_pct}% atingido` : 'Pausa preventiva por cota'}</strong>
            <p>{quota.kind === 'exhausted' || !quota.hold_until ? 'O pedido original está salvo na fila.'
              : `${bot} está com ${quota.used_pct?.toLocaleString('pt-BR') ?? quota.threshold_pct}% da cota usada. A Oficina pausou o envio.`}</p>
            {quota.hold_until && <p>{quota.estimated ? 'Nova leitura da cota a partir de ' : 'Renovação prevista para '}
              {quotaTime(quota.hold_until)}.</p>}
            {quota.recheck_at && !quota.hold_until && <p>O provedor não informou o horário da renovação.
              {quota.auto_resume && ` Nova tentativa a partir de ${quotaTime(quota.recheck_at)}.`}</p>}
            {!quota.auto_resume && quota.can_retry && <p>Aguardando sua confirmação para retomar.</p>}
            {!quota.hold_until && !quota.recheck_at && !quota.can_retry && <p>Pedido liberado para envio.</p>}
          </div>
          {typeof quota.auto_resume === 'boolean' && <label>
            <ChoiceInput type="checkbox" checked={quota.auto_resume} disabled={busy || !!panel?.stop_requested}
              onChange={(event) => void setQuotaResume(childId, event.currentTarget.checked)} />
            Retomar automaticamente após a renovação
          </label>}
          {quota.can_retry && <button type="button" disabled={busy || !!panel?.stop_requested}
            onClick={() => void setQuotaResume(childId, quota.auto_resume, true)}>Tentar novamente</button>}
        </div>;
      })}
      {panel?.reason && <p>{panel.reason}</p>}
      {status === 'failed' && task.recipe === 'panel' && !panel?.answers.some((opinion) => opinion.reason)
        && !panel?.reason
        && <p>A Oficina não recebeu uma resposta completa para esta mensagem.</p>}
      {review?.changes.length ? <ul>{review.changes.map((change, index) => <li key={index}>{change}</li>)}</ul> : null}
      {assignment?.result?.reason && <p>{assignment.result.reason}</p>}
      {assignment?.workspace && !assignment.result?.deliveries && <CrewPinnedResources scope={assignment.workspace} />}
      {coordinatedDelivery}
      {assignment?.result?.workspace_stale && <button type="button" className="crew-secondary" disabled={busy}
        onClick={() => void action('rescope')}>Revisar escopo</button>}
      {panel?.answers.map((opinion) => opinion.reason && <p key={opinion.agent_id ?? opinion.provider}>
        {direct?.name ?? opinion.name ?? (opinion.provider === 'claude' ? 'Claude' : 'Codex')}: {opinion.reason}
      </p>)}
      {!panel?.summary && !consultationFallback && !legacyRelayReply && relayDetails && <RelayDetails {...relayDetails} />}
      {(panel?.stop_requested || assignment?.stop_requested) && active && <p role="status">Parada solicitada.</p>}
      {status === 'proposed' && canApprove && (taskWorkspace || repo) && <details>
        <summary>Revisar execução</summary>
        {taskWorkspace ? <CrewTaskResources workspace={taskWorkspace} selection={selection} disabled={busy}
          target={task.requested_repo} coordinated={task.recipe === 'build_review'} onChange={(scope) => { setSelection(scope); setChecked(undefined); }} />
          : <SelectInput label="Repositório" compact value={repo} disabled={busy || !!task.requested_repo} onChange={(event) => {
          setRepoName(event.target.value);
          setChecked(undefined);
        }}>
          {choices.map((option) => <option key={option.path} value={option.name}>{option.name}</option>)}
        </SelectInput>}
        <div className="crew-run-actions">
          {checked ? <>
            <small>Base {checked.base_sha.slice(0, 12)} · {withReview ? 'Claude e Codex no Mac' : resumed ? 'Retomada no Mac' : 'Claude no Mac'}</small>
            {checked.delegation && <small>Consultas ao Codex em modo somente leitura</small>}
            {checked.workspace && <CrewPinnedResources scope={checked.workspace} />}
            <button type="button" className="crew-primary" disabled={busy} onClick={() => void action('approve')}>Aprovar execução</button>
          </> : <button type="button" className="crew-secondary" disabled={busy || !ready} onClick={() => void action('preview')}>Conferir base</button>}
        </div>
      </details>}
      {taskRequests.filter((item) => item.kind !== 'question').map((item) => <CrewActionCard key={item.id} item={item} />)}
    </div>}
    {(error || loadError) && <p className="crew-delivery-error crew-error" role="alert">{error || loadError}</p>}
    {livePreview && <CrewDialog title={`${livePreview.receipt.alias}/${livePreview.receipt.path}`} icon="list"
      onClose={() => setLivePreview(undefined)}>
      <code>{livePreview.receipt.sha256}</code>
      <pre className="crew-diff">{livePreview.text}</pre>
    </CrewDialog>}
    {detail === 'activity' && <CrewDialog title="Histórico da execução" icon="zion" onClose={() => setDetail(undefined)}>
      <ol className="crew-activity-list">{assignment?.events.map((event) => (
        <li key={`${event.attempt}-${event.seq}`}>{STATUS[event.type] ?? event.type}</li>
      ))}</ol>
    </CrewDialog>}
    {detail === 'diff' && <CrewDialog title="Alterações da entrega" icon="zion" onClose={() => setDetail(undefined)}>
      <pre className="crew-diff">{diff}</pre>
    </CrewDialog>}
    {detail === 'merge' && <CrewDialog title="Trazer branch" icon="check" busy={busy} onClose={() => setDetail(undefined)}
      description={`Integrar ${head?.slice(0, 12)} no checkout de destino. Se ele estiver sincronizado, a alteração poderá ser publicada.`}>
      {error && <p className="crew-error" role="alert">{error}</p>}
      <CrewDialogActions>
        <CrewButton disabled={busy} onClick={() => setDetail(undefined)}>Cancelar</CrewButton>
        <CrewButton variant="primary" disabled={busy} onClick={() => void action('merge')}>Confirmar merge</CrewButton>
      </CrewDialogActions>
    </CrewDialog>}
  </>;
}
