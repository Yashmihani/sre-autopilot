import { Bot } from 'lucide-react'
import { Badge, SeverityBadge } from '../common/Badge'
import { EmptyState } from '../common/States'
import { formatDateTime } from '../../lib/format'

const TONE = { running: 'info', succeeded: 'ok', failed: 'crit' }
const clip = (s, n = 1500) => (s && s.length > n ? `${s.slice(0, n)}...` : s)

function EngineBadge({ ex }) {
  if (ex.agent_name === 'orchestrator') return null
  return ex.used_fallback
    ? <Badge tone="warn" title={ex.output?.fallback_reason || 'Deterministic rule engine'}>Rule-based</Badge>
    : <Badge tone="ok">{ex.model || 'LLM'}</Badge>
}

function Triage({ result }) {
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone="accent">{result.category}</Badge>
        <SeverityBadge value={result.severity} />
        <span className="text-xs text-muted">classification (a hypothesis, not a confirmed cause)</span>
      </div>
      <p className="text-sm">{result.summary}</p>
      <div>
        <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted">Hypotheses (not confirmed)</p>
        <ul className="space-y-3">
          {result.hypotheses.map((h, i) => (
            <li key={i} className="rounded-lg border border-line p-3">
              <p className="text-sm font-medium">{h.cause}</p>
              <div className="mt-2 flex items-center gap-3">
                <div className="h-1.5 w-28 overflow-hidden rounded-full bg-bg-2" aria-hidden="true">
                  <div className="h-full bg-accent" style={{ width: `${Math.round(h.confidence * 100)}%` }} />
                </div>
                <span className="text-xs text-muted">confidence {Math.round(h.confidence * 100)}%</span>
              </div>
              <div className="mt-2 flex flex-wrap gap-1.5">
                <span className="text-xs text-muted">cites</span>
                {h.evidence_ids.length ? h.evidence_ids.map((id) => (
                  <span key={id} className="rounded bg-bg-2 px-1.5 font-mono text-xs">{id}</span>
                )) : <span className="text-xs text-muted">no evidence</span>}
              </div>
            </li>
          ))}
        </ul>
      </div>
      {result.caveats?.length > 0 && (
        <ul className="list-disc space-y-1 pl-5 text-[13px] text-muted">{result.caveats.map((c, i) => <li key={i}>{c}</li>)}</ul>
      )}
      {result.investigation_steps?.length > 0 && (
        <div>
          <p className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted">Recommended investigation steps</p>
          <ul className="list-disc space-y-1 pl-5 text-[13px]">{result.investigation_steps.map((s, i) => <li key={i}>{s}</li>)}</ul>
        </div>
      )}
    </div>
  )
}

function Mitigation({ result }) {
  return (
    <div className="space-y-3">
      <p className="text-sm">{result.summary}</p>
      <p className="text-xs text-muted">A proposal only: the safety layer validates every action before anything runs.</p>
      <ol className="list-decimal space-y-1 pl-5 text-sm">
        {result.actions.map((a, i) => (
          <li key={i}><span className="font-mono text-[13px]">{a.action}</span>{a.rationale && <span className="text-muted"> · {a.rationale}</span>}</li>
        ))}
      </ol>
    </div>
  )
}

function Messages({ messages }) {
  if (!messages.length) return null
  return (
    <details className="mt-4 text-[13px]">
      <summary className="cursor-pointer text-muted hover:text-ink">Messages and tool calls ({messages.length})</summary>
      <ul className="mt-2 space-y-2">
        {messages.map((m) => (
          <li key={m.id} className="rounded-lg bg-bg-2 p-3">
            <p className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted">
              {m.tool_name ? `tool: ${m.tool_name}` : m.role}
            </p>
            {m.content && <pre className="whitespace-pre-wrap break-words font-mono text-xs">{clip(m.content)}</pre>}
            {m.tool_args && <pre className="overflow-x-auto font-mono text-xs">args: {clip(JSON.stringify(m.tool_args))}</pre>}
            {m.tool_result && <pre className="overflow-x-auto whitespace-pre-wrap break-words font-mono text-xs">result: {clip(JSON.stringify(m.tool_result, null, 1), 2000)}</pre>}
          </li>
        ))}
      </ul>
    </details>
  )
}

export default function InvestigationPanel({ executions }) {
  if (!executions.length) {
    return <EmptyState icon={Bot} title="No investigation yet">Agents run automatically when an incident is detected, or when you start one.</EmptyState>
  }
  return (
    <div className="space-y-4 p-5">
      {executions.map((ex) => (
        <div key={ex.id} className="rounded-xl border border-line p-4">
          <div className="mb-3 flex flex-wrap items-center gap-2">
            <h3 className="text-sm font-semibold capitalize">{ex.agent_name} agent</h3>
            <Badge tone={TONE[ex.status] || 'neutral'} dot>{ex.status}</Badge>
            <EngineBadge ex={ex} />
            {ex.latency_ms != null && <span className="text-xs text-muted">{ex.latency_ms} ms</span>}
            <span className="ml-auto text-xs text-muted">{formatDateTime(ex.started_at)}</span>
          </div>
          {ex.error && <p role="alert" className="mb-3 rounded-lg bg-crit/10 px-3 py-2 text-[13px] text-crit">{ex.error}</p>}
          {ex.used_fallback && ex.output?.fallback_reason && ex.agent_name !== 'orchestrator' && (
            <p className="mb-3 text-xs text-muted">Rule engine used. Reason: {ex.output.fallback_reason}</p>
          )}
          {ex.agent_name === 'triage' && ex.output?.result && <Triage result={ex.output.result} />}
          {ex.agent_name === 'mitigation' && ex.output?.result && <Mitigation result={ex.output.result} />}
          {ex.agent_name === 'orchestrator' && ex.output?.outcome && (
            <p className="text-sm">Workflow outcome: <span className="font-medium">{ex.output.outcome.replace(/_/g, ' ')}</span></p>
          )}
          <Messages messages={ex.messages} />
        </div>
      ))}
    </div>
  )
}