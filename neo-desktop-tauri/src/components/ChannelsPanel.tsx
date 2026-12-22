// Seção "Canais" da coluna esquerda, acima de Conversas (neo-core/docs/canais-plan.md §9).
// Cada canal junta as sessões de um tipo (avisos do Neo no #geral, tarefas no
// #agenda); clicar abre a vista do canal no centro. O contador é de blocos com
// mensagem depois da última vez que ele abriu o canal.

import { useCallback, useState, type FormEvent, type MouseEvent } from 'react';
import {
  blockKind,
  channelError,
  createChannel,
  deleteChannel,
  isOwnChannel,
  openChannel,
  parseUtc,
  renameChannel,
  unreadCount,
  useChannels,
  useChannelsSeen,
  useOpenChannel,
  whenLabel,
  type ChannelSummary,
} from '../lib/channels';
import { DeleteDialog, SessionContextMenu } from './SessionDelete';
import './ChannelsPanel.css';

/** Mesmo teto do core (`NAME_MAX` em core/channels/store.py). */
const NAME_MAX = 32;

interface ChannelNameFormProps {
  initial?: string;
  label: string;
  submitLabel: string;
  busyLabel: string;
  onSubmit: (name: string) => Promise<void>;
  onClose: () => void;
}

/** O campo de nome, para canal novo e para renomear. */
function ChannelNameForm({ initial = '', label, submitLabel, busyLabel, onSubmit, onClose }: ChannelNameFormProps) {
  const [name, setName] = useState(initial);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!name.trim() || busy) return;
    setBusy(true);
    setError(null);
    try {
      await onSubmit(name.trim());
      onClose();
    } catch (err) {
      setError(channelError(err));
      setBusy(false);
    }
  };

  return (
    <form className="chan-new" onSubmit={submit}>
      <input
        className="chan-new-input"
        value={name}
        onChange={(e) => setName(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'Escape') onClose();
        }}
        placeholder="nome do canal"
        aria-label={label}
        maxLength={NAME_MAX}
        autoFocus
        onFocus={(e) => e.currentTarget.select()}
        disabled={busy}
      />
      <div className="chan-new-actions">
        <button type="submit" className="chan-new-btn primary" disabled={busy || !name.trim()}>
          {busy ? busyLabel : submitLabel}
        </button>
        <button type="button" className="chan-new-btn" onClick={onClose} disabled={busy}>
          Cancelar
        </button>
      </div>
      {error ? (
        <div className="chan-new-error" role="alert">
          {error}
        </div>
      ) : null}
    </form>
  );
}

