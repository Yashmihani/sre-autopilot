import { HealthBadge } from '../common/Badge'
import { pct, timeAgo } from '../../lib/format'

export default function ServiceTable({ services, selectedId, onSelect }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-sm">
        <thead>
          <tr className="border-b border-line text-xs uppercase tracking-wide text-muted">
            <th className="px-5 py-2.5 font-medium">Service</th>
            <th className="px-3 py-2.5 font-medium">Health</th>
            <th className="px-3 py-2.5 font-medium">CPU</th>
            <th className="px-3 py-2.5 font-medium">Memory</th>
            <th className="px-3 py-2.5 font-medium">Error rate</th>
            <th className="px-3 py-2.5 font-medium">p95</th>
            <th className="px-5 py-2.5 font-medium">Last sample</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-line">
          {services.map((s) => {
            const sel = s.id === selectedId
            const live = s.health !== 'unknown'
            return (
              <tr key={s.id} onClick={() => onSelect(s.id)} aria-selected={sel}
                className={`cursor-pointer transition-colors hover:bg-bg-2 ${sel ? 'bg-accent/5' : ''}`}>
                <td className="px-5 py-3">
                  <button type="button" onClick={() => onSelect(s.id)} className="text-left font-medium">{s.name}</button>
                  <p className="text-xs text-muted">{s.service_type}</p>
                </td>
                <td className="px-3 py-3"><HealthBadge value={s.health} /></td>
                <td className="px-3 py-3">{live && s.cpu_percent != null ? `${s.cpu_percent.toFixed(0)}%` : '-'}</td>
                <td className="px-3 py-3">{live && s.memory_percent != null ? `${s.memory_percent.toFixed(0)}%` : '-'}</td>
                <td className="px-3 py-3">{live ? pct(s.error_rate, 1) : '-'}</td>
                <td className="px-3 py-3">{live && s.p95_ms != null ? `${s.p95_ms.toFixed(0)} ms` : '-'}</td>
                <td className="whitespace-nowrap px-5 py-3 text-[13px] text-muted">{timeAgo(s.last_sample_at)}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}