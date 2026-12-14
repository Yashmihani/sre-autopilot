import { History } from 'lucide-react'
import { EmptyState } from '../common/States'
import { formatDateTime } from '../../lib/format'

const DOT = { detection: 'bg-crit', audit: 'bg-muted', agent: 'bg-info', resolution: 'bg-ok' }

export default function TimelinePanel({ entries }) {
  if (!entries.length) return <EmptyState icon={History} title="No events yet" />
  return (
    <ol className="space-y-4 p-5">
      {entries.map((t, i) => (
        <li key={i} className="flex gap-3">
          <span className={`mt-1.5 h-2.5 w-2.5 shrink-0 rounded-full ${DOT[t.kind] || DOT.audit}`} />
          <div className="min-w-0">
            <p className="text-sm font-medium">{t.title}</p>
            <p className="text-xs text-muted">{formatDateTime(t.ts)}</p>
            {t.detail && Object.keys(t.detail).length > 0 && (
              <p className="mt-0.5 break-words font-mono text-xs text-muted">{JSON.stringify(t.detail).slice(0, 240)}</p>
            )}
          </div>
        </li>
      ))}
    </ol>
  )
}