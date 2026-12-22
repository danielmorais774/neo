import { useId, type ComponentPropsWithRef, type ReactNode } from 'react';
import DesktopIcon from './DesktopIcon';
import CrewIconButton from './CrewIconButton';
import './CrewFormControls.css';

type FieldCopy = { label: ReactNode; hint?: string; error?: string; hideLabel?: boolean; compact?: boolean };

type FieldAttributes = {
  id: string;
  'aria-describedby'?: string;
  'aria-invalid'?: true;
};

function Field({ label, hint, error, hideLabel, compact, id, describedBy, children }: FieldCopy & {
  id?: string;
  describedBy?: string;
  children: (attributes: FieldAttributes) => ReactNode;
}) {
  const generatedId = useId();
  const fieldId = id ?? generatedId;
  const hintId = hint ? `${fieldId}-hint` : undefined;
  const errorId = error ? `${fieldId}-error` : undefined;
  const description = [describedBy, hintId, errorId].filter(Boolean).join(' ');

  return <div className={compact ? 'crew-field crew-field--compact' : 'crew-field'}>
    <label className={hideLabel ? 'crew-field-label crew-field-label--hidden' : 'crew-field-label'} htmlFor={fieldId}>{label}</label>
    {children({
      id: fieldId,
      'aria-describedby': description || undefined,
      ...(error ? { 'aria-invalid': true } : {}),
    })}
    {hint && <span id={hintId} className="crew-field-hint">{hint}</span>}
    {error && <span id={errorId} className="crew-field-error">{error}</span>}
  </div>;
}

export function TextInput({ label, hint, error, hideLabel, compact, id, 'aria-describedby': describedBy, className = '', ...props }:
  FieldCopy & ComponentPropsWithRef<'input'>) {
  return <Field label={label} hint={hint} error={error} hideLabel={hideLabel} compact={compact} id={id} describedBy={describedBy}>
    {(attributes) => <input {...props} {...attributes} data-crew-autofocus={props.autoFocus || undefined}
      className={`crew-control ${className}`} />}
  </Field>;
}

export function TextArea({ label, hint, error, hideLabel, compact, id, 'aria-describedby': describedBy, className = '', ...props }:
  FieldCopy & ComponentPropsWithRef<'textarea'>) {
  return <Field label={label} hint={hint} error={error} hideLabel={hideLabel} compact={compact} id={id} describedBy={describedBy}>
    {(attributes) => <textarea {...props} {...attributes} data-crew-autofocus={props.autoFocus || undefined}
      className={`crew-control crew-control--textarea ${className}`} />}
  </Field>;
}

export function SelectInput({ label, hint, error, hideLabel, compact, id, 'aria-describedby': describedBy, className = '', children, ...props }:
  FieldCopy & ComponentPropsWithRef<'select'>) {
  return <Field label={label} hint={hint} error={error} hideLabel={hideLabel} compact={compact} id={id} describedBy={describedBy}>
    {(attributes) => <div className="crew-select">
      <select {...props} {...attributes} data-crew-autofocus={props.autoFocus || undefined}
        className={`crew-control crew-control--select ${className}`}>{children}</select>
      <span className="crew-select-chevron" aria-hidden="true"><DesktopIcon name="chevron" size={16} /></span>
    </div>}
  </Field>;
}

export function SearchInput({ label, hideLabel = true, id, onClear, className = '', ...props }:
  Omit<ComponentPropsWithRef<'input'>, 'type'> & { label: string; hideLabel?: boolean; onClear?: () => void }) {
  return <Field label={label} hideLabel={hideLabel} compact id={id} describedBy={props['aria-describedby']}>
    {(attributes) => <div className={`crew-search-field ${className}`}>
      <input {...props} {...attributes} type="search" data-crew-autofocus={props.autoFocus || undefined}
        className={onClear ? 'crew-control crew-control--search crew-control--clearable' : 'crew-control crew-control--search'} />
      <span className="crew-search-icon" aria-hidden="true"><DesktopIcon name="search" size={16} /></span>
      {onClear && props.value && <CrewIconButton icon="close" label="Limpar busca" className="crew-search-clear"
        disabled={props.disabled || props.readOnly} onClick={(event) => {
          event.currentTarget.parentElement?.querySelector('input')?.focus();
          onClear();
        }} />}
    </div>}
  </Field>;
}

export function ChoiceInput({ className = '', ...props }:
  Omit<ComponentPropsWithRef<'input'>, 'type'> & { type: 'checkbox' | 'radio' }) {
  return <input {...props} className={`crew-choice-control ${className}`} />;
}

export function CrewButton({ variant = 'secondary', className = '', type = 'button', ...props }:
  ComponentPropsWithRef<'button'> & { variant?: 'primary' | 'secondary' | 'danger' }) {
  return <button {...props} type={type} className={`crew-${variant} ${className}`} />;
}

export function Switch({ label, description, id, 'aria-describedby': describedBy, className = '', ...props }:
  Omit<ComponentPropsWithRef<'input'>, 'type' | 'role'> & { label: string; description?: ReactNode }) {
  const generatedId = useId();
  const switchId = id ?? generatedId;
  const labelId = `${switchId}-label`;
  const descriptionId = description ? `${switchId}-description` : undefined;
  const descriptionIds = [describedBy, descriptionId].filter(Boolean).join(' ');

  return <label className="crew-switch" htmlFor={switchId}>
    <span className="crew-switch-copy">
      <strong id={labelId}>{label}</strong>
      {description && <span id={descriptionId} className="crew-switch-description">{description}</span>}
    </span>
    <span className="crew-switch-toggle">
      <input {...props} id={switchId} type="checkbox" role="switch" aria-labelledby={labelId}
        aria-describedby={descriptionIds || undefined} className={`crew-switch-control ${className}`} />
      <span className="crew-switch-track" aria-hidden="true" />
    </span>
  </label>;
}
