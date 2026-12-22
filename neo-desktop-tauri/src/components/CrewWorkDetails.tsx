import { useEffect, useId, useRef, useState, type ReactNode } from 'react';
import { channelError } from '../lib/channels';
import { testCommandSummary } from '../lib/crewDetails';
import { crew, type CrewAgent, type CrewDetailsStep, type CrewTask, type CrewWorkDetails as Details,
  type CrewWorkRecord } from '../lib/crew';
import DesktopIcon from './DesktopIcon';
import CrewIconButton from './CrewIconButton';
import GlassSelect from './GlassSelect';
import CrewTabs from './CrewTabs';
import './CrewWorkDetails.css';

const TABS = ['Fluxo', 'Prompts', 'Zion'] as const;
type Tab = typeof TABS[number];
const FINISHED = new Set(['delivered', 'merged', 'failed', 'partial', 'cancelled', 'lost']);
const STATUS: Record<string, string> = {
  pending: 'Aguardando', proposed: 'Registrado', queued: 'Na fila', starting: 'Iniciando',
  running: 'Em execução', awaiting: 'Aguardando decisão', asking: 'Aguardando resposta',
  paused: 'Pausado', delivered: 'Concluído', merged: 'Integrado', failed: 'Falhou',
  partial: 'Incompleto', cancelled: 'Cancelado', unknown: 'Aguardando o Mac', skipped: 'Dispensado',
  pendente: 'Aguardando', na_fila: 'Na fila', gravado: 'Concluído', recusado: 'Recusado',
  falhou: 'Falhou', incompleto: 'Incompleto', descartado: 'Descartado', aguardando: 'Aguardando',
};
const when = new Intl.DateTimeFormat('pt-BR', { dateStyle: 'short', timeStyle: 'short' });

function stepEvidence(step: CrewDetailsStep) {
  const evidence = step.evidence;
  if (!evidence) return null;
  const fields = [
    evidence.head && `Commit ${evidence.head.slice(0, 12)}`,
    evidence.tests_passed !== null && testCommandSummary(evidence.tests_passed),
    evidence.test_failed !== null && `Comando de teste ${evidence.test_failed} falhou`,
    evidence.verdict === 'approve' && 'Revisão aprovada',
    evidence.verdict === 'changes_requested' && 'A revisão pediu ajustes',
  ].filter(Boolean);
  return fields.length ? <small>{fields.join(' · ')}</small> : null;
}

export default function CrewWorkDetails({ tasks, task, threadId, agents, loading, onSelect, onStages, onClose, actions }: {
  tasks: CrewTask[];
  task?: CrewTask;
  threadId: string;
  agents: CrewAgent[];
  loading?: boolean;
  onSelect: (id: string) => void;
  onStages: (id?: string) => void;
  onClose: () => void;
  actions?: ReactNode;
}) {
  return <section className="crew-work-details">
    <div className="crew-room-panel-header">
      <DesktopIcon name="numbered" size={17} />
      <div className="crew-room-panel-title"><h3>Detalhes</h3></div>
      <CrewIconButton icon="close" label="Fechar detalhes" onClick={onClose} />
    </div>
    {task ? <>
      <div className="crew-details-picker">
        {tasks.length > 1 ? <GlassSelect value={task.id} ariaLabel="Pedido" showLabel onChange={onSelect}
          options={tasks.map((item) => ({ value: item.id, label: item.title, description: when.format(new Date(item.created_at)) }))} />
          : <h4 className="crew-details-title">{task.title}</h4>}
      </div>
      <DetailBody key={task.id} task={task} threadId={threadId} agents={agents} onStages={onStages} actions={actions} />
    </> : <div className="crew-details-scroll">
      <p>{loading ? 'Carregando pedidos…' : 'Nenhum trabalho nesta conversa.'}</p>
      <button type="button" className="crew-secondary" onClick={() => onStages()}>Etapas da conversa</button>
    </div>}
  </section>;
}

