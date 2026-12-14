import { Link } from 'react-router-dom'
import { Badge } from '../common/Badge'
import { EmptyState } from '../common/States'
import { Bot } from 'lucide-react'
import { timeAgo } from '../../lib/format'

const TONE = { running: 'info', succeeded: 'ok', failed: 'crit' }

export default function AgentActivity({ items }) {
  if (!items.length) {
    return <EmptyState icon={Bot} title="No agent activity yet">Agents run when an incident is detected or investigated.</EmptyState>
  }
  return (
    <ul className="divide-y divide-line">
      {items.map((a) => (
        <li key={a.id} className="px-5 py-3">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-sm font-medium capitalize">{a.agent}</span>
            <Badge tone={TONE[a.status] || 'neutral'} dot>{a.status}</Badge>
            {a.agent !== 'orchestrator' && (a.used_fallback
              ? <Badge tone="warn" title="Produced by the deterministic rule engine">Rule-based</Badge>
              : <Badge tone="ok" title="Produced by the LLM">{a.model || 'LLM'}</Badge>)}
            <span className="ml-auto text-xs text-muted">{timeAgo(a.started_at)}</span>
          </div>
          <p className="mt-1 truncate text-[13px] text-muted">
            <Link to={`/incidents/${a.incident_public_id ?? a.incident_id}`} className="text-accent hover:underline">
              {a.incident_public_id}
            </Link>{' '}
            · {a.service}{a.summary ? ` · ${a.summary}` : ''}
          </p>
        </li>
      ))}
    </ul>
  )
}