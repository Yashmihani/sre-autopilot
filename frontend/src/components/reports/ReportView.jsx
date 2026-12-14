import { Download } from 'lucide-react'
import { Badge } from '../common/Badge'
import Button from '../common/button'
import { formatDateTime, duration } from '../../lib/format'

export const OUTCOME = {
  auto_remediated: ['ok', 'Automated remediation'],
  manual: ['neutral', 'Resolved manually'],
  escalated: ['crit', 'Escalated'],
}

const LEVEL = { FATAL: 'text-crit', ERROR: 'text-crit', WARN: 'text-warn' }

function Section({ title, note, tone, children }) {
  return (
    <section>
      <h3 className="text-[15px] font-semibold">{title}</h3>
      {note && (
        <p className={`mt-1.5 rounded-lg px-3 py-2 text-[13px] ${tone === 'warn' ? 'bg-warn/10 text-warn' : 'text-muted'}`}>{note}</p>
      )}
      <div className="mt-3">{children}</div>
    </section>
  )
}

function verification(r) {
  if (r.verified_healthy === true) return `health verified after ${r.verification_attempts} check(s)`
  if (r.verified_healthy === false) return `health NOT confirmed after ${r.verification_attempts} check(s)`
  return 'no verification (read-only or not required)'
}

export default function ReportView({ report, onDownload }) {
  const d = report.data
  const [tone, label] = OUTCOME[d.outcome.kind] || ['neutral', d.outcome.kind]
  const inv = d.investigation

  return (
    <div className="space-y-7 p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="font-mono text-[13px] text-muted">{d.incident.public_id}</p>
          <h2 className="text-lg font-semibold tracking-tight">{d.incident.title}</h2>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <Badge tone={tone} dot>{label}</Badge>
            <Badge>{d.incident.service}</Badge>
            <Badge>{inv.engine === 'llm' ? `LLM ${inv.model ?? ''}` : inv.engine === 'rule_based' ? 'Rule-based investigation' : 'No investigation'}</Badge>
          </div>
        </div>
        <div className="flex gap-2">
          <Button variant="secondary" size="sm" onClick={() => onDownload('pdf')}><Download className="h-4 w-4" /> PDF</Button>
          <Button variant="ghost" size="sm" onClick={() => onDownload('md')}>Markdown</Button>
        </div>
      </div>

      <div className="rounded-lg bg-bg-2 p-4 text-sm">
        <p className="font-medium">{d.outcome.text}</p>
        <p className="mt-2 text-muted">{d.summary}</p>
        <p className="mt-2 text-xs text-muted">
          Detected {formatDateTime(d.incident.detected_at)} · detection to resolution {duration(d.outcome.time_to_resolve_seconds)} · report generated {formatDateTime(d.generated_at)}
        </p>
      </div>

      <Section title="Confirmed evidence" note="Observed by the platform: metrics, log lines and recorded actions.">
        <ul className="divide-y divide-line rounded-lg border border-line">
          {d.evidence.map((e) => (
            <li key={e.id} className="flex gap-3 px-3 py-2 text-[13px]">
              <span className="w-8 shrink-0 font-mono text-muted">{e.id}</span>
              <span className={`w-14 shrink-0 font-mono text-xs ${LEVEL[e.level] || 'text-muted'}`}>{e.level || e.kind}</span>
              <span className="min-w-0 break-words">
                {e.text}{e.occurrences > 1 && <span className="ml-2 text-xs text-muted">x{e.occurrences}</span>}
              </span>
            </li>
          ))}
        </ul>
      </Section>

      <Section title="Hypotheses (not confirmed)" tone="warn" note="Inferences drawn from the evidence above. They are not established facts.">
        {d.hypotheses.length === 0 ? <p className="text-sm text-muted">No automated investigation was recorded.</p> : (
          <ul className="space-y-3">
            {d.hypotheses.map((h, i) => (
              <li key={i} className="rounded-lg border border-line p-3">
                <p className="text-sm font-medium">{h.cause}</p>
                <p className="mt-1 text-xs text-muted">
                  confidence {Math.round(h.confidence * 100)}% · {h.source} · cites {h.evidence_ids.join(', ') || 'no evidence'}
                </p>
                {h.corroboration && <p className="mt-2 text-[13px]">{h.corroboration}</p>}
              </li>
            ))}
          </ul>
        )}
        {inv.caveats.length > 0 && <ul className="mt-3 list-disc space-y-1 pl-5 text-[13px] text-muted">{inv.caveats.map((c, i) => <li key={i}>{c}</li>)}</ul>}
      </Section>

      <Section title="Recovery actions">
        {d.recovery.length === 0 ? <p className="text-sm text-muted">No recovery actions were executed.</p> : (
          <div className="overflow-x-auto rounded-lg border border-line">
            <table className="w-full text-left text-[13px]">
              <thead><tr className="border-b border-line text-xs uppercase tracking-wide text-muted">
                <th className="px-3 py-2 font-medium">Action</th><th className="px-3 py-2 font-medium">Status</th>
                <th className="px-3 py-2 font-medium">Approval</th><th className="px-3 py-2 font-medium">Verification</th>
              </tr></thead>
              <tbody className="divide-y divide-line">
                {d.recovery.map((r, i) => (
                  <tr key={i}>
                    <td className="px-3 py-2 font-mono">{r.action}</td>
                    <td className="px-3 py-2">{r.status}</td>
                    <td className="px-3 py-2">{r.approval ? `${r.approval.status}${r.approval.decided_by ? ` by ${r.approval.decided_by}` : ''}` : 'not required'}</td>
                    <td className="px-3 py-2">{verification(r)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Section>

      <Section title="Timeline">
        <ol className="space-y-1.5 text-[13px]">
          {d.timeline.map((t, i) => (
            <li key={i} className="flex gap-3"><span className="w-40 shrink-0 text-muted">{formatDateTime(t.ts)}</span><span>{t.title}</span></li>
          ))}
        </ol>
      </Section>

      <Section title="Prevention recommendations" note="General guidance for this class of failure. It is not derived from this incident's logs and does not confirm a root cause.">
        <ul className="list-disc space-y-1 pl-5 text-sm">{d.prevention.map((p, i) => <li key={i}>{p}</li>)}</ul>
      </Section>
    </div>
  )
}