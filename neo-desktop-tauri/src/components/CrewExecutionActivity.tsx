import { useEffect, useState } from 'react';
import type { CrewActivityRun } from '../lib/crew';
import { activityRows, entries, TOOL_LABELS, type Tool, workedFor } from '../lib/crewActivity';
import DesktopIcon from './DesktopIcon';

const TOOL_STATES: Record<string, string> = {
  pending: 'Pendente', in_progress: 'Executando', completed: 'Concluída', failed: 'Falhou',
  cancelled: 'Cancelada', interrupted: 'Interrompida',
};
function ToolRow({ tool, finished }: { tool: Tool; finished: boolean }) {
  const isQuestion = tool.title === 'Asking for your input';
  const label = isQuestion ? 'Pergunta ao usuário' : tool.integration ?? TOOL_LABELS[tool.kind ?? '']?.[0] ?? 'Ferramenta';
  const title = isQuestion ? undefined : tool.integration && tool.title?.startsWith(tool.integration + ': ')
    ? tool.title.slice(tool.integration.length + 2) : tool.title;
  const status = finished && (!tool.status || ['pending', 'in_progress'].includes(tool.status))
    ? 'interrupted' : tool.status ?? 'pending';
  const row = <>
    <DesktopIcon name={isQuestion ? 'chat' : tool.integration ? 'layers' : tool.kind === 'execute' ? 'terminal' : tool.kind === 'search' ? 'search' : 'file'} size={14} />
    <span className="crew-tool-name"><strong>{label}</strong>{title && <code>{title}</code>}</span>
    <span className="crew-tool-state" data-status={status}>{TOOL_STATES[status]}</span>
  </>;
  return tool.output ? <details className="crew-tool-output" open={!finished && status === 'in_progress'}>
    <summary className="crew-tool-row">{row}<DesktopIcon name="chevron" size={11} /></summary>
    <pre aria-label={`Saída de ${title || label}`}>{tool.output}</pre>
  </details> : <div className="crew-tool-row">{row}</div>;
}

const list = new Intl.ListFormat('pt-BR');

function ToolGroup({ tools, finished }: { tools: Tool[]; finished: boolean }) {
  if (tools.length === 1) return <ToolRow tool={tools[0]} finished={finished} />;
  const integrations = [...new Set(tools.flatMap((tool) => tool.integration ? [tool.integration] : []))];
  const commands = tools.filter((tool) => tool.kind === 'execute' && !tool.integration).length;
  const others = tools.filter((tool) => tool.kind !== 'execute' && !tool.integration).length;
  const activities = [
    integrations.length > 0 && `usou ${list.format(integrations)}`,
    commands > 0 && `executou ${commands === 1 ? '1 comando' : `${commands} comandos`}`,
    others > 0 && `chamou ${others === 1 ? '1 ferramenta' : `${others} ferramentas`}`,
  ].filter((label): label is string => typeof label === 'string');
  const title = list.format(activities);
  return <details className="crew-tool-group">
    <summary className="crew-tool-row"><DesktopIcon name="layers" size={14} />
      <span>{title.charAt(0).toUpperCase() + title.slice(1)}</span><DesktopIcon name="chevron" size={12} />
    </summary>
    <ul>{tools.map((tool) => <li key={tool.id}><ToolRow tool={tool} finished={finished} /></li>)}</ul>
  </details>;
}

export function CrewLiveTimer({ runs }: { runs: CrewActivityRun[] }) {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);
  const duration = workedFor(runs, now);
  return <span>{duration ? `Trabalhando há ${duration}` : 'Trabalhando…'}</span>;
}

export default function CrewExecutionActivity({ runs, live = false, hasQuestion = false }: {
  runs: CrewActivityRun[]; live?: boolean; hasQuestion?: boolean;
}) {
  const groups = runs.map((run) => ({ ...run, ...entries(run) }))
    .filter((run) => run.items.length || (run.started_at && (run.ended_at || (live && run.status === 'running'))));
  if (!groups.length) return null;
  const duration = workedFor(groups);
  const timeline = <div className="crew-execution-groups">
    {groups.map((run) => {
      const running = live && !run.ended_at && run.status === 'running';
      const finished = !live || !!run.ended_at;
      const rows = activityRows(run.items, running);
      const thinking = running && !run.tools.some((tool) => tool.status === 'in_progress' || tool.status === 'pending');
      return <section className="crew-execution-run" key={run.id}>
        {groups.length > 1 && <h4>{run.name}{run.attempt > 1 && ` · Tentativa ${run.attempt}`}</h4>}
        <ol>
          {rows.map((item) => <li key={item.seq}>
            {'group' in item ? <ToolGroup tools={item.group} finished={finished} />
              : 'tool' in item ? <ToolRow tool={item.tool} finished={finished} />
                : item.kind === 'summary' ? <p className="crew-activity-summary">
                  <DesktopIcon name="sparkles" size={14} /><span>{item.text}</span>
                </p> : <p className="crew-activity-note">{item.text}</p>}
          </li>)}
          {thinking && <li className="crew-activity-thinking" role="status">
            <DesktopIcon name="sparkles" size={14} />Pensando…
          </li>}
        </ol>
      </section>;
    })}
  </div>;
  if (live && !hasQuestion) return <div className="crew-execution-activity crew-execution-activity--live">{timeline}</div>;
  if (!groups.some((run) => run.items.length)) return duration ? <p className="crew-execution-activity">Trabalhou por {duration}</p> : null;
  return <details className="crew-execution-activity">
    <summary>
      <DesktopIcon name="chevron" size={13} />
      {!live && <DesktopIcon name="clock" size={14} />}
      <span>{live ? 'Atividade' : duration ? `Trabalhou por ${duration}` : 'Histórico da execução'}</span>
    </summary>
    {timeline}
  </details>;
}
