import { Badge } from '../common/Badge'
import { Skeleton } from '../common/Skeleton'

function Row({ label, children }) {
  return <div className="flex items-center justify-between gap-3 py-2"><dt className="text-[13px] text-muted">{label}</dt><dd className="text-sm font-medium">{children}</dd></div>
}

export default function ModelStatus({ status }) {
  if (!status) return <div className="p-5"><Skeleton className="h-28 w-full" /></div>
  return (
    <div className="p-5">
      <dl className="divide-y divide-line">
        <Row label="Engine">
          {status.fallback_active
            ? <Badge tone="warn">Deterministic rule engine</Badge>
            : <Badge tone="ok" dot>LLM</Badge>}
        </Row>
        <Row label="Provider">{status.provider}</Row>
        {status.llm_enabled && <Row label="Model">{status.model || '-'}</Row>}
        {status.llm_enabled && (
          <Row label="Ollama">
            {status.reachable ? <Badge tone="ok" dot>reachable</Badge> : <Badge tone="crit" dot>unreachable</Badge>}
          </Row>
        )}
        {status.llm_enabled && status.reachable && (
          <Row label="Model installed">{status.model_installed ? 'yes' : <Badge tone="crit">not installed</Badge>}</Row>
        )}
        <Row label="Circuit breaker">{status.breaker_open ? <Badge tone="crit" dot>open (using fallback)</Badge> : <Badge tone="ok" dot>closed</Badge>}</Row>
      </dl>
      <p className="mt-3 text-xs text-muted">
        {status.fallback_active
          ? 'Investigations currently use fixed rules that recognise known log signatures. Results are labelled "rule-based" everywhere.'
          : 'Model output is validated against real evidence; anything ungrounded or invalid falls back to the rule engine.'}
      </p>
    </div>
  )
}