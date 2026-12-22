import { crewNeoIdentity } from '../lib/crew';
import { Switch, TextArea, TextInput } from './CrewFormControls';
import type { CrewBotDraft } from './crewBotDraft';

export default function CrewBotProfileFields({ draft, autoFocus, disabled, validateName }: {
  draft: CrewBotDraft; autoFocus?: boolean; disabled?: boolean; validateName?: boolean;
}) {
  const { name, setName, profile, setField } = draft;
  return <>
    <TextInput label="Nome" autoFocus={autoFocus} required maxLength={48} value={name}
      onChange={(event) => setName(event.target.value)} placeholder="Ex.: Parceiro de escrita"
      disabled={disabled} aria-invalid={validateName && !name.trim() ? true : undefined} />
    <TextInput label="Título" maxLength={80} value={profile.title}
      onChange={(event) => setField('title', event.target.value)} placeholder="O que o bot faz, em poucas palavras"
      disabled={disabled} />
    <TextArea label="Descrição" rows={3} maxLength={500} value={profile.description}
      onChange={(event) => setField('description', event.target.value)} placeholder="Para que serve este bot"
      disabled={disabled} />
  </>;
}

export function CrewNeoIdentitySwitch({ draft, handle, disabled }: {
  draft: CrewBotDraft; handle?: string; disabled?: boolean;
}) {
  const { name, provider, profile, setField } = draft;
  if (provider !== 'neo') return null;

  const embodied = crewNeoIdentity(handle, provider, profile);
  return <Switch label="Ser o Neo" checked={embodied} disabled={disabled}
    description={embodied ? 'Responde como o próprio Neo, com a identidade, a voz e o avatar dele.'
      : `Usa só o cérebro do Neo e responde como ${name.trim() || 'este bot'}.`}
    onChange={(event) => setField('neo_identity', event.target.checked)} />;
}
