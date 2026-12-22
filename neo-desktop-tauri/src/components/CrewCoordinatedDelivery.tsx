import { useState } from 'react';
import { crew, type CrewIntegration, type CrewRepoDelivery } from '../lib/crew';
import { testCommandSummary } from '../lib/crewDetails';
import CrewDialog, { CrewDialogActions } from './CrewDialog';
import { CrewButton } from './CrewFormControls';

export default function CrewCoordinatedDelivery({
  taskId, revision, deliveries, integration, passed, canIntegrate, sourceAssignment,
}: {
  taskId: string;
  revision: number;
  deliveries: CrewRepoDelivery[];
  integration?: CrewIntegration;
  passed?: number;
  canIntegrate: boolean;
  sourceAssignment?: string | null;
}) {
  const [local, setLocal] = useState<CrewIntegration>();
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [diff, setDiff] = useState<string>();
  const progress = local ?? integration;
  const pending = deliveries.filter((item) =>
    item.head_sha !== item.base_sha && !progress?.integrated[item.resource_id]);

  async function integrate() {
    setBusy(true);
    setError('');
    try {
      const result = await crew.integrateWorkspace(taskId, revision, deliveries);
      setLocal(result.integration);
      setConfirm(false);
    } catch (problem) {
      setError(String(problem));
    } finally {
      setBusy(false);
    }
  }

  async function openDiff(id: string) {
    setError('');
    try {
      setDiff(await crew.local('diff', id));
    } catch (problem) {
      setError(String(problem));
    }
  }

  return <div className="crew-task-card">
    {progress?.state === 'partial' && <p role="status">Integração parcial</p>}
    {progress?.state === 'integrated' && <p role="status">Integração concluída</p>}
    {passed !== undefined && <p>{testCommandSummary(passed)} na composição.</p>}
    <ol className="crew-activity-list" aria-label="Entrega por repositório">
      {deliveries.map((item) => {
        const merged = progress?.integrated[item.resource_id];
        const problem = progress?.errors[item.resource_id];
        return <li key={item.resource_id}>
          {item.alias} · {item.target} · <code title={item.base_sha}>{item.base_sha.slice(0, 12)}</code>
          {' → '}<code title={item.head_sha}>{item.head_sha.slice(0, 12)}</code>
          {item.head_sha === item.base_sha ? ' · Sem alterações' : merged
            ? <> · Integrado em <code title={merged}>{merged.slice(0, 12)}</code></>
            : ' · Pendente'}
          {problem && <div>{problem}</div>}
        </li>;
      })}
    </ol>
    {sourceAssignment && <button type="button" className="crew-secondary" onClick={() => void openDiff(sourceAssignment)}>
      Ver diff da composição
    </button>}
    {canIntegrate && pending.length > 0 && <button type="button" className="crew-secondary"
      onClick={() => { setError(''); setConfirm(true); }}>
      {progress ? 'Retentar integração…' : 'Integrar no Mac…'}
    </button>}
    {error && !confirm && <p className="crew-error" role="alert">{error}</p>}
    {confirm && <CrewDialog title="Integrar repositórios no Mac" icon="check" busy={busy}
      onClose={() => setConfirm(false)} description="Os commits serão integrados nos checkouts locais nesta ordem.">
      <ol>{pending.map((item) => <li key={item.resource_id}>{item.alias} · {item.target} ·{' '}
        <code title={item.head_sha}>{item.head_sha.slice(0, 12)}</code></li>)}</ol>
      {error && <p className="crew-error" role="alert">{error}</p>}
      <CrewDialogActions>
        <CrewButton disabled={busy} onClick={() => setConfirm(false)}>Cancelar</CrewButton>
        <CrewButton variant="primary" disabled={busy} onClick={() => void integrate()}>Confirmar integração</CrewButton>
      </CrewDialogActions>
    </CrewDialog>}
    {diff !== undefined && <CrewDialog title="Alterações da composição" icon="zion" onClose={() => setDiff(undefined)}>
      <pre className="crew-diff">{diff}</pre>
    </CrewDialog>}
  </div>;
}
