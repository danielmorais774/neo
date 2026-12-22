import { useCallback, useEffect, useId, useState, type FormEvent } from 'react';
import DesktopIcon from './DesktopIcon';
import {
  crew, type CrewAgent, type CrewRoom, type CrewStage, type CrewStageCarta, type CrewStageDetails, type CrewStageDiff,
  type CrewStageItem, type CrewStageRefusal, type CrewStageRoleStatus, type CrewStageStep,
} from '../lib/crew';
import './CrewStageDrawer.css';
import CrewMarkdownPreview from './CrewMarkdownPreview';
import CrewPlannerCard from './CrewPlannerCard';
import RichMarkdown from './RichMarkdown';
import { SelectInput, TextArea, TextInput } from './CrewFormControls';
import CrewTabs from './CrewTabs';

const STATUS: Record<CrewStage['status'], string> = {
  carta: 'Carta em revisão', em_curso: 'Em curso', bloqueada: 'Bloqueada',
  aguardando_aprovacao: 'Aguardando aprovação', aprovada: 'Aprovada', cancelada: 'Cancelada',
};
const KIND: Record<CrewStageItem['kind'], string> = {
  proposta: 'Proposta', replica: 'Réplica', achado: 'Achado', resposta: 'Resposta', conferencia: 'Conferência',
  parecer: 'Parecer',
};
const ITEM_STATUS: Record<CrewStageItem['status'], string> = {
  aberto: 'aberto', respondido: 'respondido', aceito: 'aceito', recusado: 'recusado',
};
const REFUSALS: [CrewStageRefusal, string][] = [
  ['falso_positivo', 'Falso positivo'], ['risco_aceito', 'Risco aceito'],
  ['duplicata', 'Duplicata'], ['fora_do_escopo', 'Fora do escopo'],
];
const ROLE_STATUS: Record<CrewStageRoleStatus, string> = {
  pendente: 'pendente', na_fila: 'na fila', rodando: 'rodando', gravado: 'gravado', recusado: 'recusado',
  falhou: 'falhou', descartado: 'descartado', prazo: 'prazo estourado',
};
const LIVE: CrewStageRoleStatus[] = ['na_fila', 'rodando'];

// Papéis da receita (core/crew/planning.py). Os obrigatórios seguem [crew_stage] papeis_obrigatorios; o core confere.
const PAPEIS: { key: string; label: string; required: boolean; providers: string[]; prefer: string }[] = [
  { key: 'guardiao', label: 'Guardião', required: true, providers: ['claude', 'codex'], prefer: 'claude' },
  { key: 'proponente_a', label: 'Proponente A', required: true, providers: ['claude', 'codex'], prefer: 'claude' },
  { key: 'proponente_b', label: 'Proponente B', required: true, providers: ['claude', 'codex'], prefer: 'codex' },
  { key: 'idempotencia', label: 'Idempotência', required: true, providers: ['claude', 'codex'], prefer: 'claude' },
  { key: 'concorrencia', label: 'Concorrência', required: true, providers: ['claude', 'codex'], prefer: 'codex' },
  { key: 'desempenho', label: 'Desempenho', required: true, providers: ['claude', 'codex'], prefer: 'claude' },
  { key: 'relator', label: 'Relator', required: true, providers: ['neo', 'claude', 'codex'], prefer: 'neo' },
  { key: 'regressao', label: 'Regressão', required: false, providers: ['claude', 'codex'], prefer: 'codex' },
  { key: 'operacao', label: 'Operação', required: false, providers: ['claude', 'codex'], prefer: 'claude' },
  { key: 'evidencias', label: 'Evidências', required: false, providers: ['claude', 'codex'], prefer: 'codex' },
  { key: 'arqueologo', label: 'Arqueólogo', required: false, providers: ['claude', 'codex'], prefer: 'claude' },
  { key: 'testes', label: 'Testes e régua', required: false, providers: ['claude', 'codex'], prefer: 'codex' },
  { key: 'seguranca', label: 'Segurança', required: false, providers: ['claude', 'codex'], prefer: 'claude' },
];
const ROLE_LABEL = Object.fromEntries(PAPEIS.map((papel) => [papel.key, papel.label]));

