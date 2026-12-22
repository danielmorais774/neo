import { useCallback, useEffect, useRef, useState } from 'react';
import { crew, crewAvatarKind, type CrewAgent, type CrewPlannerPending, type CrewPlannerRun, type CrewPlannerWork,
  type CrewQuotaWait, type CrewTaskWorkspace, type CrewWorkspace } from '../lib/crew';
import { copyToClipboard } from '../lib/clipboard';
import { testCommandSummary } from '../lib/crewDetails';
import { crewFiles, textFileName, type LoadTextDocument } from '../lib/crewFiles';
import CrewAvatar from './CrewAvatar';
import CrewIconButton, { CrewCopyButton } from './CrewIconButton';
import RichMarkdown from './RichMarkdown';
import { DesktopContextMenu } from './SessionDelete';
import CrewCoordinatedDelivery from './CrewCoordinatedDelivery';
import CrewTaskResources, { CrewPinnedResources } from './CrewTaskResources';
import './CrewStageDrawer.css';

const statusLabels: Record<string, string> = {
  proposed: 'Em planejamento', running: 'Executando', paused: 'Pausado', awaiting: 'Aguardando você',
  delivered: 'Plano entregue', cancelled: 'Cancelado',
};
const nodeLabels: Record<string, string> = {
  pendente: 'pendente', na_fila: 'em andamento', gravado: 'pronto', recusado: 'recusado, tentando de novo',
  falhou: 'falhou', descartado: 'descartado', aguardando: 'aguardando pré-requisito', incompleto: 'incompleto',
};
const decisions: Record<CrewPlannerPending['decisoes'][number], string> = {
  verificar: 'Já conectei, verificar', recusar: 'Recusar', liberar: 'Pode seguir', renovar: 'Renovar o acordo',
};
const recordLabels: Record<string, string> = {
  pendente: 'Gravando o plano…', gravado: 'Plano gravado e conferido', falhou: 'A gravação falhou',
  divergente: 'A gravação divergiu do plano entregue', cancelado: 'Gravação cancelada antes do efeito',
};
const outcomes: Record<string, string> = {
  plano: 'Plano', implementacao: 'Implementação', diagnostico: 'Diagnóstico', indefinida: 'A definir',
};
const questions: Record<string, string> = {
  alvo: 'Qual repositório ou alvo você quer usar?',
  retorno_ambiguo: 'Quando o plano estiver pronto, devo avisar e seguir ou esperar sua decisão?',
  pausa_sem_catalogo: 'Qual condição verificável deve disparar a pausa?',
  entrega: 'Qual é a entrega que você quer receber?',
};
const conditions: Record<string, string> = {
  plano_pronto: 'plano pronto', testes_concluidos: 'fim dos testes',
  revisao_concluida: 'fim da revisão', entrega: 'entrega',
  escrever: 'escrita no repositório', comando: 'comando no host', migrar: 'aplicação da migração',
  integrar: 'integração', publicar: 'publicação', deploy: 'deploy', usar_conta: 'uso da conta externa',
  sem_catalogo: 'condição sem pausa garantida',
};
const providers: Record<string, string> = { claude: 'Claude', codex: 'Codex' };

function quotaStatus({ provider, ate }: CrewQuotaWait) {
  return `Aguardando cota do ${providers[provider] ?? provider} até ${new Date(ate).toLocaleString('pt-BR')}`;
}

function nodeStatus(node: CrewPlannerRun['nodes'][number]) {
  return node.cota ? quotaStatus(node.cota) : [nodeLabels[node.status], node.motivo].filter(Boolean).join(' · ');
}

