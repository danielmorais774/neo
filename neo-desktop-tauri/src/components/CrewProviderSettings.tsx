import { invoke } from '@tauri-apps/api/core';
import { useEffect, useState } from 'react';
import { channelError } from '../lib/channels';
import {
  CREW_BOT_PROVIDER_LABEL, CREW_PROVIDERS_CHANGED, type CrewAgentProbe, type CrewPanelProvider,
} from '../lib/crew';
import CrewProviderIcon from './CrewProviderIcon';
import './CrewProviderSettings.css';

interface ProviderState extends CrewAgentProbe {
  provider: CrewPanelProvider;
  adapter_version?: string | null;
  account?: string | null;
  auth_available?: boolean;
  auth_status?: CrewAgentProbe['status'];
  configured: boolean;
  managed_runtime?: boolean;
  managed_profile?: boolean;
}

type Versions = { cli: string; adapter: string };
type Operation = { kind: 'latest' | 'disconnect' | 'test'; provider: CrewPanelProvider }
  | { kind: 'authorize'; provider: CrewPanelProvider; flow: string }
  | { kind: 'install'; provider: CrewPanelProvider; cli: string; adapter: string };
type LoginControl = { kind: 'cancel_authorization'; flow: string }
  | { kind: 'submit_authorization_code'; flow: string; code: string };

const REQUEST = 'crew_provider_settings';
const providers: CrewPanelProvider[] = ['claude', 'codex'];
const defaultVersions: Versions = { cli: 'latest', adapter: 'latest' };
const progress = {
  latest: 'Consultando as versões publicadas…',
  install: 'Instalando e verificando os executáveis…',
  authorize: 'Aguardando a confirmação do login no navegador…',
  disconnect: 'Desconectando a conta…',
  test: 'Consultando o catálogo do provedor…',
};

function readProviders() {
  return invoke<ProviderState[]>(REQUEST, { action: { kind: 'status' } });
}

