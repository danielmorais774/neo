import type { CrewTask } from './crew';

const inactive = new Set(['delivered', 'merged', 'failed', 'cancelled', 'partial', 'lost', 'deleted', 'expired', 'rejected']);

export function testCommandSummary(passed: number) {
  return passed === 1 ? '1 comando de teste passou' : `${passed} comandos de teste passaram`;
}

export function isWork(task: CrewTask): boolean {
  return !task.room_message && task.recipe !== 'consultation';
}

/** A lista do fio já vem na ordem da mensagem mais recente. */
export function selectWork(tasks: CrewTask[], selected?: string): CrewTask | undefined {
  return tasks.find((task) => task.id === selected)
    ?? tasks.find((task) => !task.finished_at && !inactive.has(task.status))
    ?? tasks[0];
}
