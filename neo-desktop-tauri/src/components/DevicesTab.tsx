import { useEffect, useRef, useState } from 'react';
import type { DeviceInfo } from '../lib/tauriApi';
import './DevicesTab.css';

function errorMessage(error: unknown, fallback: string): string {
  if (typeof error === 'string') return error;
  return error instanceof Error ? error.message : fallback;
}

/**
 * Cartão de pareamento — aparece enquanto este aparelho não tem token.
 *
 * Sem pareamento o canal de controle não sobe, e nada de "abaixa o volume do
 * PC da sala" chega aqui. O código sai do neo-panel (que tem credencial); este
 * aparelho não pode se auto-autorizar, senão a autenticação não valeria nada.
 */
function PairingCard({ onPaired }: { onPaired: () => void }) {
  const [code, setCode] = useState('');
  const [name, setName] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async () => {
    if (code.trim().length !== 6) {
      setError('O código tem 6 dígitos.');
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await window.electronAPI.pairDevice(code.trim(), name.trim() || undefined);
      onPaired();
    } catch (err) {
      setError(errorMessage(err, 'Falha ao parear'));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="device-card pairing-card">
      <div className="device-info">
        <div className="device-header">
          <span className="device-type">Parear este dispositivo</span>
        </div>
        <div className="device-meta">
          Gere um código no neo-panel e digite aqui. Sem isso o Neo não consegue
          controlar volume, mídia ou energia desta máquina.
        </div>
        <div className="pairing-fields">
          <input
            className="pairing-input"
            value={code}
            onChange={(e) => setCode(e.target.value.replace(/\D/g, '').slice(0, 6))}
            placeholder="000000"
            aria-label="Código de pareamento"
            inputMode="numeric"
            maxLength={6}
            disabled={busy}
          />
          <input
            className="pairing-input pairing-input-name"
            value={name}
            onChange={(e) => setName(e.target.value.slice(0, 64))}
            placeholder="Nome (ex: PC da sala)"
            aria-label="Nome do dispositivo"
            disabled={busy}
          />
          <button onClick={submit} disabled={busy}>
            {busy ? 'Pareando…' : 'Parear'}
          </button>
        </div>
        {error && <div className="device-error" role="alert">{error}</div>}
      </div>
    </div>
  );
}

/**
 * Botão de remover, com confirmação em dois toques.
 *
 * Remover o PRÓPRIO aparelho equivale a desparear (o token vai junto), então
 * ele avisa disso antes — é uma ação bem diferente de tirar um notebook velho
 * da lista, e o botão é o mesmo.
 */
function RemoveButton({ device, onRemoved }: { device: DeviceInfo; onRemoved: (self: boolean) => void }) {
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const remove = async () => {
    setBusy(true);
    setError(null);
    try {
      const wasSelf = await window.electronAPI.removeDevice(device.device_id);
      onRemoved(wasSelf);
    } catch (err) {
      setError(errorMessage(err, 'Falha ao remover o dispositivo'));
    } finally {
      setBusy(false);
    }
  };

  if (!confirming) {
    return (
      <button
        className="device-remove"
        aria-label={`Remover ${deviceName(device)}`}
        onClick={() => setConfirming(true)}
      >
        Remover
      </button>
    );
  }

  return (
    <div className="device-remove-confirm">
      <span>
        {device.is_current_device
          ? 'Remover este aparelho e desfazer o pareamento?'
          : `Remover “${deviceName(device)}”?`}
      </span>
      <button className="device-remove danger" onClick={remove} disabled={busy}>
        {busy ? '…' : 'Confirmar'}
      </button>
      <button className="device-remove" onClick={() => {
        setConfirming(false);
        setError(null);
      }} disabled={busy}>
        Cancelar
      </button>
      {error && <div className="device-error" role="alert">{error}</div>}
    </div>
  );
}

/** Nome editável no lugar — é o nome que o usuário vai FALAR com o Neo. */
function DeviceName({ device, onRenamed }: { device: DeviceInfo; onRenamed: () => void }) {
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState('');
  const [error, setError] = useState<string | null>(null);
  const saving = useRef(false);

  const save = async () => {
    if (saving.current) return;
    setEditing(false);
    const next = value.trim();
    if (next === (device.display_name || '')) return;
    saving.current = true;
    try {
      await window.electronAPI.renameDevice(device.device_id, next || null);
      onRenamed();
    } catch (err) {
      setError(errorMessage(err, 'Falha ao renomear o dispositivo'));
    } finally {
      saving.current = false;
    }
  };

  if (editing) {
    return (
      <input
        className="device-name-input"
        value={value}
        autoFocus
        aria-label="Nome do dispositivo"
        placeholder={deviceName(device)}
        maxLength={64}
        onChange={(e) => setValue(e.target.value)}
        onBlur={save}
        onKeyDown={(e) => {
          if (e.key === 'Enter') save();
          if (e.key === 'Escape') setEditing(false);
        }}
      />
    );
  }

  return (
    <>
      <button
        type="button"
        className="device-name"
        title="Renomear dispositivo"
        onClick={() => {
          setError(null);
          setValue(device.display_name || '');
          setEditing(true);
        }}
      >
        {deviceName(device)}
      </button>
      {error && <span className="device-error" role="alert">{error}</span>}
    </>
  );
}

/**
 * Credencial da ponte da extensão de música.
 *
 * A ponte (`ws://127.0.0.1:17872`) passou a exigir token no handshake. Loopback
 * não é fronteira de confiança: qualquer processo da máquina alcança, e uma
 * PÁGINA WEB abre WebSocket para 127.0.0.1 — e como a ponte guarda só uma
 * conexão, a hostil deslocava a extensão de verdade. Ver
 * neo-core/docs/api-auth-plan.md §11.
 *
 * Mostrar esta credencial na tela é o ponto dela: existe para ser copiada para
 * outro programa. O `device-token` continua sem aparecer em lugar nenhum.
 */
function ExtBridgeTokenCard() {
  const [token, setToken] = useState<string | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [revelado, setRevelado] = useState(false);
  const [copiado, setCopiado] = useState(false);

  useEffect(() => {
    window.electronAPI
      ?.extBridgeToken()
      .then(setToken)
      .catch((e: unknown) =>
        setErro(typeof e === 'string' ? e : (e as Error)?.message || 'falhou'),
      );
  }, []);

  const copiar = async () => {
    if (!token) return;
    try {
      await navigator.clipboard.writeText(token);
      setCopiado(true);
      setTimeout(() => setCopiado(false), 1800);
    } catch {
      // Sem clipboard (permissão do webview): revelar já resolve, dá pra
      // selecionar com o mouse.
      setRevelado(true);
    }
  };

  return (
    <div className="device-card ext-token-card">
      <div className="device-info">
        <div className="device-header">
          <span className="device-type">Extensão de música</span>
        </div>
        <div className="device-meta">
          Cole este token no popup da extensão Neo Music Bridge para conectá-la ao Neo.
        </div>
        {erro ? (
          <div className="device-meta ext-token-error">Não consegui ler o token: {erro}</div>
        ) : (
          <div className="ext-token-row">
            <code className="ext-token-value">
              {token ? (revelado ? token : `${token.slice(0, 6)}${'•'.repeat(18)}`) : 'carregando…'}
            </code>
            <button className="device-action" onClick={() => setRevelado((v) => !v)} disabled={!token}>
              {revelado ? 'Ocultar' : 'Mostrar'}
            </button>
            <button className="device-action" onClick={copiar} disabled={!token}>
              {copiado ? 'Copiado ✓' : 'Copiar'}
            </button>
          </div>
        )}
      </div>
    </div>
  );
}

/**
 * Como o tipo de device aparece na lista.
 *
 * Era `device_type === 'neo-mobile' ? 'Neo Mobile' : 'Neo Desktop'` — ou seja,
 * TODO o resto mentia chamando-se de desktop. Com superfície de navegador
 * (neo-core/docs/browser-surface-plan.md) isso deixa de ser cosmético: esta é a
 * tela onde você revoga uma credencial, e revogar a linha errada tira o Neo do ar
 * na máquina em vez de tirar a extensão.
 */
function tipoLegivel(tipo: string | undefined): string {
  switch (tipo) {
    case 'neo-mobile':
      return 'Neo Mobile';
    case 'neo-browser-ext':
      return 'Navegador';
    case 'neo-desktop':
    case 'neo-desktop-tauri':
      return 'Neo Desktop';
    default:
      return tipo || 'Dispositivo';
  }
}

function known(value?: string | null): string | undefined {
  const text = value?.trim();
  return text && text.toLowerCase() !== 'unknown' ? text : undefined;
}

function deviceModel(device: DeviceInfo): string | undefined {
  // Registros antigos do desktop sem versão podem trazer o modelo do chat.
  if (tipoLegivel(device.device_type) === 'Neo Desktop' && !known(device.client_version)) {
    return undefined;
  }
  return known(device.model);
}

function deviceName(device: DeviceInfo): string {
  const reportedName = device.display_name === undefined ? known(device.name) : undefined;
  return known(device.display_name) ?? reportedName ?? deviceModel(device) ?? tipoLegivel(device.device_type);
}

function formatTimestamp(unix: number): string | undefined {
  if (!Number.isFinite(unix) || unix <= 0) return undefined;
  const d = new Date(unix * 1000);
  const now = Date.now();
  const diff = now - d.getTime();
  if (diff < 60000) return 'agora';
  if (diff < 3600000) return `${Math.floor(diff / 60000)}min atrás`;
  if (diff < 86400000) return `${Math.floor(diff / 3600000)}h atrás`;
  return d.toLocaleDateString('pt-BR', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
}

function DeviceIcon({ type }: { type: string }) {
  if (type === 'neo-mobile') {
    return (
      <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <rect x="5" y="2" width="14" height="20" rx="2" ry="2"/>
        <line x1="12" y1="18" x2="12.01" y2="18"/>
      </svg>
    );
  }
  if (type === 'neo-browser-ext') {
    return (
      <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
        <rect x="2" y="4" width="20" height="16" rx="2" />
        <path d="M2 9h20m-16-2.5h.01m3 0h.01" />
      </svg>
    );
  }
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <rect x="2" y="3" width="20" height="14" rx="2" ry="2"/>
      <line x1="8" y1="21" x2="16" y2="21"/>
      <line x1="12" y1="17" x2="12" y2="21"/>
    </svg>
  );
}

const platformLabels: Record<string, string> = {
  macos: 'macOS',
  ios: 'iOS',
  windows: 'Windows',
  linux: 'Linux',
  android: 'Android',
};

function DeviceMetadata({ device }: { device: DeviceInfo }) {
  const name = deviceName(device);
  const type = tipoLegivel(device.device_type);
  const model = deviceModel(device);
  const platform = known(device.os_platform);
  const os = [platform && (platformLabels[platform.toLowerCase()] ?? platform), known(device.os_version)]
    .filter(Boolean)
    .join(' ');
  const version = known(device.client_version);
  const items = [
    type !== name && type,
    model !== name && model,
    os,
    version && `v${version.replace(/^v(?=\d)/i, '')}`,
  ].filter(Boolean);

  return items.length > 0 && <div className="device-meta">{items.join(' · ')}</div>;
}

export function DevicesTab() {
  const [devices, setDevices] = useState<DeviceInfo[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [paired, setPaired] = useState(false);
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    let cancelled = false;
    let pending = false;

    const fetchDevices = async () => {
      if (pending) return;
      pending = true;
      try {
        const status = await window.electronAPI.devicePairingStatus();
        if (cancelled) return;
        const result = status.paired ? await window.electronAPI.listConnectedDevices() : [];
        if (cancelled) return;
        setPaired(status.paired);
        setDevices(result);
        setError(null);
      } catch (err) {
        if (!cancelled) setError(errorMessage(err, 'Falha ao carregar dispositivos'));
      } finally {
        pending = false;
        if (!cancelled) setLoading(false);
      }
    };

    void fetchDevices();
    const interval = window.setInterval(fetchDevices, 10000);
    return () => {
      cancelled = true;
      window.clearInterval(interval);
    };
  }, [reloadKey]);

  const reload = () => setReloadKey((key) => key + 1);
  const onRemoved = (device: DeviceInfo, wasSelf: boolean) => {
    setDevices((list) => list.filter((entry) => entry.device_id !== device.device_id));
    if (wasSelf) setPaired(false);
    reload();
  };

  // A extensão tem um registro próprio. Se o host não está cadastrado,
  // mantenha a extensão disponível na lista para renomear ou remover.
  const hosts = new Set(devices.filter((device) => device.device_type !== 'neo-browser-ext').map((device) => device.device_id));
  const surfacesByHost = new Map<string, DeviceInfo[]>();
  const roots: DeviceInfo[] = [];
  for (const device of devices) {
    if (device.device_type === 'neo-browser-ext' && device.host_device_id && hosts.has(device.host_device_id)) {
      const surfaces = surfacesByHost.get(device.host_device_id) ?? [];
      surfaces.push(device);
      surfacesByHost.set(device.host_device_id, surfaces);
    } else {
      roots.push(device);
    }
  }
  roots.sort((a, b) => Number(b.is_current_device) - Number(a.is_current_device));

  return (
    <section className="devices-page" aria-labelledby="devices-title">
      <div className="devices-list">
        <h1 id="devices-title">Dispositivos</h1>
        {loading ? (
          <p className="devices-state" role="status">Carregando dispositivos…</p>
        ) : error ? (
          <div className="devices-state">
            <p className="device-error" role="alert">{error}</p>
            <button className="device-action" onClick={reload}>Tentar novamente</button>
          </div>
        ) : !paired ? (
          <PairingCard onPaired={reload} />
        ) : (
          <>
            {roots.length === 0 && (
              <p className="devices-state">Nenhum dispositivo cadastrado.</p>
            )}
            {roots.map((device) => {
              const added = formatTimestamp(device.connected_at_unix);
              return (
                <article
                  key={device.device_id}
                  className={`device-card${device.is_current_device ? ' current' : ''}`}
                  aria-label={deviceName(device)}
                >
                  <div className="device-icon">
                    <DeviceIcon type={device.device_type} />
                  </div>
                  <div className="device-info">
                    <div className="device-row">
                      <div className="device-details">
                        <div className="device-header">
                          <DeviceName device={device} onRenamed={reload} />
                          {device.is_current_device && <span className="device-badge">Este dispositivo</span>}
                          {device.controllable && <span className="device-badge device-badge-control">Controlável</span>}
                        </div>
                        <DeviceMetadata device={device} />
                        {added && <div className="device-time">Adicionado {added}</div>}
                      </div>
                      <RemoveButton device={device} onRemoved={(wasSelf) => onRemoved(device, wasSelf)} />
                    </div>
                    {surfacesByHost.get(device.device_id)?.map((surface) => (
                      <div key={surface.device_id} className="device-surface device-row">
                        <div className="device-details">
                          <div className="device-header">
                            <DeviceName device={surface} onRenamed={reload} />
                            {surface.controllable && <span className="device-badge device-badge-control">Conectado</span>}
                          </div>
                          <DeviceMetadata device={surface} />
                        </div>
                        <RemoveButton device={surface} onRemoved={(wasSelf) => onRemoved(surface, wasSelf)} />
                      </div>
                    ))}
                  </div>
                </article>
              );
            })}
            <ExtBridgeTokenCard />
          </>
        )}
      </div>
    </section>
  );
}
