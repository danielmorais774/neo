import { useEffect, useState } from 'react';
import { crew, type CrewCatalogSkill, type CrewInstalledSkill } from '../lib/crew';
import CrewSkillCatalog from './CrewSkillCatalog';
import DesktopIcon from './DesktopIcon';

export default function CrewBotSkills({ botId, outsideScope }: { botId: string; outsideScope: boolean }) {
  const [open, setOpen] = useState(false);
  const [skills, setSkills] = useState<CrewInstalledSkill[]>();
  const [loadError, setLoadError] = useState('');
  const [revision, setRevision] = useState(0);
  const [removing, setRemoving] = useState('');
  const [notice, setNotice] = useState('');
  const [actionError, setActionError] = useState('');

  useEffect(() => {
    let active = true;
    void crew.botSkills(botId).then(
      (data) => { if (active) setSkills(data.skills); },
      (error: unknown) => { if (active) setLoadError(String(error)); },
    );
    return () => { active = false; };
  }, [botId, revision]);

  async function install(skill: CrewCatalogSkill) {
    const data = await crew.installBotSkill(botId, skill.source_url);
    setSkills(data.skills);
    setNotice(`${skill.name} instalada.`);
  }

  async function remove(skill: CrewInstalledSkill) {
    setRemoving(skill.id);
    setNotice('');
    setActionError('');
    try {
      const data = await crew.removeBotSkill(botId, skill.id);
      setSkills(data.skills);
      setNotice(`${skill.name} removida.`);
    } catch (error) {
      setActionError(String(error));
    } finally {
      setRemoving('');
    }
  }

  return <section className="crew-bot-block crew-capability-bot-skills" aria-label="Skills do bot">
    <header>
      <h3>Skills do bot</h3>
      <button type="button" className="crew-secondary crew-capability-add" aria-haspopup="dialog" disabled={Boolean(removing)}
        onClick={() => { setActionError(''); setOpen(true); }}><DesktopIcon name="plus" size={15} />Adicionar skills</button>
    </header>
    {outsideScope && <p className="crew-bot-footnote">Esta sala usa um perfil publicado. As skills abaixo valem nas conversas que usam o perfil do bot.</p>}
    {!skills && !loadError && <p className="crew-bot-empty" role="status">Carregando skills instaladas…</p>}
    {loadError && <div className="crew-bot-skills-actions">
      <p className="crew-bot-footnote crew-bot-warning" role="alert">{loadError}</p>
      <button type="button" className="crew-secondary" onClick={() => {
        setLoadError('');
        setRevision((value) => value + 1);
      }}>Tentar de novo</button>
    </div>}
    {skills?.length === 0 && <p className="crew-capability-empty">Nenhuma skill instalada pelo catálogo.</p>}
    {skills && skills.length > 0 && <ul className="crew-bot-rows">
      {skills.map((skill) => <li key={skill.id}>
        <DesktopIcon name="book" size={16} />
        <span><strong title={skill.name}>{skill.name}</strong>
          <small className="crew-bot-skill-description" title={skill.description}>{skill.description}</small>
        </span>
        <button type="button" className="crew-secondary crew-bot-danger" disabled={Boolean(removing)}
          aria-label={`Remover ${skill.name}`} onClick={() => void remove(skill)}>
          {removing === skill.id ? 'Removendo…' : 'Remover'}
        </button>
      </li>)}
    </ul>}
    {notice && <p className="crew-bot-footnote" role="status">{notice}</p>}
    {actionError && <p className="crew-bot-footnote crew-bot-warning" role="alert">{actionError}</p>}
    {open && <CrewSkillCatalog botId={botId} installed={skills} onInstall={install} onClose={() => setOpen(false)} />}
  </section>;
}