function lines(value: string) {
  return value.split('\n').map((line) => line.trim()).filter(Boolean);
}

function stepLabel(step: string) {
  const [key, papel] = step.split(':');
  return papel ? `${key} · ${ROLE_LABEL[papel] ?? papel}` : step;
}

function criteriaFromLines(value: string) {
  return lines(value).map((line, index) => {
    const [texto, verificacao = ''] = line.split('|');
    return { id: `C${index + 1}`, texto: texto.trim(), verificacao: verificacao.trim() };
  });
}

function defaultRoles(roster: CrewAgent[]) {
  const used = new Map<string, number>();
  const roles: Record<string, string> = {};
  for (const papel of PAPEIS.filter((item) => item.required)) {
    const fits = roster.filter((agent) => papel.providers.includes(agent.provider));
    const preferred = fits.filter((agent) => agent.provider === papel.prefer);
    const pool = preferred.length ? preferred : fits;
    // Espalha os papéis entre os bots do mesmo cérebro, e os proponentes nunca caem no mesmo bot.
    const choice = [...pool].sort((a, b) => (used.get(a.id) ?? 0) - (used.get(b.id) ?? 0))
      .find((agent) => papel.key !== 'proponente_b' || agent.id !== roles.proponente_a);
    if (choice) {
      roles[papel.key] = choice.id;
      used.set(choice.id, (used.get(choice.id) ?? 0) + 1);
    }
  }
  return roles;
}

export default function CrewStageDrawer({ room, threadId, roster, repo, initialStageId, onClose, onBack }: {
  room: CrewRoom; threadId: string; roster: CrewAgent[]; repo: string; initialStageId?: string;
  onClose: () => void; onBack?: () => void;
}) {
  const [stages, setStages] = useState<CrewStage[] | null>(null);
  const [selected, setSelected] = useState<CrewStageDetails | null>(null);
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  const refresh = useCallback(() => crew.stages(room.id, threadId).then(({ stages: latest }) => {
    setStages(latest);
    setError('');
  }, (cause: unknown) => setError(String(cause))), [room.id, threadId]);

  useEffect(() => { void refresh(); }, [refresh]);
  useEffect(() => {
    if (!initialStageId) return;
    let mounted = true;
    void crew.stage(initialStageId).then((details) => { if (mounted) setSelected(details); },
      (cause) => { if (mounted) setError(String(cause)); });
    return () => { mounted = false; };
  }, [initialStageId]);

  // As leituras do Planejador e os passos da receita podem gravar itens com a etapa aberta.
  const live = Boolean(selected?.root_id ||
    selected?.steps?.some((step) => step.roles.some((role) => LIVE.includes(role.status))));
  const selectedId = selected?.id;
  useEffect(() => {
    if (!live || !selectedId || busy) return;
    let mounted = true;
    const timer = window.setInterval(() => {
      void crew.stage(selectedId).then((details) => {
        if (mounted) setSelected((current) => current?.id === selectedId ? details : current);
      })
        .catch(() => undefined);
    }, 4000);
    return () => { mounted = false; window.clearInterval(timer); };
  }, [live, selectedId, busy]);

  async function act(run: () => Promise<CrewStageDetails>) {
    setBusy(true);
    setError('');
    try {
      const details = await run();
      setSelected(details);
      void refresh();
    } catch (cause) {
      setError(String(cause));
      if (selected) setSelected(await crew.stage(selected.id).catch(() => selected));
    } finally { setBusy(false); }
  }

  const author = (id: string | null) => id ? roster.find((agent) => agent.id === id)?.name ?? 'bot fora da sala' : 'Daniel';

  return <section className="crew-stage-drawer" data-detail={!!selected}>
    <header className="crew-stage-drawer-bar">
      {selected && <button type="button" className="crew-icon" aria-label="Voltar às etapas" title="Voltar às etapas"
        disabled={busy} onClick={() => setSelected(null)}><DesktopIcon name="back" size={16} /></button>}
      {!selected && onBack && <button type="button" className="crew-icon" aria-label="Voltar aos detalhes"
        disabled={busy} onClick={onBack}><DesktopIcon name="back" size={16} /></button>}
      <h3>{creating && !selected ? 'Nova etapa' : 'Etapas'} <small>{room.zion_domain}</small></h3>
      <button type="button" className="crew-icon" aria-label="Fechar etapas" title="Fechar etapas"
        onClick={onClose}><DesktopIcon name="close" size={17} /></button>
    </header>
    {error && <p role="alert" className="crew-stage-alert crew-error">{error}</p>}
    {selected
      ? <StageView key={selected.id} stage={selected} busy={busy} author={author} act={act} repo={repo} roster={roster} />
      : creating
        ? <div className="crew-stage-scroll"><NewStage busy={busy} roster={roster} onCancel={() => setCreating(false)} onCreate={(title, carta, papeis) => act(async () => {
            const created = await crew.createStage(room.id, threadId, { title, carta, papeis });
            setCreating(false);
            return created;
          })} /></div>
        : <div className="crew-stage-scroll">
          <div className="crew-stage-list-actions"><button type="button" className="crew-secondary" disabled={busy}
            onClick={() => setCreating(true)}><DesktopIcon name="plus" size={15} /> Nova etapa</button></div>
          {stages === null && !error && <p role="status">Carregando as etapas…</p>}
          {stages?.length === 0 && <p className="crew-stage-muted">Nenhuma etapa nesta conversa.</p>}
          <ul className="crew-stage-list">
            {stages?.map((stage) => <li key={stage.id}>
              <button type="button" className="crew-stage-list-entry" disabled={busy} onClick={() => act(() => crew.stage(stage.id))}>
                <span><strong>{stage.title}</strong><small>{STATUS[stage.status]} · Revisão {stage.revision}</small></span>
                <DesktopIcon name="chevron" size={16} />
              </button>
            </li>)}
          </ul>
        </div>}
  </section>;
}