function Implementation({ build, canIntegrate }: {
  build: NonNullable<CrewPlannerRun['implementacao']>; canIntegrate: boolean;
}) {
  const { tests, review } = build;
  return <>
    {build.quota && <p role="status">{quotaStatus(build.quota)}</p>}
    {build.status === 'unknown' && <p role="status">{build.reason ?? 'Aguardando confirmação do Mac.'}</p>}
    {build.deliveries && <CrewCoordinatedDelivery taskId={build.task_id} revision={build.revision}
      deliveries={build.deliveries} integration={build.integration ?? undefined} passed={tests?.passed}
      canIntegrate={canIntegrate && review?.verdict === 'approve'} sourceAssignment={build.source_assignment} />}
    {!build.deliveries && build.head_sha && <p>Commit <code>{build.head_sha.slice(0, 12)}</code> · {build.repo} · {build.branch}</p>}
    {!build.deliveries && tests?.passed !== undefined && <p>{testCommandSummary(tests.passed)} nesse commit.</p>}
    {tests?.estado === 'sem_suite' && <p>Sem suíte configurada.</p>}
    {tests?.failed_command && <p role="status">Comando de teste {tests.failed_command} falhou (saída {tests.exit_code}).</p>}
    {review && <p>{review.verdict === 'approve' ? 'Revisão independente aprovada' : 'A revisão pediu correções'}.</p>}
    {(build.worktree || tests || review) && <details>
      <summary>Ver evidências da implementação</summary>
      {build.worktree && <p>Worktree <code>{build.worktree}</code></p>}
      <p>Base <code>{build.base_sha}</code></p>
      {build.zion && <p>Ticket <code>{build.zion.ticket}</code> · {build.zion.implementacao
        ? <>Sessão <code>{build.zion.implementacao}</code>{build.zion.checkpoint ? '' : ' · checkpoint indisponível'}</>
        : 'Sessão e checkpoint indisponíveis'}</p>}
      {tests?.command && <p>Comando que falhou <code>{tests.command}</code></p>}
      {tests?.diagnostic && <p>{tests.diagnostic}</p>}
      {tests?.stderr && <pre className="crew-message-pre">{tests.stderr}</pre>}
      {tests?.commands && <ul aria-label="Comandos de teste executados">
        {tests.commands.map((command, i) => <li key={i}><code>{command}</code></li>)}
      </ul>}
      {review && <ul aria-label="Evidências da revisão">
        {Object.entries(review.criteria ?? {}).map(([key, proof]) => <li key={key}><strong>{key}</strong> · {proof}</li>)}
        {review.changes.map((change, i) => <li key={i}>{change}</li>)}
      </ul>}
    </details>}
  </>;
}

const effects: Record<string, string> = { avisar: 'Avisar', aguardar: 'Aguardar', encerrar: 'Encerrar' };

function PlanFileLink({ name, load, onOpen }: {
  name: string; load: LoadTextDocument; onOpen: (load: LoadTextDocument) => void;
}) {
  const trigger = useRef<HTMLButtonElement>(null);
  const [menu, setMenu] = useState<{ x: number; y: number }>();
  const [copyState, setCopyState] = useState<'idle' | 'copying' | 'failed'>('idle');
  const close = useCallback(() => setMenu(undefined), []);

  function showMenu(x: number, y: number) {
    setCopyState('idle');
    setMenu({ x, y });
  }

  async function copyPath() {
    setCopyState('copying');
    try {
      const file = await load();
      if (!file || !await copyToClipboard(file.path)) {
        setCopyState('failed');
        return;
      }
      close();
      trigger.current?.focus({ preventScroll: true });
    } catch {
      setCopyState('failed');
    }
  }

  return <div className="crew-plan-file">
    <button ref={trigger} type="button" className="crew-text-link" aria-haspopup="menu" aria-expanded={!!menu}
      onClick={() => onOpen(load)} onContextMenu={(event) => {
        event.preventDefault();
        showMenu(event.clientX, event.clientY);
      }} onKeyDown={(event) => {
        if (event.key !== 'ContextMenu' && !(event.shiftKey && event.key === 'F10')) return;
        event.preventDefault();
        const rect = event.currentTarget.getBoundingClientRect();
        showMenu(rect.left, rect.bottom);
      }}>{name}</button>
    {menu && <DesktopContextMenu {...menu} ariaLabel={`Ações de ${name}`} onClose={close} onEscape={() => {
      close();
      trigger.current?.focus({ preventScroll: true });
    }}>
      <button type="button" role="menuitem" className="session-menu-item" disabled={copyState === 'copying'}
        onClick={() => void copyPath()}>
        {copyState === 'copying' ? 'Copiando…' : copyState === 'failed' ? 'Falha ao copiar · tentar de novo' : 'Copiar caminho'}
      </button>
    </DesktopContextMenu>}
  </div>;
}

