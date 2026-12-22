import './CrewDesk.css';
import { useId, useState } from 'react';
import { crew, type CrewAction, type CrewAnswer } from '../lib/crew';
import DesktopIcon from './DesktopIcon';
import { ChoiceInput, TextArea } from './CrewFormControls';

function questionTitle(message: string) {
  if (message === 'Please answer the following questions.') return 'Perguntas do agente';
  if (message === 'Codex needs your input to continue.') return 'O agente precisa da sua resposta';
  return message || 'Pergunta do agente';
}

function responseLabel(label: string) {
  if (label === 'Type your own answer, or add a note to the option you chose above (optional).'
    || label === 'Type your own answer to add to your selection above (optional).') return 'Resposta livre';
  if (label === 'Additional answer or note') return 'Resposta adicional ou observação';
  return label;
}

export function CrewActionCard({ item, onDone }: { item: CrewAction; onDone?: () => void }) {
  const formId = useId();
  const [values, setValues] = useState<CrewAnswer>({});
  const [submitting, setSubmitting] = useState<'allow' | 'deny'>();
  const [problem, setProblem] = useState('');
  const [done, setDone] = useState<'allow' | 'deny'>();
  const isQuestion = item.kind === 'question';
  const answers: CrewAnswer = {};
  for (const [id, value] of Object.entries(values)) {
    const trimmed = typeof value === 'string' ? value.trim() : value;
    if (trimmed !== '') answers[id] = trimmed;
  }
  const canAnswer = !item.fields.length || (Object.keys(answers).length > 0
    && item.fields.every((field) => !field.required || Object.hasOwn(answers, field.id)));
  const busy = !!submitting;

  if (done) return isQuestion ? <p className="crew-question-result" role="status">
    <DesktopIcon name="check" size={15} />
    {done === 'allow' ? 'Resposta enviada' : 'Pergunta recusada'}
  </p> : null;

  function update(id: string, value: CrewAnswer[string] | undefined) {
    setValues((old) => {
      const next = { ...old };
      if (value === undefined) delete next[id];
      else next[id] = value;
      return next;
    });
  }

  async function decide(decision: 'allow' | 'deny') {
    if (submitting || (isQuestion && decision === 'allow' && !canAnswer)) return;
    setSubmitting(decision);
    setProblem('');
    try {
      if (item.kind === 'plan_approval') {
        if (!item.repo || !item.fingerprint) return;
        await crew.approve(item.task_id, item.revision, item.repo, item.fingerprint);
      } else {
        await crew.decide(item.id, item.revision, decision, decision === 'allow' ? answers : {});
      }
      setDone(decision);
      onDone?.();
    } catch (error) {
      setProblem(String(error));
    } finally {
      setSubmitting(undefined);
    }
  }

  function writeAnswer(field: CrewAction['fields'][number], parent?: CrewAction['fields'][number]) {
    const id = `${formId}-${field.id}`;
    const selected = parent && Object.hasOwn(answers, parent.id);
    const label = parent ? (selected ? (parent.multiple ? 'Resposta adicional' : 'Observação') : 'Resposta livre')
      : responseLabel(field.label);
    const hint = parent ? null : field.description;
    return <TextArea id={id} label={<>{label}{!field.required && selected && <small>Opcional</small>}</>}
      hint={hint ?? undefined} compact rows={2} maxLength={500} required={field.required}
      placeholder={selected ? 'Acrescente um detalhe…' : 'Digite sua resposta…'}
      value={String(values[field.id] ?? '')}
      onChange={(event) => update(field.id, event.currentTarget.value || undefined)} />;
  }

  if (isQuestion) return (
    <form className="crew-question" aria-labelledby={`${formId}-title`} aria-busy={busy}
      onSubmit={(event) => { event.preventDefault(); void decide('allow'); }}>
      <header className="crew-question-heading">
        <span className="crew-question-icon"><DesktopIcon name="chat" size={19} /></span>
        <h3 id={`${formId}-title`}>{questionTitle(item.message)}</h3>
      </header>
      <fieldset className="crew-question-fields" disabled={busy}>
        {item.fields.filter((field) => !field.companion_of).map((field) => {
          const choices = field.choices ?? (field.boolean ? ['Sim', 'Não'] : null);
          if (!choices) return <div key={field.id}>{writeAnswer(field)}</div>;
          const current = values[field.id];
          const companion = item.fields.find((candidate) => candidate.companion_of === field.id);
          const id = `${formId}-${field.id}`;
          return <fieldset className="crew-question-group" key={field.id}
            aria-describedby={field.description ? `${id}-hint` : undefined}>
            <legend>{field.label}</legend>
            {field.description && <p id={`${id}-hint`}>{field.description}</p>}
            <div className="crew-question-options">
              {choices.map((choice, index) => {
                const value = field.choices ? index : index === 0;
                const picked = Array.isArray(current) ? current : [];
                const checked = field.multiple ? picked.includes(index) : current === value;
                const description = field.choice_descriptions?.[index];
                const choiceId = `${id}-${index}`;
                return <label className="crew-question-option" key={index} htmlFor={choiceId}>
                  <ChoiceInput id={choiceId} type={field.multiple ? 'checkbox' : 'radio'} name={id}
                    checked={checked} required={field.required && !field.multiple}
                    aria-labelledby={`${choiceId}-label`}
                    aria-describedby={description ? `${choiceId}-description` : undefined}
                    onChange={(event) => {
                      if (!field.multiple) return update(field.id, value);
                      const next = event.currentTarget.checked ? [...picked, index].sort((a, b) => a - b)
                        : picked.filter((option) => option !== index);
                      update(field.id, next.length ? next : undefined);
                    }} />
                  <span className="crew-question-option-copy">
                    <span id={`${choiceId}-label`}>{choice}</span>
                    {description && <small id={`${choiceId}-description`}>{description}</small>}
                  </span>
                </label>;
              })}
            </div>
            {!field.required && !field.multiple && current !== undefined &&
              <button type="button" className="crew-question-clear" onClick={() => update(field.id, undefined)}>
                Limpar seleção
              </button>}
            {companion && writeAnswer(companion, field)}
          </fieldset>;
        })}
      </fieldset>
      {problem && <p className="crew-question-error" role="alert">{problem}</p>}
      <footer className="crew-question-actions">
        <button type="button" className="crew-question-decline" disabled={busy} onClick={() => void decide('deny')}>
          {submitting === 'deny' ? 'Recusando…' : 'Recusar'}
        </button>
        <button type="submit" className="crew-question-submit" disabled={busy || !canAnswer}>
          <DesktopIcon name="send" size={15} />{submitting === 'allow' ? 'Enviando…' : 'Responder'}
        </button>
      </footer>
    </form>
  );

  return (
    <div className="crew-live-request">
      <p>{item.message}</p>
      <div className="crew-run-actions">
        <button type="button" disabled={busy} onClick={() => void decide('allow')}>
          {item.kind === 'plan_approval' ? 'Aprovar execução' : 'Permitir uma vez'}
        </button>
        {item.kind !== 'plan_approval' &&
          <button type="button" disabled={busy} onClick={() => void decide('deny')}>Recusar</button>}
      </div>
      {problem && <p role="alert">{problem}</p>}
    </div>
  );
}

export function CrewInboxBlocks({ items }: { items: CrewAction[] }) {
  const groups = new Map<string, CrewAction[]>();
  for (const item of items) {
    const group = groups.get(item.task_id) ?? [];
    group.push(item);
    groups.set(item.task_id, group);
  }
  return [...groups].map(([task, requests]) => (
    <article key={task} id={`crew:${task}`} className="chv-block" aria-label="Pedido da Oficina">
      <header className="chv-block-head">
        <strong>{requests[0].title}</strong>
        <span className="chv-kind">Oficina</span>
      </header>
      {requests.map((item) => <CrewActionCard key={item.id} item={item} />)}
    </article>
  ));
}