function DetailBody({ task, threadId, agents, onStages, actions }: {
  task: CrewTask; threadId: string; agents: CrewAgent[]; onStages: (id?: string) => void; actions?: ReactNode;
}) {
  const [details, setDetails] = useState<Details>();
  const [error, setError] = useState('');
  const [tab, setTab] = useState<Tab>('Fluxo');
  const [stepId, setStepId] = useState('');
  const tabId = useId();
  const name = (id: string | null) => id ? agents.find((agent) => agent.id === id)?.name ?? 'Bot fora do elenco' : undefined;

  useEffect(() => {
    let active = true;
    let timer: number;
    async function load() {
      let repeat = true;
      try {
        const result = await crew.taskDetails(task.id, threadId);
        repeat = !FINISHED.has(result.status);
        if (active) { setDetails(result); setError(''); }
      } catch (reason) {
        if (active) setError(channelError(reason));
      } finally {
        if (active && repeat) timer = window.setTimeout(() => void load(), 4000);
      }
    }
    void load();
    return () => { active = false; window.clearTimeout(timer); };
  }, [task.id, task.revision, threadId]);

  const promptSteps = details?.steps.filter((item) => item.prompt) ?? [];
  const step = promptSteps.find((item) => item.id === stepId) ?? promptSteps.at(-1);
  const availableTabs = TABS.filter((label) => label === 'Fluxo' || (label === 'Prompts' ? promptSteps.length : details?.references.length));
  const activeTab = availableTabs.includes(tab) ? tab : 'Fluxo';
  const done = !!details && FINISHED.has(details.status);
  const steps = details?.steps.filter((item) => item.id !== 'intake' || item.reason || item.status !== 'delivered') ?? [];

  return <>
    {availableTabs.length > 1 && <CrewTabs id={tabId} label="Detalhes do pedido" value={activeTab}
      tabs={availableTabs.map((label) => ({ value: label, label }))} panelId={`${tabId}-content`} onChange={setTab} />}
    <div className="crew-details-scroll" id={tabId + '-content'} role={availableTabs.length > 1 ? 'tabpanel' : undefined}
      aria-labelledby={availableTabs.length > 1 ? `${tabId}-tab-${activeTab}` : undefined} tabIndex={0}>
      {error && <p className="crew-error" role="alert">{error}</p>}
      {!details && !error && <p role="status">Carregando detalhes…</p>}
      {details && activeTab === 'Fluxo' && <>
        <div className="crew-details-overview">
          <div className="crew-details-meta">
            <strong data-status={details.status}>{STATUS[details.status] ?? details.status}</strong>
            {details.owner_id && <span>{name(details.owner_id)}</span>}
            {details.ticket && <code title="Ticket">{details.ticket}</code>}
          </div>
          {details.objective && details.objective !== task.title && <p className="crew-details-objective">{details.objective}</p>}
        </div>
        {details.block && <p className="crew-details-block" role="status">{details.block}</p>}
        {actions}
        {steps.length > 0 && <details className="crew-details-progress" open={!done}>
          <summary>Etapas do pedido <span>{steps.length}</span></summary>
          <ol className="crew-details-steps">
          {steps.map((item) => <li key={item.id}>
            <strong>{item.title}</strong>
            <span>{[!done || item.status !== details.status ? STATUS[item.status] ?? item.status : null,
              item.attempt !== null && item.attempt > 1 ? `tentativa ${item.attempt}` : null, name(item.bot_id)].filter(Boolean).join(' · ')}</span>
            {item.repeated && <small>Verificação repetida para a nova entrega.</small>}
            {stepEvidence(item)}
            {item.reason && item.reason !== details.block && <small className="crew-details-block">{item.reason}</small>}
            {item.prompt && <button type="button" className="crew-text-link" onClick={() => {
              setStepId(item.id);
              setTab('Prompts');
              document.getElementById(`${tabId}-tab-Prompts`)?.focus();
            }}>Ver prompt</button>}
          </li>)}
          </ol>
        </details>}
        {details.stage_id && <button type="button" className="crew-secondary" onClick={() => onStages(details.stage_id ?? undefined)}>
          Abrir etapa de planejamento
        </button>}
      </>}
      {activeTab === 'Prompts' && step?.prompt && <>
        {promptSteps.length > 1 ? <GlassSelect value={step.id} ariaLabel="Etapa" showLabel onChange={setStepId}
          options={promptSteps.map((item) => ({ value: item.id, label: item.title,
            description: item.attempt && item.attempt > 1 ? `Tentativa ${item.attempt}` : undefined }))} />
          : <h4 className="crew-details-title">{step.title}</h4>}
        {Object.keys(step.prompt.inputs).length > 0 && <dl className="crew-details-inputs">
            {Object.entries(step.prompt.inputs).map(([label, value]) =>
              <div key={label}><dt>{label === 'Testes aprovados' ? 'Comandos de teste com saída 0' : label}</dt><dd>{value}</dd></div>)}
        </dl>}
        <details className="crew-details-progress">
          <summary>Template <code>{step.prompt.version}</code></summary>
          <pre>{step.prompt.template}</pre>
        </details>
      </>}
      {details && activeTab === 'Zion' && <ZionReferences details={details} threadId={threadId} />}
    </div>
  </>;
}

