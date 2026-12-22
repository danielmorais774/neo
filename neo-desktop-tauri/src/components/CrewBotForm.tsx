import { useId, type FormEvent } from 'react';
import {
  CREW_BOT_PROVIDER_LABEL, crewAvatarKindOf, type CrewAgent, type CrewAgentProbe, type CrewBotAvatar, type CrewBotColor,
} from '../lib/crew';
import CrewAvatar from './CrewAvatar';
import CrewBotModelPicker from './CrewBotModelPicker';
import CrewBotProfileFields, { CrewNeoIdentitySwitch } from './CrewBotProfileFields';
import CrewDialog, { CrewDialogActions } from './CrewDialog';
import { CrewButton, SelectInput } from './CrewFormControls';
import CrewMarkdownEditor from './CrewMarkdownEditor';
import CrewProviderIcon from './CrewProviderIcon';
import { useCrewBotDraft } from './crewBotDraft';
import DesktopIcon from './DesktopIcon';

/** Criação de um bot. A edição fica no painel lateral (CrewBotSettings). */
export default function CrewBotForm({ probes, onClose, onSave }: {
  probes: CrewAgentProbe[]; onClose: () => void; onSave: (bot: CrewAgent) => void;
}) {
  const draft = useCrewBotDraft();
  const { name, provider, profile, setField, saving, uploading } = draft;
  const formId = useId();
  const pickerId = `${formId}-model-picker`;
  const modelName = profile.models?.primary?.model ?? 'Padrão';

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void draft.create(onSave);
  }

  return <CrewDialog title="Novo bot" icon="bot" onClose={onClose} busy={saving}>
    <form id={formId} className="crew-modal-form crew-bot-form" onSubmit={save}>
      <div className="crew-bot-profile-preview">
        <CrewAvatar name={name || 'Bot'} kind={crewAvatarKindOf(undefined, provider, profile)} profile={profile} size="large" />
      </div>
      <CrewBotProfileFields draft={draft} autoFocus disabled={saving} />
      <button type="button" className="crew-bot-model-trigger" popoverTarget={pickerId} aria-haspopup="dialog" disabled={saving}>
        <CrewProviderIcon provider={provider} />
        <span>Provedor e modelo</span>
        <small title={modelName}>{CREW_BOT_PROVIDER_LABEL[provider]} · {modelName}</small>
        <DesktopIcon name="tune" size={17} />
      </button>
      <CrewNeoIdentitySwitch draft={draft} disabled={saving} />
      <div className="crew-bot-config-row">
        <SelectInput label="Avatar" value={profile.avatar ?? ''} disabled={saving}
          onChange={(event) => setField('avatar', (event.target.value || null) as CrewBotAvatar | null)}>
          <option value="">Inicial do nome</option><option value="bot">Robô</option><option value="sparkles">Estrelas</option>
          <option value="code">Código</option><option value="book">Livro</option><option value="folder">Pasta</option>
        </SelectInput>
        <SelectInput label="Cor do chat" value={profile.color ?? ''} disabled={saving}
          onChange={(event) => setField('color', (event.target.value || null) as CrewBotColor | null)}>
          <option value="">Padrão</option><option value="green">Verde</option><option value="blue">Azul</option>
          <option value="violet">Violeta</option><option value="amber">Âmbar</option>
        </SelectInput>
      </div>
      <div className="crew-bot-config-row">
        <button type="button" className="crew-secondary" disabled={saving || uploading} onClick={() => void draft.uploadAvatar()}>
          {uploading ? 'Enviando imagem…' : profile.avatar_file_id ? 'Trocar imagem do avatar' : 'Usar uma imagem no avatar'}
        </button>
        {profile.avatar_file_id && <button type="button" className="crew-secondary" disabled={saving || uploading}
          onClick={draft.removeAvatarImage}>Remover imagem</button>}
        {draft.avatarName && <small>{draft.avatarName}</small>}
      </div>
      <div className="crew-bot-form-field">
        <span>Instruções</span>
        <CrewMarkdownEditor fileName="AGENT.md" label="Instruções do bot (AGENT.md)" value={profile.instructions}
          onChange={(value) => setField('instructions', value)} disabled={saving}
          placeholder="Ex.: Revise meus textos e explique as mudanças em frases curtas."
          hint="Memória, fontes e permissões ficam nas configurações do bot." />
      </div>
      <CrewDialogActions>
        {draft.error && <p role="alert" className="crew-error">{draft.error}</p>}
        <CrewButton onClick={onClose} disabled={saving}>Cancelar</CrewButton>
        <CrewButton type="submit" variant="primary" disabled={!name.trim() || saving || uploading}>
          {saving ? 'Salvando…' : 'Criar e conversar'}
        </CrewButton>
      </CrewDialogActions>
    </form>
    <CrewBotModelPicker id={pickerId} provider={provider} value={profile.models?.primary ?? null} probes={probes} disabled={saving}
      onChange={draft.selectModel} />
  </CrewDialog>;
}
