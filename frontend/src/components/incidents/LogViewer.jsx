import { useState } from 'react'
import { ScrollText } from 'lucide-react'
import { EmptyState } from '../common/States'

const LEVEL = { FATAL: 'text-crit font-semibold', ERROR: 'text-crit', WARN: 'text-warn', INFO: 'text-muted' }

export default function LogViewer({ logs, cited }) {
  const [onlyProblems, setOnlyProblems] = useState(false)
  if (!logs.length) {
    return <EmptyState icon={ScrollText} title="No log evidence captured">The monitor captured no log lines for this incident.</EmptyState>
  }
  const rows = logs.map((l, i) => ({ ...l, ref: `L${i + 1}` }))  // same numbering the agents were given
  const shown = onlyProblems ? rows.filter((r) => r.level !== 'INFO') : rows
  return (
    <div>
      <div className="flex flex-wrap items-center justify-between gap-2 px-5 py-3 text-[13px] text-muted">
        <span>Observed log lines. Ids (L1, L2, ...) are what the agents cite; highlighted lines are cited by a hypothesis.</span>
        <label className="flex cursor-pointer items-center gap-2">
          <input type="checkbox" checked={onlyProblems} onChange={(e) => setOnlyProblems(e.target.checked)} />
          Warnings and errors only
        </label>
      </div>
      <div className="max-h-[28rem] overflow-auto border-t border-line font-mono text-[12.5px] leading-6">
        {shown.map((r) => (
          <div key={r.id} className={`flex gap-3 border-l-2 px-5 py-0.5 ${cited.has(r.ref) ? 'border-accent bg-accent/10' : 'border-transparent'}`}>
            <span className="w-9 shrink-0 text-muted">{r.ref}</span>
            <span className="hidden w-[4.5rem] shrink-0 text-muted sm:block">{new Date(r.ts).toLocaleTimeString()}</span>
            <span className={`w-12 shrink-0 ${LEVEL[r.level] || 'text-muted'}`}>{r.level}</span>
            <span className="min-w-0 break-words">
              {r.message}
              {r.raw?.source === 'monitor' && <span className="ml-2 rounded bg-bg-2 px-1 text-[11px] text-muted">monitor</span>}
            </span>
          </div>
        ))}
        {!shown.length && <p className="px-5 py-6 text-center text-muted">No warnings or errors.</p>}
      </div>
    </div>
  )
}