function NewStage({ busy, roster, onCancel, onCreate }: {
  busy: boolean; roster: CrewAgent[]; onCancel: () => void;
  onCreate: (title: string, carta: Partial<CrewStageCarta> & { objetivo: string }, papeis: Record<string, string>) => void;
}) {
  const [title, setTitle] = useState('');
  const [objetivo, setObjetivo] = useState('');
  const [regras, setRegras] = useState('');
  const [criterios, setCriterios] = useState('');
  const [papeis, setPapeis] = useState<Record<string, string>>(() => defaultRoles(roster));
  const missing = PAPEIS.filter((papel) => papel.required && !papeis[papel.key]).map((papel) => papel.label);
  const sameProposer = !!papeis.proponente_a && papeis.proponente_a === papeis.proponente_b;

  function submit(event: FormEvent) {
    event.preventDefault();
    onCreate(title.trim(), { objetivo: objetivo.trim(), regras: lines(regras), criterios: criteriaFromLines(criterios) },
      Object.fromEntries(Object.entries(papeis).filter(([, bot]) => bot)));
  }

  return <form className="crew-stage-form" onSubmit={submit}>
    <TextInput label="Título" value={title} maxLength={160} required onChange={(event) => setTitle(event.target.value)} />
    <TextArea label="Objetivo" value={objetivo} rows={3} required onChange={(event) => setObjetivo(event.target.value)} />
    <TextArea label="Regras de negócio" hint="uma por linha" value={regras} rows={3} onChange={(event) => setRegras(event.target.value)} />
    <TextArea label="Critérios" hint="um por linha: critério | como verificar. O Guardião completa no passo E0." value={criterios} rows={3} onChange={(event) => setCriterios(event.target.value)} />
    <fieldset className="crew-stage-roles">
      <legend>Papéis</legend>
      {PAPEIS.map((papel) => {
        const options = roster.filter((agent) => papel.providers.includes(agent.provider));
        return <SelectInput key={papel.key} label={papel.required ? papel.label : `${papel.label} (opcional)`}
          compact value={papeis[papel.key] ?? ''} onChange={(event) => setPapeis({ ...papeis, [papel.key]: event.target.value })}>
          <option value="">{papel.required ? 'Escolha um bot' : 'Sem este papel'}</option>
          {options.map((agent) => <option key={agent.id} value={agent.id}>{agent.name} · {agent.provider}</option>)}
        </SelectInput>;
      })}
      {missing.length > 0 && <small className="crew-stage-missing">Faltam: {missing.join(', ')}.</small>}
      {sameProposer && <small className="crew-stage-missing">Os proponentes precisam ser bots diferentes.</small>}
    </fieldset>
    <div className="crew-stage-actions">
      <button type="submit" className="crew-primary"
        disabled={busy || !title.trim() || !objetivo.trim() || missing.length > 0 || sameProposer}>Criar etapa</button>
      <button type="button" className="crew-secondary" disabled={busy} onClick={onCancel}>Cancelar</button>
    </div>
  </form>;
}