export default function CrewProviderSettings() {
  const [states, setStates] = useState<ProviderState[]>();
  const [loadError, setLoadError] = useState('');
  const [operation, setOperation] = useState<Operation>();
  const [versions, setVersions] = useState<Partial<Record<CrewPanelProvider, Versions>>>({});
  const [notice, setNotice] = useState<{ provider: CrewPanelProvider; message: string; error?: boolean }>();
  const [loginControlError, setLoginControlError] = useState('');

  useEffect(() => {
    let active = true;
    void readProviders().then(
      (items) => { if (active) setStates(items); },
      (error) => { if (active) setLoadError(channelError(error)); },
    );
    return () => { active = false; };
  }, []);

  async function execute(action: Operation) {
    if (operation) return;
    setOperation(action);
    setNotice(undefined);
    setLoginControlError('');
    try {
      const result = await invoke<Versions | { models: number } | null>(REQUEST, { action });
      if (result && 'cli' in result) {
        setVersions((current) => ({ ...current, [action.provider]: result }));
        setNotice({ provider: action.provider, message: 'Versões disponíveis preenchidas. Instale para ativá-las.' });
      } else if (result && 'models' in result) {
        setNotice({ provider: action.provider, message: result.models
          ? `${result.models} ${result.models === 1 ? 'modelo disponível' : 'modelos disponíveis'}.`
          : 'O provedor respondeu, mas o catálogo veio vazio.' });
      } else {
        window.dispatchEvent(new Event(CREW_PROVIDERS_CHANGED));
        setStates(await readProviders());
        setNotice({ provider: action.provider, message: {
          install: 'Versão ativada para os bots.',
          authorize: 'Conta conectada.',
          disconnect: 'Conta desvinculada deste ambiente.',
          latest: '', test: '',
        }[action.kind] });
      }
    } catch (error) {
      setNotice({ provider: action.provider, message: channelError(error), error: true });
    } finally {
      setOperation(undefined);
    }
  }

  async function controlLogin(action: LoginControl) {
    setLoginControlError('');
    try {
      await invoke(REQUEST, { action });
    } catch (error) {
      setLoginControlError(channelError(error));
    }
  }

  if (loadError) return <>
    <p className="settings-error" role="alert">{loadError}</p>
    <button type="button" className="crew-provider-button" onClick={() => {
      setLoadError('');
      void readProviders().then(setStates, (error) => setLoadError(channelError(error)));
    }}>Tentar novamente</button>
  </>;
  if (!states) return <p className="crew-provider-feedback" role="status">Consultando os provedores locais…</p>;

  return <div className="crew-provider-settings">
    {providers.map((provider) => {
      const state = states.find((item) => item.provider === provider);
      const draft = versions[provider] ?? defaultVersions;
      const online = state?.status === 'ready';
      const connected = state?.auth_status === 'ready';
      const authorization = operation?.kind === 'authorize' && operation.provider === provider ? operation : null;
      const title = CREW_BOT_PROVIDER_LABEL[provider];
      const configuration = state?.managed_runtime ? 'Instalação da Oficina'
        : state?.configured ? 'Instalação anterior' : 'Sem instalação';
      const login = connected ? state.account ?? 'Conectada · E-mail indisponível'
        : state?.auth_status === 'needs_login' ? 'Login necessário' : 'Indisponível';
      return <article key={provider} className="crew-provider-card" aria-label={title}>
        <header className="crew-provider-card-header">
          <CrewProviderIcon provider={provider} />
          <div>
            <h3>{title}</h3>
            <p>{configuration}</p>
          </div>
          {state?.configured && !state.version && <span className="crew-provider-unavailable">CLI indisponível</span>}
        </header>

        <dl className="crew-provider-details">
          <div><dt>CLI</dt><dd>{state?.version ?? '—'}</dd></div>
          <div><dt>Adaptador ACP</dt><dd>{state?.adapter_version ?? '—'}</dd></div>
          <div><dt>Conta</dt><dd>{login}</dd></div>
        </dl>

        <div className="crew-provider-actions">
          <button className="crew-provider-button" type="button" disabled={!!operation || !state?.auth_available}
            onClick={() => void execute({ kind: 'authorize', provider, flow: crypto.randomUUID() })}>
            {connected ? 'Trocar conta' : 'Conectar pelo navegador'}
          </button>
          {connected && <button className="crew-provider-button" type="button" disabled={!!operation}
            onClick={() => void execute({ kind: 'disconnect', provider })}>Desvincular</button>}
          <button className="crew-provider-button" type="button" disabled={!!operation || !online}
            onClick={() => void execute({ kind: 'test', provider })}>Testar catálogo</button>
        </div>

        <details className="crew-provider-versions" open={!state?.version || undefined}>
          <summary>{state?.version ? 'Versões e atualizações' : 'Instalar provedor'}</summary>
          <form onSubmit={(event) => {
            event.preventDefault();
            void execute({ kind: 'install', provider, cli: draft.cli.trim(), adapter: draft.adapter.trim() });
          }}>
            <div className="crew-provider-fields">
              {([['cli', 'Versão da CLI'], ['adapter', 'Versão do adaptador ACP']] as const).map(([key, label]) =>
                <label key={key}>{label}
                  <input type="text" value={draft[key]} required autoComplete="off" spellCheck={false}
                    disabled={!!operation} pattern={'latest|[0-9]+\\.[0-9]+\\.[0-9]+'} placeholder="latest"
                    title="Use latest ou um número de versão como 1.2.3"
                    onChange={(event) => setVersions((current) => ({
                      ...current, [provider]: { ...(current[provider] ?? defaultVersions), [key]: event.target.value },
                    }))} />
                </label>,
              )}
            </div>
            <div className="crew-provider-actions">
              <button className="crew-provider-button" type="button" disabled={!!operation}
                onClick={() => void execute({ kind: 'latest', provider })}>Buscar últimas versões</button>
              <button className="crew-provider-button crew-provider-button-primary" type="submit" disabled={!!operation}>
                {state?.managed_runtime && state.version ? 'Instalar versões' : 'Instalar na Oficina'}
              </button>
            </div>
          </form>
        </details>

        <div aria-live="polite">
          {operation?.provider === provider && <p className="crew-provider-feedback">{progress[operation.kind]}</p>}
          {authorization && <div className="crew-provider-login">
            <button type="button" className="crew-provider-button"
              onClick={() => void controlLogin({ kind: 'cancel_authorization', flow: authorization.flow })}>
              Cancelar login
            </button>
            {provider === 'claude' && <details>
              <summary>Inserir código do navegador</summary>
              <form onSubmit={(event) => {
                event.preventDefault();
                const form = event.currentTarget;
                const code = new FormData(form).get('code')?.toString() ?? '';
                form.reset();
                void controlLogin({ kind: 'submit_authorization_code', flow: authorization.flow, code });
              }}>
                <div className="crew-provider-fields">
                  <label>Código de autorização
                    <input name="code" type="password" required autoComplete="off" spellCheck={false} />
                  </label>
                </div>
                <button className="crew-provider-button" type="submit">Confirmar código</button>
              </form>
            </details>}
            {loginControlError && <p className="settings-error" role="alert">{loginControlError}</p>}
          </div>}
          {notice?.provider === provider && <p className={notice.error ? 'settings-error' : 'crew-provider-feedback'}
            role={notice.error ? 'alert' : undefined}>{notice.message}</p>}
        </div>
      </article>;
    })}
  </div>;
}
