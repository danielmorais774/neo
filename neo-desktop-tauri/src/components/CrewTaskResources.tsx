import type { CrewPinnedWorkspace, CrewTaskWorkspace, CrewWorkspace } from '../lib/crew';
import { SelectInput } from './CrewFormControls';

export function CrewPinnedResources({ scope }: { scope: CrewPinnedWorkspace }) {
  const writes = [scope.edit, ...(scope.edit_more ?? [])];
  return <ul className="crew-activity-list" aria-label="Bases do Workspace">
    {[...writes, ...scope.read].map((item, index) => <li key={item.resource_id}>
      {item.alias} · {index < writes.length ? 'Edição' : 'Leitura'} · <code title={item.sha}>{item.sha.slice(0, 12)}</code>
      {scope.edit_targets?.[index] && <> · {scope.edit_targets[index]}</>}
    </li>)}
  </ul>;
}

export default function CrewTaskResources({ workspace, selection, disabled, target, coordinated, onChange }: {
  workspace: CrewWorkspace; selection: CrewTaskWorkspace; disabled: boolean; target?: string | null;
  coordinated?: boolean;
  onChange: (selection: CrewTaskWorkspace) => void;
}) {
  const multiEdit = coordinated && workspace.workspace_multi_edit;
  const additional = selection.edit_more ?? [];
  const repos = workspace.links.filter((item) => item.kind === 'git_repo');
  return <fieldset className="crew-task-resources" disabled={disabled}>
    <legend>Recursos da tarefa</legend>
    {repos.map((item) => {
      const id = item.resource_id;
      const mode = selection.edit === id || additional.includes(id) ? 'edit' : selection.read.includes(id) ? 'read' : 'none';
      return <SelectInput key={id} compact label={<>
        {item.alias} {item.sha && <code title={item.sha}>{item.sha.slice(0, 12)}</code>}
        {!item.available && ' · Indisponível'}
      </>} aria-label={`Acesso a ${item.alias}`} value={mode} disabled={!item.available && mode === 'none'}
          onChange={(event) => {
            const next = event.target.value;
            let primary = selection.edit;
            let others = additional.filter((entry) => entry !== id);
            if (next === 'edit') {
              if (!multiEdit || item.name === target || !primary) {
                if (multiEdit && primary && primary !== id) others = [...others, primary];
                primary = id;
              } else if (primary !== id) {
                others = [...others, id];
              }
            } else if (primary === id) {
              primary = target ? '' : (others.shift() ?? '');
            }
            onChange({
              edit: primary,
              ...(others.length ? { edit_more: others } : {}),
              read: next === 'read' ? [...selection.read.filter((entry) => entry !== id), id]
                : selection.read.filter((entry) => entry !== id),
            });
          }}>
          <option value="none">Sem acesso</option>
          <option value="read" disabled={!item.available}>Leitura</option>
          <option value="edit" disabled={!item.available || (!!target && item.name !== target)}>Edição</option>
      </SelectInput>;
    })}
  </fieldset>;
}