function CartaEditor({ carta, busy, onSave, onCancel }: {
  carta: CrewStageCarta; busy: boolean; onSave: (carta: CrewStageCarta) => void; onCancel: () => void;
}) {
  const [objetivo, setObjetivo] = useState(carta.objetivo);
  const [conceitos, setConceitos] = useState(carta.conceitos.map((item) => `${item.termo} | ${item.definicao}`).join('\n'));
  const [regras, setRegras] = useState(carta.regras.join('\n'));
  const [exclusoes, setExclusoes] = useState(carta.exclusoes.join('\n'));
  const [criterios, setCriterios] = useState(carta.criterios.map((item) => `${item.texto} | ${item.verificacao}`).join('\n'));
  const [duvidas, setDuvidas] = useState(carta.duvidas.join('\n'));

  return <form className="crew-stage-form" onSubmit={(event) => {
    event.preventDefault();
    onSave({
      objetivo: objetivo.trim(), regras: lines(regras), exclusoes: lines(exclusoes), duvidas: lines(duvidas),
      conceitos: lines(conceitos).map((line) => {
        const [termo, definicao = ''] = line.split('|');
        return { termo: termo.trim(), definicao: definicao.trim() || termo.trim() };
      }),
      criterios: criteriaFromLines(criterios),
    });
  }}>
    <TextArea label="Objetivo" value={objetivo} rows={3} required onChange={(event) => setObjetivo(event.target.value)} />
    <TextArea label="Conceitos" hint="termo | definição" value={conceitos} rows={3} onChange={(event) => setConceitos(event.target.value)} />
    <TextArea label="Regras de negócio" value={regras} rows={3} onChange={(event) => setRegras(event.target.value)} />
    <TextArea label="Exclusões" value={exclusoes} rows={2} onChange={(event) => setExclusoes(event.target.value)} />
    <TextArea label="Critérios" hint="critério | como verificar" value={criterios} rows={4} onChange={(event) => setCriterios(event.target.value)} />
    <TextArea label="Dúvidas abertas" value={duvidas} rows={2} onChange={(event) => setDuvidas(event.target.value)} />
    <div className="crew-stage-actions">
      <button type="submit" className="crew-primary" disabled={busy || !objetivo.trim()}>Salvar nova revisão</button>
      <button type="button" className="crew-secondary" disabled={busy} onClick={onCancel}>Cancelar</button>
    </div>
  </form>;
}

function StepsView({ stage, busy, repo, act }: {
  stage: CrewStageDetails; busy: boolean; repo: string;
  act: (run: () => Promise<CrewStageDetails>) => Promise<void>;
}) {
  if (!Object.keys(stage.papeis ?? {}).length) return null;

  // Um clique repetido não duplica o passo: o core recusa um segundo despacho do mesmo papel enquanto o primeiro roda.
  function run(step: CrewStageStep) {
    return act(() => crew.runStageStep(stage.id, step.step, crypto.randomUUID(), repo || null));
  }

  return <section aria-label="Passos da receita">
    <h4>Passos da receita {repo && <small>Leitura de {repo}</small>}</h4>
    <ol className="crew-stage-steps">
      {stage.steps.map((step) => {
        const retry = step.roles.some((role) => step.pending.includes(role.papel) && role.status !== 'pendente');
        return <li key={step.step}>
          <div className="crew-stage-step-head">
            <strong>{step.step} · {step.label}</strong>
            {step.step <= 'E3' && <button type="button" className="crew-secondary" disabled={busy || !step.available} title={step.reason ?? undefined}
              onClick={() => run(step)}>{retry ? 'Rodar de novo' : 'Rodar'}</button>}
          </div>
          {!step.available && step.reason && <small className="crew-stage-muted">{step.reason}</small>}
          <ul>
            {step.roles.map((role) => <li key={role.papel} className={`crew-stage-role crew-stage-role--${role.status}`}>
              <span>{role.label}</span>
              <span className="crew-stage-role-status">{ROLE_STATUS[role.status] ?? role.status}</span>
              {role.reason && <small>{role.reason}</small>}
            </li>)}
          </ul>
        </li>;
      })}
    </ol>
  </section>;
}

