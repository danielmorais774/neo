import type { CrewActivityRun } from './crew';

export const TOOL_LABELS: Record<string, [string, string]> = {
  search: ['Buscar', 'Buscando'], read: ['Ler', 'Lendo'], edit: ['Editar', 'Editando'],
  delete: ['Excluir', 'Excluindo'], move: ['Mover', 'Movendo'], execute: ['Terminal', 'Executando comando'],
  fetch: ['Consultar', 'Consultando'], think: ['Planejar', 'Planejando'], switch_mode: ['Modo', 'Preparando execução'],
};

const MILESTONES: Record<string, string> = {
  tool_call: 'Ferramenta chamada', tool_read: 'Leitura solicitada', tool_edit: 'Edição solicitada',
  candidate: 'Entrega enviada para verificação', tested: 'Testes concluídos', reviewed: 'Revisão recebida',
  resumed: 'Sessão retomada',
  cancelled: 'Execução cancelada', failed: 'Execução falhou', partial: 'Execução incompleta',
  unknown: 'Aguardando confirmação do Mac', lost: 'Sessão indisponível',
};

export type Tool = { id: string; kind?: string; title?: string; status?: string; output?: string; integration?: string };
type ActivityText = { seq: number; text: string; kind?: string };
type ActivityItem = { seq: number; tool: Tool } | ActivityText;

export function entries(run: CrewActivityRun) {
  const items: ActivityItem[] = [];
  const tools = new Map<string, Tool>();
  const messages = new Map<string, ActivityText>();
  for (const { seq, type, payload } of run.events) {
    if (type === 'tool_call' && payload?.id) {
      let tool = tools.get(payload.id);
      if (!tool) {
        tool = { id: payload.id };
        tools.set(payload.id, tool);
        items.push({ seq, tool });
      }
      Object.assign(tool, payload);
    } else if (type === 'answer' && payload?.id && payload.text) {
      const previous = messages.get(payload.id);
      if (previous) previous.text = payload.text;
      else {
        const item = { seq, text: payload.text, kind: payload.kind };
        items.push(item);
        messages.set(payload.id, item);
      }
    } else if (payload?.text || MILESTONES[type]) {
      items.push({ seq, text: payload?.text ?? MILESTONES[type] });
    }
  }
  return { items, tools: [...tools.values()] };
}

export function workedFor(runs: CrewActivityRun[], now?: number) {
  const intervals = runs.flatMap(({ started_at, ended_at, status }) => {
    const start = Date.parse(started_at ?? '');
    const end = ended_at ? Date.parse(ended_at) : status === 'running' ? now ?? NaN : NaN;
    return end >= start ? [{ start, end }] : [];
  }).sort((a, b) => a.start - b.start);
  if (!intervals.length) return '';
  let elapsed = 0;
  let previousEnd = intervals[0].start;
  for (const { start, end } of intervals) {
    elapsed += Math.max(0, end - Math.max(start, previousEnd));
    previousEnd = Math.max(end, previousEnd);
  }
  const seconds = Math.floor(elapsed / 1000);
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor(seconds / 60) % 60;
  const remainder = seconds % 60;
  return [hours && `${hours} h`, minutes && `${minutes} min`, remainder && `${remainder} s`]
    .filter(Boolean).join(' ') || 'menos de 1 s';
}

export function activityRows(items: ActivityItem[], running: boolean) {
  const rows: (ActivityItem | { seq: number; group: Tool[] })[] = [];
  for (const item of items) {
    if ('tool' in item && (!running || ['completed', 'failed', 'cancelled'].includes(item.tool.status ?? ''))) {
      const last = rows.at(-1);
      if (last && 'group' in last) last.group.push(item.tool);
      else rows.push({ seq: item.seq, group: [item.tool] });
    } else rows.push(item);
  }
  return rows;
}
