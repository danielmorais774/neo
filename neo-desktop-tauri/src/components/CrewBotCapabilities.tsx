import { useEffect, useState } from 'react';
import { crew, type CrewBotCapabilities as Capabilities, type CrewCapabilityState, type CrewRoom } from '../lib/crew';
import DesktopIcon from './DesktopIcon';
import CrewBotSkills from './CrewBotSkills';
import GlassSelect from './GlassSelect';

const STATES: Record<CrewCapabilityState, string> = {
  available: 'Liberado',
  unavailable: 'Indisponível no Mac',
  off: 'Fora do escopo',
};

function CapabilityStatus({ state, loaded }: { state: CrewCapabilityState; loaded?: boolean }) {
  return <span className="crew-capability-status" data-state={state}>
    {loaded && state === 'available' ? 'Carregada' : STATES[state]}
  </span>;
}

export default function CrewBotCapabilities({ botId, rooms, initialRoomId }: {
  botId: string; rooms: CrewRoom[]; initialRoomId?: string;
}) {
  const [roomId, setRoomId] = useState(initialRoomId ?? '');
  const [revision, setRevision] = useState(0);
  const [result, setResult] = useState<{ roomId: string; revision: number; data?: Capabilities; error?: string }>();
  const visible = result?.roomId === roomId && result.revision === revision ? result : undefined;

  useEffect(() => {
    let active = true;
    void crew.botCapabilities(botId, roomId || undefined)
      .then((data) => { if (active) setResult({ roomId, revision, data }); })
      .catch((error: unknown) => { if (active) setResult({ roomId, revision, error: String(error) }); });
    return () => { active = false; };
  }, [botId, roomId, revision]);

  const data = visible?.data;
  const toolsByScope = new Map<string, Capabilities['tools']>();
  for (const tool of [...(data?.tools ?? []), ...(data?.zion_tools ?? [])]) {
    const group = toolsByScope.get(tool.scope);
    if (group) group.push(tool);
    else toolsByScope.set(tool.scope, [tool]);
  }

  return <div className="crew-bot-screen-stack crew-capabilities">
    <GlassSelect value={roomId} onChange={setRoomId} ariaLabel="Onde o bot conversa" showLabel
      options={[
        { value: '', label: 'Conversa direta', icon: <DesktopIcon name="chat" size={17} /> },
        ...rooms.map((room) => ({ value: room.id, label: room.name, icon: <DesktopIcon name="rooms" size={17} /> })),
      ]} />
    <CrewBotSkills key={botId} botId={botId} outsideScope={data?.uses_catalog_skills === false} />
    {!visible && <p className="crew-bot-empty" role="status">Conferindo o perfil de leitura no Mac…</p>}
    {visible?.error && <section className="crew-bot-block">
      <p className="crew-bot-warning" role="alert">{visible.error}</p>
      <button type="button" className="crew-secondary" onClick={() => setRevision((value) => value + 1)}>Consultar de novo</button>
    </section>}
    {data && <>
      <section className="crew-bot-block" aria-label="Skills do perfil">
        <header><h3>Skills do perfil</h3></header>
        <ul className="crew-capability-card">
          {data.skills.map((skill) => <li key={skill.name}>
            <span className="crew-capability-icon"><DesktopIcon name="book" size={16} /></span>
            <span className="crew-capability-details">
              <strong>{skill.name}</strong>
              <small>{skill.origin}{skill.version && ` · ${skill.version}`}</small>
            </span>
            <CapabilityStatus state={skill.state} loaded />
          </li>)}
        </ul>
      </section>
      <section className="crew-bot-block" aria-label="Ferramentas">
        <header><h3>Ferramentas de leitura</h3></header>
        {[...toolsByScope].map(([scope, tools]) => <div className="crew-capability-group" key={scope}>
          <h4>
            <DesktopIcon name={scope === 'Zion da sala' ? 'zion' : 'code'} size={15} />
            {scope}
          </h4>
          <ul className="crew-capability-card">
            {tools.map((tool) => <li key={tool.name}>
              <strong className="crew-capability-details">{tool.name}</strong>
              <CapabilityStatus state={tool.state} />
            </li>)}
          </ul>
        </div>)}
        {data.domain && <p className="crew-bot-footnote">Domínio Zion · {data.domain}</p>}
        <p className="crew-capability-repo">
          <DesktopIcon name="folder" size={16} />
          <span>{data.allow_repo ? 'Consulta sem repositório. Você pode escolher uma cópia de leitura no envio.'
            : 'Leitura de repositório indisponível neste escopo.'}</span>
        </p>
      </section>
    </>}
  </div>;
}