type StageTab = 'overview' | 'plan' | 'charter' | 'activity' | 'revisions';

function StageView({ stage, busy, author, act, repo, roster }: {
  stage: CrewStageDetails; busy: boolean; author: (id: string | null) => string; repo: string; roster: CrewAgent[];
  act: (run: () => Promise<CrewStageDetails>) => Promise<void>;
}) {
  const id = useId();
  const [tab, setTab] = useState<StageTab>('overview');
  const [draftRevision, setDraftRevision] = useState(stage.revision);
  const [proposta, setProposta] = useState(stage.current.proposta);
  const [diff, setDiff] = useState<CrewStageDiff | null>(null);
  const [diffError, setDiffError] = useState('');
  const [comparing, setComparing] = useState(false);
  const [from, setFrom] = useState(Math.max(1, stage.revision - 1));
  const [refusal, setRefusal] = useState<Record<string, CrewStageRefusal>>({});
  const [editingCarta, setEditingCarta] = useState(false);
  const [editingPlan, setEditingPlan] = useState(false);
  const closed = stage.status === 'aprovada' || stage.status === 'cancelada';
  const manual = !stage.root_id && !closed;
  const planEditing = manual && editingPlan;
  const carta = stage.current.carta;
  const hasPlan = stage.current.proposta.trim().length > 0;
  const planLabel = stage.root_id ? 'Plano' : 'Proposta';
  const overviewAction = (manual && stage.status === 'carta') || (!hasPlan && !stage.root_id)
    ? { tab: 'charter', icon: 'book', title: 'Carta da etapa', hint: 'Objetivo e critérios de aceite', label: 'Ver carta' } as const
    : hasPlan
      ? { tab: 'plan', icon: 'file', title: stage.root_id ? 'Plano consolidado' : 'Proposta consolidada', hint: undefined,
          label: stage.root_id ? 'Ler plano' : 'Ler proposta' } as const
      : { tab: 'activity', icon: 'clock', title: 'Andamento do plano', hint: 'Tarefas e pendências', label: 'Ver atividade' } as const;
  const tabs: { value: StageTab; label: string }[] = [
    { value: 'overview', label: 'Visão geral' },
    { value: 'plan', label: planLabel },
    { value: 'charter', label: 'Carta' },
    { value: 'activity', label: 'Atividade' },
    { value: 'revisions', label: 'Revisões' },
  ];

  if (draftRevision !== stage.revision) {
    setDraftRevision(stage.revision);
    setProposta(stage.current.proposta);
    setFrom(Math.max(1, stage.revision - 1));
    setDiff(null);
    setDiffError('');
    setEditingCarta(false);
    setEditingPlan(false);
  }

  function selectTab(next: StageTab) {
    setTab(next);
    document.getElementById(`${id}-tab-${next}`)?.focus();
  }

  function panel(name: StageTab) {
    return { id: `${id}-panel-${name}`, role: 'tabpanel', 'aria-labelledby': `${id}-tab-${name}`, hidden: tab !== name, tabIndex: 0 };
  }

  async function showDiff() {
    setComparing(true);
    setDiff(null);
    setDiffError('');
    try {
      setDiff(await crew.stageDiff(stage.id, from, stage.revision));
    } catch (cause) {
      setDiffError(String(cause));
    } finally {
      setComparing(false);
    }
  }

  const diffText = diff?.from === from && diff.to === stage.revision
    ? [diff.carta, diff.proposta].filter(Boolean).join('\n\n')
    : null;

  return <div className="crew-stage-view">
    <header className="crew-stage-heading">
      <h3>{stage.title}</h3>
      <div className="crew-stage-meta">
        <span className={`crew-stage-status crew-stage-status--${stage.status}`}>{STATUS[stage.status]}</span>
        <small title={stage.revision_hash}>Revisão {stage.revision}</small>
      </div>
    </header>

    <CrewTabs id={id} label="Seções da etapa" value={tab} tabs={tabs} onChange={setTab} />

    <section {...panel('overview')} className="crew-stage-pane">
      {tab === 'overview' && <>
        <section className="crew-stage-objective" aria-label="Objetivo">
          <h4>Objetivo</h4>
          <div className="crew-md-preview crew-stage-prose"><RichMarkdown mermaid>{carta.objetivo}</RichMarkdown></div>
        </section>
        {stage.status === 'bloqueada' && <section className="crew-stage-blockers" aria-label="Etapa bloqueada">
          <h4>Etapa bloqueada</h4>
          <p>{stage.blocked_reason ?? 'Sem motivo registrado.'}</p>
          {manual && <button type="button" className="crew-secondary" disabled={busy}
            onClick={() => act(() => crew.unblockStage(stage.id, stage.version))}>Desbloquear</button>}
        </section>}
        {stage.blockers.length > 0 && !closed && <section className="crew-stage-blockers" aria-label="Bloqueios">
          <h4>O que impede a aprovação</h4>
          <ul>{stage.blockers.map((item, index) => <li key={`${item.code}-${index}`}>{item.message}</li>)}</ul>
        </section>}
        <div className="crew-stage-callout">
          <span className="crew-stage-callout-icon"><DesktopIcon name={overviewAction.icon} size={20} /></span>
          <div>
            <strong>{overviewAction.title}</strong>
            {overviewAction.hint && <small>{overviewAction.hint}</small>}
          </div>
          <button className="crew-primary" type="button" onClick={() => selectTab(overviewAction.tab)}>
            {overviewAction.label}
            <DesktopIcon name="chevron" size={15} />
          </button>
        </div>
        {manual && <footer className="crew-stage-approve">
          <button type="button" className="crew-secondary" disabled={busy || stage.blockers.length > 0}
            title={stage.blockers.length ? 'Resolva os bloqueios antes de aprovar.' : `Aprova o hash ${stage.revision_hash}`}
            onClick={() => act(() => crew.approveStage(stage.id, stage.revision_hash))}>
            <DesktopIcon name="check" size={15} /> Aprovar revisão {stage.revision}
          </button>
          <button type="button" className="crew-stage-danger" disabled={busy}
            onClick={() => act(() => crew.cancelStage(stage.id, stage.version))}>Cancelar etapa</button>
        </footer>}
      </>}
    </section>

    <section {...panel('plan')} className={`crew-stage-pane${tab === 'plan' && hasPlan && !planEditing ? ' crew-stage-pane--reader' : ''}`}>
      {tab === 'plan' && <>
        {manual && !planEditing && <div className="crew-stage-actions">
          <button type="button" className="crew-secondary" disabled={busy} onClick={() => setEditingPlan(true)}>
            <DesktopIcon name="edit" size={15} /> {hasPlan ? 'Editar proposta' : 'Escrever proposta'}
          </button>
        </div>}
        {planEditing ? <form className="crew-stage-form" onSubmit={(event) => {
          event.preventDefault();
          if (proposta !== stage.current.proposta) void act(() => crew.reviseStage(stage.id, stage.revision, { proposta }));
        }}>
          <TextArea label="Proposta consolidada" value={proposta} rows={10} disabled={busy}
            onChange={(event) => setProposta(event.target.value)} />
          <div className="crew-stage-actions">
            <button type="submit" className="crew-primary" disabled={busy || proposta === stage.current.proposta}>Salvar revisão {stage.revision + 1}</button>
            <button type="button" className="crew-secondary" disabled={busy} onClick={() => {
              setProposta(stage.current.proposta);
              setEditingPlan(false);
            }}>Cancelar</button>
          </div>
        </form>
          : hasPlan ? <div className="crew-md crew-md--fill crew-stage-reader">
            <CrewMarkdownPreview id={`${id}-reader`} fileName={stage.root_id ? 'plano consolidado' : 'proposta consolidada'}
              value={stage.current.proposta} />
          </div>
            : <p className="crew-stage-muted">{stage.root_id ? 'O plano aparece aqui quando for consolidado.' : 'Nenhuma proposta registrada.'}</p>}
      </>}
    </section>

    <section {...panel('charter')} className="crew-stage-pane">
      {manual && editingCarta
        ? <CartaEditor carta={carta} busy={busy} onCancel={() => setEditingCarta(false)}
            onSave={(next) => act(() => crew.reviseStage(stage.id, stage.revision, { carta: next }))} />
        : tab === 'charter' && <>
          {manual && <div className="crew-stage-actions">
            {stage.status === 'carta' && <button type="button" className="crew-primary"
              disabled={busy || carta.criterios.length === 0 || carta.criterios.some((item) => !item.verificacao)}
              title={carta.criterios.some((item) => !item.verificacao) ? 'Todo critério precisa dizer como será verificado.' : undefined}
              onClick={() => act(() => crew.approveCarta(stage.id, stage.revision_hash))}>Aprovar carta</button>}
            <button type="button" className="crew-secondary" disabled={busy}
              title="Mudar a carta pede nova aprovação, e os pareceres dados sobre a anterior deixam de contar."
              onClick={() => setEditingCarta(true)}><DesktopIcon name="edit" size={15} /> Editar carta</button>
          </div>}
          <section className="crew-stage-objective" aria-label="Objetivo da carta">
            <h4>Objetivo</h4>
            <div className="crew-md-preview crew-stage-prose"><RichMarkdown mermaid>{carta.objetivo}</RichMarkdown></div>
          </section>
          {carta.criterios.length > 0 && <section className="crew-stage-section" aria-label="Critérios de aceite">
            <h4>Critérios de aceite</h4>
            <ol className="crew-stage-criteria">
              {carta.criterios.map((item) => <li key={item.id}>
                <strong>{item.id}</strong>
                <div><p>{item.texto}</p>
                  <small className={item.verificacao ? '' : 'crew-stage-missing'}>
                    {item.verificacao ? `Verificação: ${item.verificacao}` : 'Sem verificação'}
                  </small>
                </div>
              </li>)}
            </ol>
          </section>}
          {carta.conceitos.length > 0 && <section className="crew-stage-section" aria-label="Conceitos">
            <h4>Conceitos</h4>
            <dl className="crew-stage-concepts">{carta.conceitos.map((item) => <div key={item.termo}>
              <dt>{item.termo}</dt><dd>{item.definicao}</dd>
            </div>)}</dl>
          </section>}
          {([
            ['Regras de negócio', carta.regras],
            ['Exclusões', carta.exclusoes],
            ['Dúvidas abertas', carta.duvidas],
          ] as const).filter(([, items]) => items.length > 0).map(([label, items]) => <section key={label}
            className="crew-stage-section" aria-label={label}>
            <h4>{label}</h4>
            <ul className="crew-stage-bullets">{items.map((item) => <li key={item}>{item}</li>)}</ul>
          </section>)}
        </>}
    </section>

    <section {...panel('activity')} className="crew-stage-pane">
      {tab === 'activity' && <>
        {stage.root_id && <CrewPlannerCard key={stage.root_id} id={stage.root_id} roster={roster} inStage />}
        <StepsView stage={stage} busy={busy} repo={repo} act={act} />
        <section className="crew-stage-section" aria-label="Pareceres e achados">
          <h4>Pareceres e achados <small>{stage.items.length}</small></h4>
          {stage.items.length === 0 && <p className="crew-stage-muted">Nenhum parecer ainda.</p>}
          <ul className="crew-stage-items">
            {stage.items.map((item) => {
              const stale = stage.carta_desde !== null && item.born_in_revision < stage.carta_desde;
              return <li key={item.id} className={`crew-stage-item crew-stage-item--${item.status}${stale ? ' crew-stage-item--stale' : ''}`}>
                <div className="crew-stage-item-head">
                  <strong>{KIND[item.kind]}</strong>
                  <span className="crew-stage-item-status">{stale ? 'carta anterior · ' : ''}{ITEM_STATUS[item.status]}{item.motivo_recusa ? ` · ${item.motivo_recusa.replace(/_/g, ' ')}` : ''}</span>
                </div>
                <small>{stepLabel(item.step)} · {author(item.author_bot_id)}{item.gravidade && <> · <span className={`crew-stage-gravity crew-stage-gravity--${item.gravidade}`}>{item.gravidade}</span></>}</small>
                {item.alvo && <p><strong>{item.alvo}</strong>{item.criterio ? ` · ${item.criterio}` : ''}{item.padrao ? ` · ${item.padrao}` : ''}</p>}
                {item.evidencia && <p className="crew-stage-evidence">{item.evidencia}</p>}
                {item.body && <div className="crew-md-preview crew-stage-prose"><RichMarkdown mermaid>{item.body}</RichMarkdown></div>}
                {!closed && (item.kind === 'achado' || item.kind === 'conferencia') && (item.status === 'aberto' || item.status === 'respondido') &&
                  <div className="crew-stage-actions">
                    <button type="button" className="crew-secondary" disabled={busy}
                      onClick={() => act(() => crew.decideStageItem(stage.id, item, 'aceito'))}>Aceitar</button>
                    <SelectInput label="Motivo da recusa" hideLabel compact value={refusal[item.id] ?? ''}
                      onChange={(event) => setRefusal({ ...refusal, [item.id]: event.target.value as CrewStageRefusal })}>
                      <option value="" disabled>Motivo da recusa</option>
                      {REFUSALS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                    </SelectInput>
                    <button type="button" className="crew-stage-danger" disabled={busy || !refusal[item.id]}
                      onClick={() => act(() => crew.decideStageItem(stage.id, item, 'recusado', refusal[item.id]))}>Recusar</button>
                  </div>}
              </li>;
            })}
          </ul>
        </section>
      </>}
    </section>

    <section {...panel('revisions')} className="crew-stage-pane">
      {tab === 'revisions' && <>
        <div className="crew-stage-revision">
          <strong>Revisão {stage.revision}</strong>
          <code title={stage.revision_hash}>{stage.revision_hash.slice(0, 10)}</code>
        </div>
        {stage.revision > 1 ? <section className="crew-stage-section" aria-label="Comparação de revisões">
          <h4>Comparar revisões</h4>
          <div className="crew-stage-actions">
            <SelectInput label="Revisão de origem" hideLabel compact value={from} disabled={comparing} onChange={(event) => {
              setFrom(Number(event.target.value));
              setDiffError('');
            }}>
              {Array.from({ length: stage.revision - 1 }, (_, index) => index + 1).map((value) =>
                <option key={value} value={value}>Revisão {value}</option>)}
            </SelectInput>
            <span className="crew-stage-muted">com a revisão {stage.revision}</span>
            <button type="button" className="crew-secondary" disabled={comparing}
              onClick={() => void showDiff()}>{comparing ? 'Comparando…' : 'Comparar'}</button>
          </div>
          {diffError && <p role="alert" className="crew-error">{diffError}</p>}
          {diffText !== null && (diffText ? <pre className="crew-stage-diff" tabIndex={0}>{diffText.split('\n').map((line, index) =>
            <span key={index} className={line.startsWith('+') && !line.startsWith('+++') ? 'add'
              : line.startsWith('-') && !line.startsWith('---') ? 'del' : ''}>{line}{'\n'}</span>)}</pre>
            : <p className="crew-stage-muted">Sem diferença entre as revisões.</p>)}
        </section> : <p className="crew-stage-muted">Esta etapa ainda está na primeira revisão.</p>}
        {stage.approvals.length > 0 && <section className="crew-stage-section" aria-label="Aprovações">
          <h4>Aprovações</h4>
          <ul className="crew-stage-bullets">{stage.approvals.map((item) => <li key={item.id}>
            {item.kind === 'carta' ? 'Carta' : 'Revisão'} aprovada na revisão {item.revision}
          </li>)}</ul>
        </section>}
      </>}
    </section>
  </div>;
}
