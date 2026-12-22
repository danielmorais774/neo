import { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router-dom';
import { currentSession, ensureFreshToken } from './lib/auth';
import Icon, { type IconName } from './ui/Icon';
import './IntegrationsPanel.css';

const GOOGLE_API = '/api/v1/integrations/google';
const DRIVE_API = '/api/v1/argus/drive';
const GOOGLE_APPS = [
  { id: 'google-drive', name: 'Google Drive', category: 'Arquivos', icon: 'file', description: 'Pesquise e abra arquivos das contas que você autorizar.' },
  { id: 'gmail', name: 'Gmail', category: 'E-mail', icon: 'chat', description: 'Autorize o acesso de leitura a uma conta do Gmail.' },
] as const satisfies ReadonlyArray<{ id: string; name: string; category: string; icon: IconName; description: string }>;

type GoogleApp = (typeof GOOGLE_APPS)[number];
type Account = { app_id: GoogleApp['id']; connection_id: string; account_label: string | null; state: string };

class RequestError extends Error {
  readonly code?: string;
  constructor(message: string, code?: string) { super(message); this.code = code; }
}

const LABELS: Record<string, string> = {
  ready: 'Autorizada',
  needs_reauth: 'Reconexão necessária',
  scope_missing: 'Permissão de leitura pendente',
  scope_denied: 'Acesso negado',
  connection_revoked: 'Desconectada',
  source_unavailable: 'Serviço indisponível',
  deadline_exceeded: 'Prazo da operação atingido',
  budget_exhausted: 'Limite da operação atingido',
  title_incomplete: 'A busca não conseguiu confirmar todos os títulos.',
};

async function request<T>(path: string, method = 'GET', body?: object): Promise<T> {
  await ensureFreshToken();
  const session = currentSession();
  if (!session) throw new Error('Entre com sua conta Neo para gerenciar as integrações.');
  const headers: Record<string, string> = { Authorization: `Bearer ${session.accessToken}` };
  if (body) headers['Content-Type'] = 'application/json';
  const response = await fetch(path, {
    method, headers, body: body ? JSON.stringify(body) : undefined, redirect: 'error', cache: 'no-store',
  });
  if (response.status === 204) return undefined as T;
  const document = await response.json();
  if (!response.ok) {
    throw new RequestError(LABELS[document.error?.code] ?? document.detail ?? 'Não foi possível concluir a operação.', document.error?.code);
  }
  return document as T;
}

export default function IntegrationsPanel() {
  const [params, setParams] = useSearchParams();
  const { hash } = useLocation();
  const navigate = useNavigate();
  const activeApp = GOOGLE_APPS.find(app => app.id === params.get('app'));
  const fromArgusDesktop = activeApp?.id === 'google-drive' && params.get('from') === 'argus-desktop';
  const requestId = /^#argus-client=([A-Za-z0-9_-]{32})$/.exec(hash)?.[1];
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [loading, setLoading] = useState(true);
  const [catalogError, setCatalogError] = useState('');
  const [notConfigured, setNotConfigured] = useState(false);
  const [actionError, setActionError] = useState('');
  const [busy, setBusy] = useState(false);
  const [code, setCode] = useState('');
  const [approved, setApproved] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);

  const refresh = useCallback(async () => {
    setLoading(true);
    setCatalogError('');
    setNotConfigured(false);
    try {
      const catalog = await request<{ accounts: Account[] }>(`${GOOGLE_API}/accounts`);
      setAccounts(catalog.accounts);
    } catch (error) {
      if (error instanceof RequestError && error.code === 'integration_not_configured') {
        setAccounts([]);
        setNotConfigured(true);
      } else {
        setCatalogError(error instanceof Error ? error.message : 'O catálogo Google está indisponível.');
      }
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void refresh(); }, [refresh]);
  useEffect(() => {
    if (activeApp && dialog.current && !dialog.current.open) dialog.current.showModal();
  }, [activeApp]);

  function close() {
    setActionError('');
    setParams({}, { replace: true });
  }

  async function perform(action: () => Promise<void>) {
    setBusy(true);
    setActionError('');
    try {
      await action();
    } catch (error) {
      setActionError(error instanceof Error ? error.message : 'Não foi possível concluir a operação.');
    } finally {
      setBusy(false);
    }
  }

  function connect(app: GoogleApp, account?: Account) {
    return perform(async () => {
      const data = await request<{ authorization_url: string }>(`${GOOGLE_API}/authorize`, 'POST', {
        app_id: app.id, connection_id: account?.connection_id,
      });
      const url = new URL(data.authorization_url);
      if (url.origin !== 'https://accounts.google.com' || url.pathname !== '/o/oauth2/v2/auth') {
        throw new Error('O endereço de autorização do Google é inválido.');
      }
      window.location.assign(url.href);
    });
  }

  function disconnect(account: Account) {
    if (!window.confirm(`Desconectar ${account.account_label ?? 'esta conta'} do Neo?`)) return;
    return perform(async () => {
      await request<void>(`${GOOGLE_API}/accounts/${encodeURIComponent(account.connection_id)}`, 'DELETE');
      await refresh();
    });
  }

  const activeAccounts = accounts.filter(account => account.app_id === activeApp?.id && account.state !== 'connection_revoked');

  return (
    <div className="integrations-page">
      <header className="integrations-header">
        <div>
          <h1>Integrações</h1>
          <p>Conecte suas contas pelo login do próprio aplicativo.</p>
        </div>
        <button className="integration-action" type="button" disabled={loading || busy} onClick={() => void refresh()}>
          <Icon name="refresh" /> Atualizar
        </button>
      </header>

      {requestId && <form className="integration-approval" onSubmit={event => {
        event.preventDefault();
        void perform(async () => {
          await request<void>(`${DRIVE_API}/client/approve`, 'POST', { client_id: requestId, verification_code: code });
          setApproved(true);
          navigate('/integracoes', { replace: true });
        });
      }}>
        <div><h2>Autorizar o Argus</h2><label htmlFor="argus-code">Código exibido no terminal</label></div>
        <input id="argus-code" value={code} autoComplete="off" maxLength={8}
          onChange={event => setCode(event.target.value.trim().toUpperCase())} />
        <button className="integration-action primary" disabled={busy || !/^[0-9A-F]{8}$/.test(code)}>Autorizar</button>
      </form>}
      {approved && <p role="status">Argus autorizado. Volte ao terminal.</p>}
      {actionError && !activeApp && <p role="alert" className="integration-error">{actionError}</p>}
      {catalogError && <p role="alert" className="integration-error">{catalogError}</p>}
      {notConfigured && <p role="status">As integrações Google ainda não foram configuradas neste Neo.</p>}

      <div className="integration-grid">
        {GOOGLE_APPS.map(app => {
          const connected = accounts.filter(account => account.app_id === app.id && account.state !== 'connection_revoked');
          const authorized = connected.filter(account => account.state === 'ready').length;
          const status = loading ? 'Consultando' : notConfigured ? 'Não configurada' : catalogError ? 'Indisponível' : connected.length > authorized
            ? 'Atenção na conexão' : authorized === 1 ? '1 conta conectada' : authorized > 1
              ? `${authorized} contas conectadas` : 'Sem contas conectadas';
          return <article className="integration-card" key={app.id}>
            <div className="integration-card-top">
              <span className="integration-icon" data-app={app.id}><Icon name={app.icon} /></span>
              <span className="integration-status"
                data-ready={!catalogError && !notConfigured && authorized > 0 && authorized === connected.length ? 'true' : undefined}>{status}</span>
            </div>
            <div><div className="integration-category">{app.category}</div><h2>{app.name}</h2><p>{app.description}</p></div>
            <button className="integration-action" type="button" disabled={loading || busy}
              onClick={() => { setActionError(''); setParams({ app: app.id }); }}>
              {connected.length ? 'Gerenciar contas' : 'Conectar'}
            </button>
          </article>;
        })}
        <article className="integration-card">
          <div className="integration-card-top"><span className="integration-icon" data-app="spotify"><Icon name="music" /></span></div>
          <div><div className="integration-category">Música</div><h2>Spotify</h2><p>Conecte o Spotify para controlar a reprodução pelo Neo.</p></div>
          <Link className="integration-action" to="/musica">Configurar em Música</Link>
        </article>
      </div>

      {activeApp && <dialog ref={dialog} className="integration-dialog" aria-labelledby="integration-title"
        onCancel={event => { event.preventDefault(); close(); }}>
        <header className="integration-dialog-header">
          <div className="integration-app-title">
            <span className="integration-icon" data-app={activeApp.id}><Icon name={activeApp.icon} /></span>
            <div><h2 id="integration-title">{activeApp.name}</h2><p>Contas autorizadas via OAuth</p></div>
          </div>
          <button className="integration-action" type="button" onClick={close}>Fechar</button>
        </header>
        {catalogError && <p role="alert" className="integration-error">{catalogError}</p>}
        {notConfigured && <p role="status">Esta integração ainda não foi configurada neste Neo.</p>}
        {actionError && <p role="alert" className="integration-error">{actionError}</p>}
        {fromArgusDesktop && !notConfigured && !catalogError && <p>
          Para usar o Drive com o Mac desligado, use a conta Neo do pareamento e escolha a mesma conta Google
          que você conectou no Argus. Se ela já estiver autorizada aqui, você pode usá-la.
        </p>}
        <section className="integration-accounts">
          {!activeAccounts.length && !catalogError && !notConfigured && <p>Nenhuma conta conectada.</p>}
          {activeAccounts.map(account => <div className="integration-account" key={account.connection_id}>
            <div><strong>{account.account_label ?? activeApp.name}</strong><small>{LABELS[account.state] ?? account.state}</small></div>
            <div className="integration-account-actions">
              {activeApp.id === 'google-drive' && <button className="integration-action" type="button"
                onClick={() => void perform(async () => {
                  await navigator.clipboard.writeText(`drive-hospedado:${account.connection_id}`);
                })}>Copiar seletor</button>}
              <button className="integration-action" type="button" disabled={busy || !!catalogError}
                onClick={() => void connect(activeApp, account)}>Reconectar</button>
              <button className="integration-action danger" type="button" disabled={busy || !!catalogError}
                onClick={() => void disconnect(account)}>Desconectar</button>
            </div>
          </div>)}
          <button className="integration-action primary" type="button" disabled={busy || loading || !!catalogError || notConfigured}
            onClick={() => void connect(activeApp)}>Conectar conta</button>
        </section>
        {!catalogError && !notConfigured && activeApp.id === 'google-drive' && activeAccounts.length > 0 && <DriveLookup accounts={activeAccounts} />}
      </dialog>}
    </div>
  );
}

type Hit = { result_id: string; title: string; reference: Record<string, unknown>; verification_status: string };
type SearchResult = { status: string; results: Hit[]; coverage: Array<{ error?: { code: string } }> };
type Content = { content_base64: string; media_type?: string | null; truncated: boolean };

function DriveLookup({ accounts }: { accounts: Account[] }) {
  const [selected, setSelected] = useState('');
  const [query, setQuery] = useState('');
  const [mode, setMode] = useState('name');
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState('');
  const [hits, setHits] = useState<Hit[]>([]);
  const [opened, setOpened] = useState<{ text?: string; url?: string; title: string; truncated: boolean }>();
  useEffect(() => () => { if (opened?.url) URL.revokeObjectURL(opened.url); }, [opened]);
  const available = accounts.some(account => account.connection_id === selected);

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setNotice('');
    setOpened(undefined);
    try { await action(); }
    catch (error) { setNotice(error instanceof Error ? error.message : 'O Drive está indisponível.'); }
    finally { setBusy(false); }
  }

  function search() {
    setHits([]);
    return run(async () => {
      const result = await request<SearchResult>(`${DRIVE_API}/search`, 'POST', {
        schema_version: 'v1alpha1', source_refs: [selected], text: query.trim(), match: mode,
        filters: {}, mode: 'deterministic', effort: 'low', limit: 8,
      });
      setHits(result.results);
      const code = result.coverage.find(item => item.error)?.error?.code;
      if (result.status !== 'completed') setNotice((code && LABELS[code]) || 'A busca teve cobertura parcial.');
      else if (!result.results.length) setNotice('Nenhum arquivo correspondeu a esta busca.');
    });
  }

  function open(hit: Hit) {
    return run(async () => {
      const content = await request<Content>(`${DRIVE_API}/open`, 'POST', {
        schema_version: 'v1alpha1', reference: hit.reference, max_bytes: 131072,
      });
      const data = Uint8Array.from(atob(content.content_base64), value => value.charCodeAt(0));
      const preview = { title: hit.title, truncated: content.truncated };
      if (content.media_type?.startsWith('text/')) setOpened({ ...preview, text: new TextDecoder().decode(data) });
      else setOpened({ ...preview, url: URL.createObjectURL(new Blob([data], { type: 'application/octet-stream' })) });
    });
  }

  return <section className="integration-lookup">
    <h3>Pesquisar arquivos</h3>
    <form onSubmit={event => { event.preventDefault(); void search(); }}>
      <select aria-label="Conta" value={available ? selected : ''} disabled={busy} onChange={event => {
        setSelected(event.target.value); setHits([]); setOpened(undefined); setNotice('');
      }}>
        <option value="">Selecione a conta</option>
        {accounts.map(account => <option key={account.connection_id} value={account.connection_id}>
          {account.account_label ?? account.connection_id}
        </option>)}
      </select>
      <select aria-label="Buscar por" value={mode} disabled={busy} onChange={event => setMode(event.target.value)}>
        <option value="name">Nome</option><option value="text">Texto</option>
      </select>
      <input aria-label="Termo de busca" placeholder="Termo de busca" value={query} maxLength={300}
        disabled={busy} onChange={event => setQuery(event.target.value)} />
      <button className="integration-action" disabled={busy || !available || !query.trim()}>Buscar</button>
    </form>
    {notice && <p role="status">{notice}</p>}
    {available && hits.length > 0 && <ul>{hits.map(hit => <li key={hit.result_id}>
      <button type="button" className="integration-action" disabled={busy} onClick={() => void open(hit)}>{hit.title}</button>
      {hit.verification_status === 'unverified' && <small>Correspondência no índice do Drive</small>}
    </li>)}</ul>}
    {available && opened && <div className="integration-preview">
      <strong>{opened.title}</strong>
      {opened.truncated && <p>Prévia limitada aos primeiros 128 KiB.</p>}
      {opened.text !== undefined ? <pre>{opened.text}</pre>
        : <a href={opened.url} download={opened.title.replace(/[/\\]/g, '_')}>{opened.truncated ? 'Baixar trecho' : 'Baixar arquivo'}</a>}
    </div>}
  </section>;
}
