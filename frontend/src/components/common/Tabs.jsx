export default function Tabs({ tabs, value, onChange }) {
  return (
    <div role="tablist" className="flex gap-1 overflow-x-auto border-b border-line">
      {tabs.map((t) => {
        const active = t.id === value
        return (
          <button
            key={t.id} type="button" role="tab" aria-selected={active} onClick={() => onChange(t.id)}
            className={`-mb-px flex items-center gap-2 whitespace-nowrap border-b-2 px-3 py-2.5 text-sm font-medium transition-colors ${
              active ? 'border-accent text-ink' : 'border-transparent text-muted hover:text-ink'}`}
          >
            {t.label}
            {t.count != null && <span className="rounded-full bg-bg-2 px-1.5 text-xs text-muted">{t.count}</span>}
          </button>
        )
      })}
    </div>
  )
}