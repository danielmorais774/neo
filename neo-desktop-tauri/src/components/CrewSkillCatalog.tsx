import { useEffect, useState } from 'react';
import {
  crew, type CrewCatalogSkill, type CrewInstalledSkill, type CrewSkillCatalog as SearchPage, type CrewSkillCatalogHome,
} from '../lib/crew';
import { electronAPI } from '../lib/tauriApi';
import CrewDialog from './CrewDialog';
import DesktopIcon from './DesktopIcon';
import { SearchInput } from './CrewFormControls';
import './CrewSkillCatalog.css';

const TOPICS = [
  { label: 'Figma', query: 'figma' },
  { label: 'Documentação', query: 'documentation' },
  { label: 'Análise de dados', query: 'data analysis' },
  { label: 'Automação', query: 'automation' },
];
const count = new Intl.NumberFormat('pt-BR', { notation: 'compact', maximumFractionDigits: 1 });
const fullCount = new Intl.NumberFormat('pt-BR');
const date = new Intl.DateTimeFormat('pt-BR', { dateStyle: 'medium', timeZone: 'UTC' });
const languages = new Intl.DisplayNames('pt-BR', { type: 'language', fallback: 'none' });

function catalogError(error: unknown): string {
  return String(error).replace(/^neo-core respondeu \d{3}[^:]*:\s*/, '');
}

function SkillAvatar({ owner }: { owner: string }) {
  const [failed, setFailed] = useState(false);
  return <span className="crew-skill-avatar">
    {owner && !failed
      ? <img alt="" loading="lazy" referrerPolicy="no-referrer"
        src={`https://avatars.githubusercontent.com/${encodeURIComponent(owner)}?size=96`} onError={() => setFailed(true)} />
      : <DesktopIcon name="book" size={19} />}
  </span>;
}

function SkillCard({ skill, installed, installing, disabled, error, onInstall }: {
  skill: CrewCatalogSkill; installed: boolean; installing: boolean; disabled: boolean; error?: string;
  onInstall: () => void;
}) {
  const [linkError, setLinkError] = useState('');
  const repository = skill.repository || new URL(skill.source_url).pathname.split('/').slice(1, 3).join('/');
  const owner = repository.split('/')[0];
  const language = skill.language ? languages.of(skill.language) : undefined;
  const updated = skill.updated_at ? new Date(skill.updated_at * 1000) : undefined;
  return <li className="crew-skill-card">
    <div className="crew-skill-card-identity">
      <SkillAvatar key={owner} owner={owner} />
      <div>
        <h5 title={skill.name}>{skill.name}</h5>
        <button type="button" className="crew-link crew-skill-repo"
          aria-label={`Abrir ${skill.name} no GitHub`} title={repository}
          onClick={() => {
            setLinkError('');
            void electronAPI.openExternalUrl(skill.source_url).catch((reason: unknown) => setLinkError(catalogError(reason)));
          }}>{repository}</button>
      </div>
    </div>
    {skill.description && <p className="crew-skill-description">{skill.description}</p>}
    <div className="crew-skill-metadata">
      {typeof skill.stars === 'number' && <span title={`${fullCount.format(skill.stars)} estrelas do repositório no GitHub`}>
        <span aria-hidden="true">★</span> {count.format(skill.stars)} estrelas no GitHub
      </span>}
      {typeof skill.bot_count === 'number' && <span>{skill.bot_count === 1 ? 'Em 1 bot' : `Em ${skill.bot_count} bots`}</span>}
      {language && <span>{language}</span>}
      {updated && !Number.isNaN(+updated) && <time dateTime={updated.toISOString()}>Atualizada em {date.format(updated)}</time>}
    </div>
    {(error || linkError) && <p className="crew-skill-error" role="alert">{error || linkError}</p>}
    <div className="crew-skill-card-action">
      {installed
        ? <span className="crew-skill-installed"><DesktopIcon name="check" size={15} /> Instalada</span>
        : <button type="button" className="crew-primary" disabled={disabled} aria-label={`Instalar ${skill.name}`}
          onClick={onInstall}>{installing ? 'Instalando…' : 'Instalar'}</button>}
    </div>
  </li>;
}

type SearchRequest = { term: string; page: number };