export default function CrewPlannerCard({ id, revision, roster, onStage, onCommand, domain, onOpenPlan, onDetails,
  workspace, inStage = false, controlsOnly = false, inChat = false, showStateHint = false, finishedAt, onReplyShown }: {
  id: string; revision?: number; roster: CrewAgent[];
  onStage?: (id: string) => void;
  onDetails?: () => void;
  onCommand?: (work: CrewPlannerWork, message: string) => void;
  domain?: string;
  workspace?: CrewWorkspace;
  onOpenPlan?: (load: LoadTextDocument) => void;
  inStage?: boolean;
  controlsOnly?: boolean;
  inChat?: boolean;
  showStateHint?: boolean;
  finishedAt?: string | null;
  onReplyShown?: (at: string) => void;
}) {
  const [work, setWork] = useState<CrewPlannerWork>();
  const [run, setRun] = useState<CrewPlannerRun>();
  const [error, setError] = useState('');
  const [answering, setAnswering] = useState('');
  const [selection, setSelection] = useState<CrewTaskWorkspace>();
  const [savingWorkspace, setSavingWorkspace] = useState(false);
  const [workspaceError, setWorkspaceError] = useState('');
  useEffect(() => {
    let mounted = true;
    let timer: number;
    async function refresh() {
      try {
        const execution = await crew.execution(id);
        if (mounted && execution.planner) {
          setWork(execution.planner); setRun(execution.planner_run); setError('');
        }
      } catch {
        if (mounted) setError('Andamento indisponível. Tentando atualizar…');
      } finally {
        if (mounted) timer = window.setTimeout(() => void refresh(), 4000);
      }
    }
    void refresh();
    return () => { mounted = false; window.clearTimeout(timer); };
  }, [id, revision]);
  useEffect(() => {
    if (work?.status === 'delivered' && finishedAt) onReplyShown?.(finishedAt);
  }, [work?.status, finishedAt, onReplyShown]);
  if (!work) return inChat && !error ? null : <p role="status">{error || 'Carregando andamento…'}</p>;
  const { agreement, graph, status, stage_id: stageId } = work;
  const question = work.next_return?.pergunta && work.next_return.mensagem ? undefined : questions[agreement.pergunta];
  const plan = run?.plan;
  const build = run?.implementacao;
  const next = work.next_return;
  const states = new Map(run?.nodes.map((node) => [node.key, node]) ?? []);
  const record = run?.records.findLast((entry) => entry.revision === plan?.revision);
  const recordReason = record?.result?.erro || record?.result?.motivo || record?.result?.problemas?.join(' ');
  const blocked = run?.nodes.filter((node) => node.cota || node.motivo) ?? [];
  const notices = run?.events.filter((event) => event.kind === 'aviso' && event.payload.hash === plan?.hash
    && typeof event.payload.mensagem === 'string') ?? [];
  const revoked = new Set(agreement.revogacoes?.flatMap((entry) => entry.itens)
    .filter(([action, target]) => action === 'usar_conta'
      && !agreement.autorizacoes?.some(([current, name]) => current === action && name === target))
    .map(([, target]) => target));
  const canResumePhase = next?.fase !== 'implementacao'
    || ['credencial', 'pausa', 'acordo_expirado', 'mac_implementacao', 'executores', 'autenticacao_bot'].includes(next.causa ?? '');
  const resumable = status === 'paused' || (status === 'awaiting' && next?.estado === 'pendencia' && canResumePhase);
  const open = run?.pendencias?.filter((item) => item.status === 'aberta') ?? [];
  const migrationApproval = status === 'awaiting' && open.some((pending) => pending.alvo === next?.migration_binding);
  const needsWorkspace = !!(workspace?.workspace_multi_root && workspace.links.some((item) => item.kind === 'git_repo')
    && agreement.saida === 'implementacao' && plan?.ready
    && (!plan.aprovado || next?.causa === 'workspace') && status !== 'cancelled');
  const canApprovePlan = !!(onCommand && !agreement.correcao && plan?.ready && !plan.aprovado && status !== 'cancelled');
  const canRecordPlan = !!(!inChat && onCommand && !agreement.correcao && plan?.ready && status !== 'cancelled'
    && (!record || record.status === 'falhou'));
  const canControl = !!(onCommand && (!inChat || migrationApproval || resumable) && !['cancelled', 'delivered'].includes(status));
  const detailsButton = onDetails && <CrewIconButton icon="numbered" label="Ver detalhes" onClick={onDetails} />;
  const proposal = plan?.ready ? plan.proposta?.trim() : '';
  let planLink;
  if (proposal && domain && onOpenPlan && (!inChat || canApprovePlan || (status === 'delivered' && !build))) {
    const saved = run?.records.slice().reverse().find((entry) => entry.revision === plan?.revision && entry.status === 'gravado'
      && entry.destinos.path && entry.destinos.repo);
    const path = saved?.destinos.path;
    const repo = saved?.destinos.repo?.name;
    const suffix = work.title.normalize('NFKD').toLowerCase().replace(/\p{Mark}/gu, '')
      .replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 64);
    const name = path ? textFileName(path) : `${suffix || 'plano'}.md`;
    const heading = /^#{1,6}\s/.test(proposal) ? '' : `# ${work.title.replace(/\s+/g, ' ').trim()}\n\n`;
    const load = path && repo
      ? () => crewFiles.open({ domain, path, repo })
      : () => crewFiles.openPlanCopy(id, name, `${heading}${proposal}\n`);
    planLink = <PlanFileLink name={name} load={load} onOpen={onOpenPlan} />;
    if (!controlsOnly && status === 'delivered' && !build && !open.length) {
      const planner = roster.find((agent) => agent.id === work.owner_agent_id);
      const author = planner?.name ?? 'Planejador';
      const color = planner?.spec.profile?.color;
      const objective = agreement.carta?.valor.objetivo;
      return <div className={`crew-message crew-message--agent${color ? ` crew-bot-color--${color}` : ''}`}>
        <CrewAvatar name={author} kind={planner ? crewAvatarKind(planner) : 'neo'}
          profile={planner?.spec.profile} botId={planner?.id} size="small" />
        <div>
          <span className="crew-message-author">{author}</span>
          <div className="crew-bubble">
            <p>Preparei o plano <strong>{work.title}</strong>.</p>
            {objective && <p>{objective}</p>}
            {planLink}
          </div>
          <div className="crew-message-actions-row" role="group" aria-label={`Ações da mensagem de ${author}`}>
            {detailsButton}
            <CrewCopyButton text={proposal} />
          </div>
        </div>
      </div>;
    }
  }
  async function answer(pending: CrewPlannerPending, decision: CrewPlannerPending['decisoes'][number]) {
    setAnswering(pending.id);
    try {
      const result = await crew.answerPending(id, pending, decision, crypto.randomUUID());
      setWork(result.planner); setRun(result.planner_run); setError('');
    } catch (reason) {
      setError(String(reason));
    } finally {
      setAnswering('');
    }
  }
  const hint = inChat && (showStateHint || next?.estado === 'espera') ? question ?? next?.mensagem : undefined;
  const delivery = controlsOnly && !inChat && build && status === 'delivered' ? build : undefined;
  if (controlsOnly && !error && !open.length && !needsWorkspace && !canApprovePlan
      && !canRecordPlan && !canControl && !record && !hint && !planLink && !delivery) return null;
  return <section className={inChat ? 'crew-chat-work-controls'
    : `crew-planner-card${inStage ? ' crew-planner-card--stage' : ''}${controlsOnly ? ' crew-planner-card--controls' : ''}`}
    aria-label={inStage ? 'Andamento do Planejador' : work.title}>
    {error && <p role="status">{error}</p>}
    {hint && <p role="status">{hint}</p>}
    {controlsOnly && planLink}
    {delivery && <Implementation build={delivery} canIntegrate />}
    {!controlsOnly && <>
      <header>
      {inStage ? <h4>Andamento do Planejador</h4> : <strong>{work.title}</strong>}
      <small>{status === 'delivered' && build ? 'Implementação entregue' : statusLabels[status] ?? status} · acordo r{work.agreement_version}</small>
    </header>
    {!inStage && agreement.carta && <p>{agreement.carta.valor.objetivo}</p>}
    <p>{outcomes[agreement.saida] ?? agreement.saida}
      {agreement.saida === 'implementacao' ? ' · Worktree isolado' : ' · Só leitura'}
      {agreement.repo_leitura.valor ? ` · ${agreement.repo_leitura.valor}` : ''}</p>
    {question && <p role="status">{question}</p>}
    {next?.mensagem && !open.some((pending) => pending.mensagem === next.mensagem)
      && <p role="status">{next.mensagem}</p>}
    {revoked.size > 0 && <p role="status">Uso de conta revogado · {[...revoked].join(', ')}</p>}
    {next?.efeitos && next.efeitos.length > 0 && <ul aria-label="Efeitos que já ocorreram">
      {next.efeitos.map((effect) => <li key={effect}>{effect}</li>)}
    </ul>}
    {onStage && blocked.length > 0 && <ul aria-label="Tarefas com espera ou desfecho incompleto">
      {blocked.map((node) => <li key={node.key}>
        <strong>{graph?.nodes.find((item) => item.key === node.key)?.output ?? node.key}</strong> · {nodeStatus(node)}
      </li>)}
    </ul>}
    </>}
    {open.length > 0 && <ul aria-label="Pendências">
      {open.map((pending) => <li key={pending.id}>
        <strong>{pending.mensagem}</strong>
        {pending.causa === 'credencial' && <small> O segredo fica no Cofre; aqui só chega o estado da conexão
          {` ${pending.alvo}`}.</small>}
        {pending.verificacao.detalhe && <p>Última verificação: {pending.verificacao.detalhe}</p>}
        <p>{pending.nos.length > 0 ? `Aguardam: ${pending.nos.join(', ')} · ` : ''}
          prazo {new Date(pending.prazo).toLocaleString('pt-BR')}</p>
        <div className="crew-stage-actions">
          {pending.decisoes.map((decision) => <button key={decision} className="crew-secondary" type="button"
            disabled={answering === pending.id} onClick={() => void answer(pending, decision)}>
            {decisions[decision]}
          </button>)}
        </div>
      </li>)}
    </ul>}
    {!controlsOnly && <>
    {plan?.ready && <p>
      {agreement.correcao ? 'Acordo pronto' : 'Plano pronto'} · revisão {plan.revision}{plan.aprovado ? ' · aprovado por você' : ''}
      {plan.achados_abertos > 0 ? ` · ${plan.achados_abertos} questões residuais` : ''}
    </p>}
    {notices.length > 0 && <ul aria-label="Avisos combinados" aria-live="polite">
      {notices.map((event) => <li key={event.key}>{String(event.payload.mensagem)}</li>)}
    </ul>}
    {build && <Implementation build={build} canIntegrate={status === 'delivered'} />}
    {agreement.retornos.length > 0 && <ul aria-label="Pontos de retorno">
      {agreement.retornos.map((point) => <li key={`${point.condicao}:${point.efeito}:${point.alcance}`}>
        {effects[point.efeito]} {point.momento} · {conditions[point.condicao] ?? point.condicao}
        {point.alcance === 'ramo' ? ' · ramo afetado' : ''}
        {!point.trigger ? ' · precisa de uma condição verificável' : ''}
      </li>)}
    </ul>}
    {!inStage && (planLink ?? (proposal && <details className="crew-planner-plan">
      <summary>Ler o plano</summary>
      <RichMarkdown>{proposal}</RichMarkdown>
    </details>))}
    {graph && (onStage ? <p>{graph.nodes.filter((node) => states.get(node.key)?.status === 'gravado').length} de{' '}
      {graph.nodes.length} {graph.nodes.length === 1 ? 'tarefa pronta' : 'tarefas prontas'}</p>
      : <ol className={inStage ? 'crew-stage-nodes' : undefined} aria-label="Tarefas planejadas">
        {graph.nodes.map((node) => {
          const state = states.get(node.key);
          const executor = roster.find((agent) => agent.id === node.executor)?.name ?? 'Bot fora da sala';
          return <li key={node.key}>
            {inStage ? <div className="crew-stage-node-heading">
              <strong>{node.output}</strong>
              <small>{executor}</small>
              {state && <span className="crew-stage-node-status" data-status={state.status}>{nodeStatus(state)}</span>}
            </div> : <>
              <strong>{node.output}</strong> · {executor}
              {state && ` · ${nodeStatus(state)}`}
            </>}
            <p>{node.evidence}</p>
            {node.depends_on.length > 0 && <small>
              Depende de {node.depends_on.map((key) => graph.nodes.find((other) => other.key === key)?.output ?? key).join(', ')}
            </small>}
          </li>;
        })}
      </ol>)}
    </>}
    {record && <div className="crew-plan-record" role="status">
      <strong>{recordLabels[record.status]}</strong>
      {recordReason && record.status !== 'pendente' && <p>{recordReason}</p>}
      {record.status === 'gravado' && record.destinos.path && <small>{record.destinos.path}</small>}
    </div>}
    {!controlsOnly && work.workspace && <CrewPinnedResources scope={work.workspace} />}
    {workspace && needsWorkspace && <div>
      <CrewTaskResources workspace={workspace} target={work.requested_repo} coordinated disabled={savingWorkspace}
        selection={selection ?? { edit: work.workspace?.edit.resource_id ?? '',
          edit_more: work.workspace?.edit_more?.map((item) => item.resource_id),
          read: work.workspace?.read.map((item) => item.resource_id) ?? [] }} onChange={setSelection} />
      <button type="button" className="crew-secondary" disabled={savingWorkspace || !selection?.edit
        || selection.read.length + (selection.edit_more?.length ?? 0) + 1 > workspace.chat_repo_limit} onClick={async () => {
        if (!selection) return;
        setSavingWorkspace(true);
        setWorkspaceError('');
        try {
          setWork(await crew.savePlannerWorkspace(work, selection));
          setSelection(undefined);
        } catch (reason) { setWorkspaceError(String(reason)); }
        finally { setSavingWorkspace(false); }
      }}>Confirmar recursos</button>
      {workspaceError && <p className="crew-error" role="alert">{workspaceError}</p>}
    </div>}
    {(stageId && onStage || canApprovePlan || canRecordPlan || canControl) && <div className="crew-stage-actions">
      {stageId && onStage && <button className="crew-secondary" type="button" onClick={() => onStage(stageId)}>Abrir Etapas</button>}
      {onCommand && canApprovePlan && <button className="crew-primary"
        type="button" disabled={savingWorkspace || !!selection}
        onClick={() => onCommand(work, 'aprove o plano')}>Aprovar plano</button>}
      {onCommand && canRecordPlan && <button className="crew-secondary" type="button" onClick={() => onCommand(work, 'grave o plano')}>
        {record?.status === 'falhou' ? 'Tentar gravar novamente' : 'Gravar plano'}
      </button>}
      {onCommand && canControl && <>
        <button className="crew-secondary" type="button"
          onClick={() => onCommand(work, migrationApproval ? 'pode seguir' : resumable ? 'retome' : 'pause')}>
          {migrationApproval ? 'Responder pelo chat' : resumable ? 'Retomar pelo chat' : 'Pausar pelo chat'}
        </button>
        {!inChat && !agreement.correcao && <button className="crew-secondary" type="button" onClick={() => onCommand(work, 'corrija o objetivo para ')}>
          Corrigir objetivo
        </button>}
        {!inChat && <button className="crew-secondary" type="button" onClick={() => onCommand(work, 'cancele')}>Cancelar pelo chat</button>}
      </>}
    </div>}
    {detailsButton && <div className="crew-message-actions-row" role="group" aria-label="Ações do trabalho">{detailsButton}</div>}
  </section>;
}
