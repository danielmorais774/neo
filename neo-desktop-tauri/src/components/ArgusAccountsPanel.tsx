import { invoke } from '@tauri-apps/api/core';
import { useEffect, useState } from 'react';

type Account = {
  id: string;
  label: string | null;
  binding: string | null;
  state: string;
  allowed: boolean;
};

type Catalog = { paired: boolean; accounts: Account[] };

const stateLabels: Record<string, string> = {
  needs_reauth: 'Reconecte a conta no Argus',
  scope_missing: 'Permissão de leitura pendente no Argus',
  source_unavailable: 'Conta indisponível no Argus',
};

export default function ArgusAccountsPanel() {
  const [catalog, setCatalog] = useState<Catalog>();
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState('');
  const [copied, setCopied] = useState('');

  async function refresh() {
    setCatalog(await invoke<Catalog>('argus_local_accounts'));
  }

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError('');
    setCopied('');
    try {
      await action();
    } catch (failure) {
      setError(typeof failure === 'string' ? failure : 'Não foi possível concluir a operação.');
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    let active = true;
    void invoke<Catalog>('argus_local_accounts').then(
      value => { if (active) setCatalog(value); },
      failure => { if (active) setError(typeof failure === 'string' ? failure : 'Contas locais indisponíveis.'); },
    ).finally(() => { if (active) setBusy(false); });
    return () => { active = false; };
  }, []);

  return <div className="settings-section">
    <div className="settings-section-title">
      <h3>Contas conectadas</h3>
    </div>
    {error && <p role="alert">{error}</p>}
    {!busy && !error && catalog?.accounts.length === 0 && <p>Nenhuma conta do Drive encontrada no Argus.</p>}
    {catalog && !catalog.paired && catalog.accounts.length > 0 && <p>Pareie este Mac para permitir o acesso pelo Neo.</p>}
    {catalog?.accounts.map(account => <div key={account.id} className="argus-account-row">
      <div>
        <strong>{account.label ?? account.id}</strong>
        <small>{account.state === 'ready'
          ? account.allowed ? 'Acesso permitido' : 'Acesso pendente'
          : stateLabels[account.state] ?? 'Conta indisponível no Argus'}</small>
      </div>
      <button type="button" className="argus-account-action" disabled={busy || !catalog.paired || !account.binding || (!account.allowed && account.state !== 'ready')}
        onClick={() => void run(async () => {
          await invoke('argus_set_local_account', { id: account.id, binding: account.binding, allowed: !account.allowed });
          await refresh();
        })}>{account.allowed ? 'Remover acesso' : 'Permitir acesso'}</button>
      {account.allowed && account.state === 'ready' && <button type="button" className="argus-account-action" disabled={busy}
        onClick={() => void run(async () => {
          await navigator.clipboard.writeText(`drive-local:${account.id}`);
          setCopied(account.id);
        })}>{copied === account.id ? 'Copiado' : 'Copiar seletor'}</button>}
    </div>)}
    <button type="button" className="argus-account-action" disabled={busy} onClick={() => void run(refresh)}>
      {busy ? 'Consultando…' : 'Atualizar contas'}
    </button>
    {catalog?.paired && catalog.accounts.length > 0 && <div className="argus-hosted-action">
      <p>Para usar o Drive com o Mac desligado, autorize a mesma conta no Neo Panel.</p>
      <button type="button" className="argus-account-action" disabled={busy}
        onClick={() => void run(() => invoke('argus_open_hosted_drive'))}>Disponibilizar no Neo Panel</button>
    </div>}
  </div>;
}
