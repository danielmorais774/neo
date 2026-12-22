import { useState } from 'react';
import { crew, type CrewDomain, type CrewRoom } from '../lib/crew';
import CrewDialog, { CrewDialogActions } from './CrewDialog';
import { CrewButton, SelectInput } from './CrewFormControls';

export function NewCrewRoom({ domains, onCreate, onClose }: {
  domains: CrewDomain[]; onCreate: (room: CrewRoom) => void; onClose: () => void;
}) {
  const [domain, setDomain] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  return <CrewDialog title="Nova sala" icon="rooms" busy={busy} onClose={onClose}
    description="Vincule a sala a um domínio do Zion para conversar sobre esse projeto.">
    <form className="crew-modal-form" onSubmit={async (event) => {
      event.preventDefault();
      if (!domain || busy) return;
      setBusy(true);
      setError('');
      try { onCreate(await crew.createRoom(domain)); }
      catch (error) { setError(String(error)); setBusy(false); }
    }}>
      {domains.length ? <SelectInput label="Domínio do Zion" autoFocus required value={domain}
        onChange={(event) => setDomain(event.target.value)} disabled={busy}>
        <option value="">Selecione um domínio</option>
        {domains.map((item) => <option key={item.slug} value={item.slug}>{item.name}</option>)}
      </SelectInput> : <p>Todos os domínios disponíveis já têm uma sala. Para criar outra, adicione um domínio no Zion e atualize a Oficina.</p>}
      {error && <p className="crew-error" role="alert">{error}</p>}
      <CrewDialogActions>
        <CrewButton onClick={onClose} disabled={busy}>Cancelar</CrewButton>
        <CrewButton type="submit" variant="primary" disabled={!domain || busy}>{busy ? 'Criando…' : 'Criar sala'}</CrewButton>
      </CrewDialogActions>
    </form>
  </CrewDialog>;
}
