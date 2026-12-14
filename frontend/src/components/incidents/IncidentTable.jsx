import { Link, useNavigate } from 'react-router-dom'
import { SeverityBadge, StatusBadge } from '../common/Badge'
import { formatDateTime, timeAgo } from '../../lib/format'

export default function IncidentTable({ items, compact = false }) {
  const navigate = useNavigate()
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-sm">
        <thead>
          <tr className="border-b border-line text-xs uppercase tracking-wide text-muted">
            <th className="px-5 py-2.5 font-medium">ID</th>
            <th className="px-3 py-2.5 font-medium">Incident</th>
            <th className="px-3 py-2.5 font-medium">Severity</th>
            <th className="px-3 py-2.5 font-medium">Status</th>
            {!compact && <th className="hidden px-3 py-2.5 font-medium md:table-cell">Category</th>}
            <th className="px-5 py-2.5 font-medium">Detected</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-line">
          {items.map((i) => {
            const to = `/incidents/${i.public_id ?? i.id}`
            return (
              <tr key={i.id} onClick={() => navigate(to)} className="cursor-pointer transition-colors hover:bg-bg-2">
                <td className="whitespace-nowrap px-5 py-3 font-mono text-[13px]">
                  <Link to={to} onClick={(e) => e.stopPropagation()} className="text-accent hover:underline">{i.public_id}</Link>
                </td>
                <td className="max-w-[22rem] px-3 py-3">
                  <p className="truncate font-medium">{i.title}</p>
                  <p className="text-xs text-muted">{i.service.name} · {i.source}</p>
                </td>
                <td className="px-3 py-3"><SeverityBadge value={i.severity} /></td>
                <td className="px-3 py-3"><StatusBadge value={i.status} /></td>
                {!compact && <td className="hidden px-3 py-3 font-mono text-xs text-muted md:table-cell">{i.category || '-'}</td>}
                <td className="whitespace-nowrap px-5 py-3 text-[13px] text-muted" title={formatDateTime(i.detected_at)}>{timeAgo(i.detected_at)}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}