import { Wrench } from 'lucide-react'
import { Badge } from '../common/Badge'
import { EmptyState, ErrorState } from '../common/States'
import { Skeleton } from '../common/Skeleton'
import TimelinePanel from '../incidents/TimelinePanel'
import { useApi } from '../../hooks/useApi'
import useLiveRefresh from '../../hooks/useLiveRefresh'
import { formatDateTime } from '../../lib/format'

const clip = (v, n = 1800) => {
  const s = typeof v === 'string' ? v : JSON.stringify(v, null, 1)
  return s.length > n ? `${s.slice(0, n)}...` : s
}

function Code({ children }) {
  return <pre className="max-h-56 overflow-auto whitespace-pre-wrap break-words rounded-lg bg-bg-2 p-3 font-mono text-xs">{children}</pre>
}

export default function ExecutionDetail({ item }) {
  const enabled = !!item
  const execs = useApi(`/api/incidents/${item?.incident_id}/executions`, { enabled })
  const timeline = useApi(`/api/incidents/${item?.incident_id}/timeline`, { enabled })
  useLiveRefresh(() => { execs.refresh(); timeline.refresh() }, {
    types: ['agent.', 'plan.updated'], match: (m) => m.data?.incident_id === item?.incident_id,
  })

  if (!item) return <EmptyState icon={Wrench} title="Select a run">Pick a task on the left to see its input, output, tool calls and the incident timeline.</EmptyState>
  if (execs.error && !execs.data) return <ErrorState message={execs.error} onRetry={execs.reload} />
  if (!execs.data) return <div className="space-y-3 p-5"><Skeleton className="h-6 w-48" /><Skeleton className="h-40 w-full" /></div>

  const ex = execs.data.find((e) => e.id === item.id)
  if (!ex) return <EmptyState title="Run not found">It may have been removed.</EmptyState>
  const tools = ex.messages.filter((m) => m.tool_name)
  const others = ex.messages.filter((m) => !m.tool_name)

  return (
    <div className="space-y-5 p-5">
      <div>
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="text-[15px] font-semibold capitalize">{ex.agent_name}</h3>
          <Badge tone={{ running: 'info', succeeded: 'ok', failed: 'crit' }[ex.status] || 'neutral'} dot>{ex.status}</Badge>
          {ex.agent_name !== 'orchestrator' && (ex.used_fallback ? <Badge tone="warn">Rule-based</Badge> : <Badge tone="ok">{ex.model || 'LLM'}</Badge>)}
        </div>
        <p className="mt-1 text-xs text-muted">
          {item.incident_public_id} · {item.service} · started {formatDateTime(ex.started_at)}
          {ex.latency_ms != null && ` · ${ex.latency_ms} ms`}
        </p>
        {ex.error && <p role="alert" className="mt-2 rounded-lg bg-crit/10 px-3 py-2 text-[13px] text-crit">{ex.error}</p>}
        {ex.used_fallback && ex.output?.fallback_reason && ex.agent_name !== 'orchestrator' && (
          <p className="mt-2 text-xs text-muted">Reason the rule engine was used: {ex.output.fallback_reason}</p>
        )}
      </div>

      <section>
        <h4 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted">Tool calls ({tools.length})</h4>
        {tools.length === 0 ? <p className="text-[13px] text-muted">This run made no tool calls.</p> : (
          <ul className="space-y-3">
            {tools.map((m) => (
              <li key={m.id} className="rounded-lg border border-line p-3">
                <p className="font-mono text-[13px] font-medium">{m.tool_name}</p>
                {m.tool_args && <><p className="mt-2 text-xs text-muted">arguments</p><Code>{clip(m.tool_args)}</Code></>}
                {m.tool_result && <><p className="mt-2 text-xs text-muted">result</p><Code>{clip(m.tool_result, 2500)}</Code></>}
              </li>
            ))}
          </ul>
        )}
      </section>

      {ex.input && (
        <details>
          <summary className="cursor-pointer text-[13px] text-muted hover:text-ink">Input</summary>
          <div className="mt-2"><Code>{clip(ex.input)}</Code></div>
        </details>
      )}
      {ex.output && (
        <details>
          <summary className="cursor-pointer text-[13px] text-muted hover:text-ink">Output</summary>
          <div className="mt-2"><Code>{clip(ex.output, 4000)}</Code></div>
        </details>
      )}
      {others.length > 0 && (
        <details>
          <summary className="cursor-pointer text-[13px] text-muted hover:text-ink">Messages ({others.length})</summary>
          <ul className="mt-2 space-y-2">
            {others.map((m) => (
              <li key={m.id}><p className="text-xs font-semibold uppercase tracking-wide text-muted">{m.role}</p><Code>{clip(m.content || '')}</Code></li>
            ))}
          </ul>
        </details>
      )}

      <section>
        <h4 className="text-xs font-semibold uppercase tracking-wide text-muted">Investigation timeline: {item.incident_public_id}</h4>
        <div className="-mx-5">
          {timeline.error && !timeline.data ? <ErrorState message={timeline.error} onRetry={timeline.reload} /> : <TimelinePanel entries={timeline.data || []} />}
        </div>
      </section>
    </div>
  )
}