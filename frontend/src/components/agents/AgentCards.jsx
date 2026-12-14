import { Bot, Wrench, Workflow } from 'lucide-react'
import { Badge } from '../common/Badge'
import { Skeleton } from '../common/Skeleton'
import { timeAgo } from '../../lib/format'

const ICON = { orchestrator: Workflow, triage: Bot, mitigation: Wrench }

export default function AgentCards({ agents }) {
  if (!agents) return <div className="grid gap-4 md:grid-cols-3">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-44" />)}</div>
  return (
    <div className="grid gap-4 md:grid-cols-3">
      {agents.map((a) => {
        const Icon = ICON[a.name] || Bot
        const llmAgent = a.name !== 'orchestrator'
        return (
          <div key={a.name} className="card p-5">
            <div className="flex items-start justify-between gap-2">
              <div className="flex items-center gap-2.5">
                <span className="grid h-8 w-8 place-items-center rounded-lg bg-accent/10 text-accent"><Icon className="h-4 w-4" /></span>
                <h3 className="text-[15px] font-semibold capitalize">{a.name}</h3>
              </div>
              <Badge tone={a.status === 'running' ? 'info' : 'neutral'} dot>{a.status}</Badge>
            </div>
            <p className="mt-2 text-[13px] text-muted">{a.role}</p>
            <dl className="mt-4 grid grid-cols-2 gap-x-4 gap-y-2 text-[13px]">
              <div><dt className="text-xs text-muted">Total runs</dt><dd className="font-semibold">{a.total_runs}</dd></div>
              {llmAgent && <div><dt className="text-xs text-muted">Rule-based runs</dt><dd className="font-semibold">{a.fallback_runs}</dd></div>}
              <div><dt className="text-xs text-muted">Last run</dt><dd className="font-semibold">{a.last_run_at ? timeAgo(a.last_run_at) : 'never'}</dd></div>
              {llmAgent && (
                <div><dt className="text-xs text-muted">Last engine</dt>
                  <dd className="font-semibold">{a.last_run_at ? (a.last_used_fallback ? 'Rule-based' : a.last_model || 'LLM') : '-'}</dd></div>
              )}
              {a.last_latency_ms != null && <div><dt className="text-xs text-muted">Last duration</dt><dd className="font-semibold">{a.last_latency_ms} ms</dd></div>}
            </dl>
          </div>
        )
      })}
    </div>
  )
}