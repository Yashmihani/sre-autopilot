import { HealthBadge } from '../common/Badge'
import { pct } from '../../lib/format'

export default function ServiceHealthList({ services }) {
  return (
    <ul className="divide-y divide-line">
      {services.map((s) => (
        <li key={s.id} className="flex items-center justify-between gap-3 px-5 py-3">
          <div className="min-w-0">
            <p className="truncate text-sm font-medium">{s.name}</p>
            <p className="text-xs text-muted">
              {s.health === 'unknown'
                ? 'No recent sample'
                : `CPU ${s.cpu_percent?.toFixed(0) ?? '-'}% · Mem ${s.memory_percent?.toFixed(0) ?? '-'}% · Err ${pct(s.error_rate)} · p95 ${s.p95_ms?.toFixed(0) ?? '-'} ms`}
            </p>
          </div>
          <HealthBadge value={s.health} />
        </li>
      ))}
    </ul>
  )
}