export default function CrewSkillCatalog({ botId, installed, onInstall, onClose }: {
  botId: string; installed: CrewInstalledSkill[] | undefined; onInstall: (skill: CrewCatalogSkill) => Promise<void>;
  onClose: () => void;
}) {
  const [home, setHome] = useState<CrewSkillCatalogHome>();
  const [homeError, setHomeError] = useState('');
  const [homeRevision, setHomeRevision] = useState(0);
  const [query, setQuery] = useState('');
  const [request, setRequest] = useState<SearchRequest>();
  const [response, setResponse] = useState<{ request: SearchRequest; data?: SearchPage; error?: string }>();
  const [pending, setPending] = useState('');
  const [installError, setInstallError] = useState<{ source: string; message: string }>();
  const [notice, setNotice] = useState('');

  useEffect(() => {
    let active = true;
    void crew.botSkillCatalogHome(botId).then(
      (data) => { if (active) { setHome(data); setHomeError(''); } },
      (reason: unknown) => { if (active) setHomeError(catalogError(reason)); },
    );
    return () => { active = false; };
  }, [botId, homeRevision]);

  useEffect(() => {
    if (!request) return;
    let active = true;
    void crew.searchBotSkills(botId, request.term, request.page).then(
      (data) => { if (active) setResponse({ request, data }); },
      (reason: unknown) => { if (active) setResponse({ request, error: catalogError(reason) }); },
    );
    return () => { active = false; };
  }, [botId, request]);

  const searchResult = request && response?.request === request ? response : undefined;
  const page = searchResult?.data;
  const installedSources = new Set(installed?.map((skill) => skill.source_url));

  async function install(skill: CrewCatalogSkill) {
    setPending(skill.source_url);
    setInstallError(undefined);
    setNotice('');
    try {
      await onInstall(skill);
      setNotice(`${skill.name} instalada neste bot.`);
      setHomeRevision((value) => value + 1);
    } catch (error) {
      setInstallError({ source: skill.source_url, message: catalogError(error) });
    } finally {
      setPending('');
    }
  }

  function showHome() {
    setQuery('');
    setRequest(undefined);
  }

  function showSearch(term: string, page = 1) {
    setQuery(term);
    setRequest({ term, page });
  }

  function renderCards(skills: CrewCatalogSkill[]) {
    return <ul className="crew-skill-grid">
      {skills.map((skill) => <SkillCard key={skill.source_url} skill={skill}
        installed={installedSources.has(skill.source_url)} installing={pending === skill.source_url}
        disabled={!installed || Boolean(pending)} error={installError?.source === skill.source_url ? installError.message : undefined}
        onInstall={() => void install(skill)} />)}
    </ul>;
  }

  return <CrewDialog title="Catálogo de skills" description="Encontre na SkillsMP instruções para adicionar a este bot."
    icon="book" className="crew-skill-dialog" busy={Boolean(pending)} onClose={onClose}>
    <form className="crew-skill-search" onSubmit={(event) => {
      event.preventDefault();
      if (query.trim()) showSearch(query.trim());
    }}>
      <SearchInput autoFocus label="Buscar na SkillsMP" placeholder="Buscar por nome ou assunto"
        value={query} maxLength={200} onChange={(event) => setQuery(event.target.value)} />
      {request && <button type="button" className="crew-secondary" onClick={showHome}>Início</button>}
      <button type="submit" className="crew-primary" disabled={!query.trim()}>Buscar</button>
    </form>
    <p className="crew-skill-note">A instalação importa o SKILL.md. Algumas skills usam ferramentas ou arquivos adicionais.</p>
    <div className="crew-skill-status" role="status">{notice}</div>
    {request ? <section className="crew-skill-section" aria-label="Resultados da busca">
      <h4>Resultados para “{request.term}”</h4>
      {!searchResult && <p className="crew-bot-empty" role="status">Buscando skills…</p>}
      {searchResult?.error && <p className="crew-skill-error" role="alert">{searchResult.error}</p>}
      {page && (page.skills.length ? renderCards(page.skills) :
        <p className="crew-bot-empty">Nenhuma skill disponível nesta página.</p>)}
      {page && (page.page > 1 || page.has_next) && <div className="crew-skill-pagination">
        <button type="button" className="crew-secondary" disabled={page.page <= 1}
          onClick={() => showSearch(request.term, page.page - 1)}>Anterior</button>
        <small>Página {page.page}</small>
        <button type="button" className="crew-secondary" disabled={!page.has_next}
          onClick={() => showSearch(request.term, page.page + 1)}>Próxima</button>
      </div>}
    </section> : <>
      <div className="crew-skill-topics" aria-label="Assuntos do catálogo">
        {TOPICS.map((topic) => <button key={topic.query} type="button" className="crew-secondary"
          onClick={() => showSearch(topic.query)}>{topic.label}</button>)}
      </div>
      {!!home?.most_installed.length && <section className="crew-skill-section" aria-label="Mais instaladas nos seus bots">
        <h4>Mais instaladas nos seus bots</h4>
        {renderCards(home.most_installed)}
      </section>}
      <section className="crew-skill-section" aria-label="Populares no GitHub">
        <h4>Populares no GitHub</h4>
        {!home && !homeError && <p className="crew-bot-empty" role="status">Carregando destaques…</p>}
        {(homeError || home?.popular_error) && <div className="crew-bot-skills-actions">
          <p className="crew-skill-error" role="alert">{homeError || home?.popular_error}</p>
          <button type="button" className="crew-secondary" onClick={() => {
            setHomeError('');
            setHome(undefined);
            setHomeRevision((value) => value + 1);
          }}>Tentar de novo</button>
        </div>}
        {home && (home.popular.length ? renderCards(home.popular) : !home.popular_error &&
          <p className="crew-bot-empty">Nenhum destaque disponível agora.</p>)}
      </section>
    </>}
  </CrewDialog>;
}
