import { useState } from 'react'
import { ShieldCheck } from 'lucide-react'
import { api, errorMessage } from '../../lib/api'
import { useToast } from '../../context/ToastContext'
import { INPUT } from '../../lib/ui'
import { formatDateTime } from '../../lib/format'
import Button from '../common/button'
import ConfirmDialog from '../common/ConfirmDialog'
import { Badge } from '../common/Badge'
import { EmptyState } from '../common/States'

const RISK = { low: 'info', medium: 'warn', high: 'crit' }
const PLAN = { draft: 'neutral', awaiting_approval: 'accent', approved: 'info', executing: 'info', completed: 'ok', failed: 'crit', rejected: 'crit', expired: 'warn' }
const EXEC = { succeeded: 'ok', failed: 'crit', timed_out: 'crit', running: 'info', pending: 'neutral' }
const APPR = { pending: 'accent', approved: 'ok', rejected: 'crit', expired: 'warn' }

function Step({ step, canApprove, onDecide }) {
  const a = step.approval
  const e = step.execution
  const live = a && a.status === 'pending' && new Date(a.expires_at) > new Date()
  return (
    <li className="rounded-lg border border-line p-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-xs text-muted">Step {step.index + 1}</span>
        <span className="font-mono text-[13px] font-medium">{step.action}</span>
        <Badge tone={RISK[step.risk] || 'neutral'}>{step.risk} risk</Badge>
        {step.read_only && <Badge>read-only</Badge>}
        {step.requires_approval && <Badge tone="accent">needs approval</Badge>}
      </div>
      <p className="mt-1 text-[13px] text-muted">{step.description}{step.rationale ? ` · ${step.rationale}` : ''}</p>
      {a && (
        <div className="mt-2 flex flex-wrap items-center gap-2 text-[13px]">
          <Badge tone={APPR[a.status] || 'neutral'} dot>approval {a.status}</Badge>
          {a.status === 'pending' && <span className="text-xs text-muted">expires {formatDateTime(a.expires_at)}</span>}
          {live && canApprove && (
            <span className="ml-auto flex gap-2">
              <Button size="sm" variant="secondary" onClick={() => onDecide(a.id, false, step)}>Reject</Button>
              <Button size="sm" onClick={() => onDecide(a.id, true, step)}>Approve</Button>
            </span>
          )}
        </div>
      )}
      {e && (
        <div className="mt-2 text-[13px]">
          <Badge tone={EXEC[e.status] || 'neutral'} dot>{e.status.replace('_', ' ')}</Badge>
          {e.message && <span className="ml-2 text-muted">{e.message}</span>}
          {e.verification && (
            <p className={`mt-1 text-xs ${e.verification.healthy ? 'text-ok' : 'text-crit'}`}>
              {e.verification.healthy
                ? `Recovery verified: healthy after ${e.verification.attempts} health check(s)`
                : `Recovery not confirmed after ${e.verification.attempts} health check(s)`}
            </p>
          )}
        </div>
      )}
    </li>
  )
}

export default function RemediationPanel({ plans, canApprove, onChanged }) {
  const toast = useToast()
  const [dialog, setDialog] = useState(null)  // {approvalId, approve, step}
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)

  if (!plans.length) {
    return <EmptyState icon={ShieldCheck} title="No remediation plan">A plan is created after triage. Every action is validated by the safety layer first.</EmptyState>
  }

  const open = (approvalId, approve, step) => { setReason(''); setDialog({ approvalId, approve, step }) }

  async function decide() {
    setBusy(true)
    try {
      await api.post(`/api/remediation/${dialog.approve ? 'approve' : 'reject'}/${dialog.approvalId}`, { reason: reason.trim() || null })
      toast.success(dialog.approve ? 'Action approved' : 'Action rejected', dialog.step.action)
      setDialog(null)
      onChanged()
    } catch (err) {
      toast.error('Could not record the decision', errorMessage(err))
      onChanged()
      setDialog(null)
    } finally { setBusy(false) }
  }

  return (
    <div className="space-y-5 p-5">
      {plans.map((p) => (
        <div key={p.id}>
          <div className="mb-2 flex flex-wrap items-center gap-2">
            <h3 className="text-sm font-semibold">Plan #{p.id}</h3>
            <Badge tone={PLAN[p.status] || 'neutral'} dot>{p.status.replace('_', ' ')}</Badge>
            <span className="ml-auto text-xs text-muted">{formatDateTime(p.created_at)}</span>
          </div>
          {p.rationale && <p className="mb-2 text-[13px] text-muted">{p.rationale}</p>}
          <ol className="space-y-2">{p.steps.map((s) => <Step key={s.index} step={s} canApprove={canApprove} onDecide={open} />)}</ol>
        </div>
      ))}
      <ConfirmDialog
        open={!!dialog} busy={busy} tone={dialog && !dialog.approve ? 'danger' : 'primary'}
        title={dialog?.approve ? 'Approve this action?' : 'Reject this action?'}
        confirmLabel={dialog?.approve ? 'Approve' : 'Reject'}
        onConfirm={decide} onCancel={() => setDialog(null)}
        message={(
          <div className="space-y-3">
            <p>{dialog?.approve
              ? <>This will run <span className="font-mono">{dialog?.step.action}</span> on the target service. It is disruptive.</>
              : <>The plan will stop and the incident will be escalated to a human.</>}</p>
            <input aria-label="Reason" maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)}
              placeholder="Reason (optional)" className={`${INPUT} w-full`} />
          </div>
        )}
      />
    </div>
  )
}