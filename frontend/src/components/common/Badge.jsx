const TONES = {
  neutral: 'border-line bg-bg-2 text-muted',
  ok: 'border-ok/25 bg-ok/10 text-ok',
  warn: 'border-warn/25 bg-warn/10 text-warn',
  crit: 'border-crit/25 bg-crit/10 text-crit',
  critSolid: 'border-crit bg-crit text-white dark:text-bg',
  info: 'border-info/25 bg-info/10 text-info',
  accent: 'border-accent/25 bg-accent/10 text-accent',
}

export function Badge({ tone = 'neutral', dot = false, title, className = '', children }) {
  return (
    <span
      title={title}
      className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-full border px-2 py-0.5 text-xs font-medium ${TONES[tone]} ${className}`}
    >
      {dot && <span className="h-1.5 w-1.5 rounded-full bg-current" />}
      {children}
    </span>
  )
}

const SEVERITY = { low: 'info', medium: 'warn', high: 'crit', critical: 'critSolid' }
const STATUS = {
  open: 'warn', investigating: 'info', awaiting_approval: 'accent', remediating: 'info',
  verifying: 'info', resolved: 'ok', escalated: 'crit',
}
const HEALTH = { healthy: 'ok', degraded: 'warn', unhealthy: 'crit', unknown: 'neutral' }

export const SeverityBadge = ({ value }) => <Badge tone={SEVERITY[value] || 'neutral'}>{value}</Badge>
export const StatusBadge = ({ value }) => (
  <Badge tone={STATUS[value] || 'neutral'} dot>{String(value).replace(/_/g, ' ')}</Badge>
)
export const HealthBadge = ({ value }) => <Badge tone={HEALTH[value] || 'neutral'} dot>{value}</Badge>