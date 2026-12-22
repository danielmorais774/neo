type TabOption<Value extends string> = { value: Value; label: string };

export default function CrewTabs<Value extends string>({ id, label, value, tabs, panelId, onChange }: {
  id: string;
  label: string;
  value: Value;
  tabs: readonly TabOption<Value>[];
  panelId?: string;
  onChange: (value: Value) => void;
}) {
  return <div className="crew-tabs" role="tablist" aria-label={label}>
    {tabs.map((tab, index) => <button key={tab.value} type="button" role="tab"
      id={`${id}-tab-${tab.value}`} aria-controls={panelId ?? `${id}-panel-${tab.value}`}
      aria-selected={value === tab.value} tabIndex={value === tab.value ? 0 : -1}
      onClick={() => onChange(tab.value)} onKeyDown={(event) => {
        const nextIndex = {
          ArrowLeft: (index + tabs.length - 1) % tabs.length,
          ArrowRight: (index + 1) % tabs.length,
          Home: 0,
          End: tabs.length - 1,
        }[event.key];
        if (nextIndex === undefined) return;
        event.preventDefault();
        const next = tabs[nextIndex].value;
        onChange(next);
        document.getElementById(`${id}-tab-${next}`)?.focus();
      }}>{tab.label}</button>)}
  </div>;
}