export function ChannelsPanel() {
  const { channels, status } = useChannels();
  const open = useOpenChannel();
  useChannelsSeen(); // re-render quando ele marca um canal como visto
  const [creating, setCreating] = useState(false);
  const [menu, setMenu] = useState<{ channel: ChannelSummary; x: number; y: number } | null>(null);
  const [renaming, setRenaming] = useState<string | null>(null);
  const [toDelete, setToDelete] = useState<ChannelSummary | null>(null);
  const closeMenu = useCallback(() => setMenu(null), []);

  const openMenu = (event: MouseEvent<HTMLButtonElement>, channel: ChannelSummary) => {
    event.preventDefault();
    let { clientX: x, clientY: y } = event;
    // Pelo teclado (Enter no "⋯", tecla de menu) o evento vem sem ponteiro: abre sob o botão.
    if (x === 0 && y === 0) {
      const box = event.currentTarget.getBoundingClientRect();
      x = box.left;
      y = box.bottom;
    }
    setMenu({ channel, x, y });
  };

  return (
    <section className="chan-panel" aria-label="Canais">
      <div className="chan-panel-head">
        <h2 className="chan-panel-title">Canais</h2>
        <button
          type="button"
          className="chan-add"
          onClick={() => setCreating((v) => !v)}
          aria-expanded={creating}
          aria-label="Novo canal"
          title="Novo canal"
        >
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
            <path d="M12 5v14 M5 12h14" />
          </svg>
        </button>
      </div>
      {creating ? (
        <ChannelNameForm
          label="Nome do canal novo"
          submitLabel="Criar"
          busyLabel="Criando…"
          onSubmit={createChannel}
          onClose={() => setCreating(false)}
        />
      ) : null}
      {status === 'error' && !channels.length ? (
        <div className="chan-panel-empty">Os canais não carregaram.</div>
      ) : null}
      {status === 'loading' && !channels.length ? <div className="chan-panel-empty">Carregando…</div> : null}
      {channels.map((ch) => {
        const current = open?.slug === ch.slug;
        // O canal aberto está sendo visto: não conta.
        const unread = current ? 0 : unreadCount(ch);
        const latest = ch.latest;
        const meta = latest
          ? `${latest.title || blockKind(latest).label} · ${whenLabel(parseUtc(latest.last_activity_at))}`
          : ch.kind === 'schedule'
            ? 'cada tarefa agendada é um bloco'
            : ch.slug === 'geral'
              ? 'avisos do Neo, bom dia, rotina'
              : 'nenhum bloco ainda';
        const own = isOwnChannel(ch.slug);
        if (renaming === ch.slug) {
          return (
            <ChannelNameForm
              key={ch.slug}
              initial={ch.name}
              label={`Novo nome do canal ${ch.name}`}
              submitLabel="Salvar"
              busyLabel="Salvando…"
              onSubmit={(name) => renameChannel(ch.slug, name)}
              onClose={() => setRenaming(null)}
            />
          );
        }
        return (
          <div key={ch.slug} className={`chan-row${own ? ' editable' : ''}`}>
            <button
              type="button"
              className={`chan-item${current ? ' current' : ''}${unread ? ' unread' : ''}`}
              aria-current={current || undefined}
              onClick={() => openChannel(ch.slug)}
              onContextMenu={own ? (event) => openMenu(event, ch) : undefined}
              title={`# ${ch.name}`}
            >
              <span className="chan-hash" aria-hidden="true">
                #
              </span>
              <span className="chan-text">
                <span className="chan-name">{ch.name}</span>
                <span className="chan-meta">{meta}</span>
              </span>
              {ch.live ? (
                <span className="chan-live" title="O Live da wake word e do notch abre neste canal">
                  <span className="chan-live-dot" />
                  live
                </span>
              ) : null}
              {unread > 0 ? (
                <span className="chan-badge" aria-label={`${unread} bloco(s) novo(s)`}>
                  {unread}
                </span>
              ) : null}
            </button>
            {own ? (
              <button
                type="button"
                className="chan-more"
                onClick={(event) => openMenu(event, ch)}
                aria-haspopup="menu"
                aria-expanded={menu?.channel.slug === ch.slug}
                aria-label={`Ações do canal ${ch.name}`}
                title="Renomear ou apagar"
              >
                ⋯
              </button>
            ) : null}
          </div>
        );
      })}
      {menu ? (
        <SessionContextMenu
          x={menu.x}
          y={menu.y}
          onClose={closeMenu}
          ariaLabel="Ações do canal"
          deleteLabel="Apagar canal"
          onRename={() => {
            setRenaming(menu.channel.slug);
            setMenu(null);
          }}
          onDelete={() => {
            setToDelete(menu.channel);
            setMenu(null);
          }}
        />
      ) : null}
      {toDelete ? (
        <DeleteDialog
          heading="Apagar canal?"
          name={`# ${toDelete.name}`}
          onCancel={() => setToDelete(null)}
          onConfirm={async () => {
            // O diálogo mostra o que for rejeitado: a frase do core, limpa.
            await deleteChannel(toDelete.slug).catch((err) => Promise.reject(channelError(err)));
            setToDelete(null);
          }}
        >
          <p>O canal e os blocos dele somem da tela. Nada é apagado do banco, mas não há botão para trazer de volta.</p>
        </DeleteDialog>
      ) : null}
    </section>
  );
}

export default ChannelsPanel;