function ZionReferences({ details, threadId }: { details: Details; threadId: string }) {
  const [record, setRecord] = useState<CrewWorkRecord>();
  const [loading, setLoading] = useState('');
  const [error, setError] = useState('');
  const sequence = useRef(0);
  useEffect(() => () => { sequence.current += 1; }, []);

  async function open(id: string) {
    const seq = ++sequence.current;
    setLoading(id); setError(''); setRecord(undefined);
    try {
      const result = await crew.taskZionRecord(details.id, threadId, id);
      if (seq === sequence.current) setRecord(result);
    } catch (reason) {
      if (seq === sequence.current) setError(channelError(reason));
    } finally {
      if (seq === sequence.current) setLoading('');
    }
  }

  return <>
    <p className="crew-details-domain">Domínio <code>{details.domain}</code></p>
    <ul className="crew-details-steps">
      {details.references.map((ref, index) => <li key={ref.label + '-' + (ref.id ?? index)}>
        <strong>{ref.label}</strong>
        {ref.required && <small className="crew-details-block">Informação obrigatória pendente.</small>}
        {ref.id ? <button type="button" className="crew-text-link" onClick={() => { if (ref.id) void open(ref.id); }}
          disabled={loading === ref.id}><code>{ref.id}</code> · Abrir</button>
          : <small>Referência indisponível.</small>}
        {ref.checkpoint ? <small>Checkpoint · {ref.checkpoint}</small>
          : ref.id?.startsWith('ses_') && <small>Checkpoint indisponível.</small>}
      </li>)}
    </ul>
    {loading && <p role="status">Consultando registro…</p>}
    {error && <p className="crew-error" role="alert">{error}</p>}
    {record && <article className="crew-details-record">
      <h4>{record.title || record.id}</h4>
      {record.status && <small>{record.status}</small>}
      {record.body && <pre>{record.body}</pre>}
      {record.checkpoint && <>
        <h4>Último checkpoint</h4>
        {record.checkpoint.at && <small>{record.checkpoint.at}</small>}
        {record.checkpoint.goal && <p>{record.checkpoint.goal}</p>}
        {record.checkpoint.done.length > 0 && <ul aria-label="Realizado">
          {record.checkpoint.done.map((item, index) => <li key={index}>{item}</li>)}
        </ul>}
        {record.checkpoint.verify.length > 0 && <ul aria-label="Verificações">
          {record.checkpoint.verify.map((item, index) => <li key={index}>{item}</li>)}
        </ul>}
      </>}
    </article>}
  </>;
}
