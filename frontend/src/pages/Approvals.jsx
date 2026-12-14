import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { ShieldCheck } from 'lucide-react'
import { Card, CardHeader, PageHeader } from '../components/common/Card'
import { Badge } from '../components/common/Badge'
import Button from '../components/common/button'
import ConfirmDialog from '../components/common/ConfirmDialog'
import { EmptyState, ErrorState } from '../components/common/States'
import { Skeleton } from '../components/common/Skeleton'
import { useAuth } from '../context/AuthContext'
import { useToast } from '../context/ToastContext'
import { useApi } from '../hooks/useApi'
import useLiveRefresh from '../hooks/useLiveRefresh'
import { api, errorMessage } from '../lib/api'
import { formatDateTime } from '../lib/format'
import { INPUT } from '../lib/ui'

const RISK = { low: 'info', medium: 'warn', high: 'crit' }
const STATUS = { approved: 'ok', rejected: 'crit', expired: 'warn', pending: 'accent' }

function expiresIn(iso, now) {
  const s = (new Date(iso).getTime() - now) / 1000
  if (s <= 0) return 'expired'
  return s < 60 ? `${Math.round(s)} s` : `${Math.floor(s / 60)} min`
}

export default function Approvals() {
  const { can } = useAuth()
  const toast = useToast()
  const canDecide = can('approve:remediation')
  const pending = useApi('/api/remediation/approvals', { params: { status: 'pending' }, interval: 20000 })
  const history = useApi('/api/remediation/approvals', { params: { status: 'history', limit: 100 }, interval: 60000 })
  const [now, setNow] = useState(Date.now())
  const [dialog, setDialog] = useState(null)
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => { const t = setInterval(() => setNow(Date.now()), 15000); return () => clearInterval(t) }, [])
  const reloadAll = () => { pending.refresh(); history.refresh() }
  useLiveRefresh(reloadAll, { types: ['approval.', 'plan.updated'] })

  async function decide() {
    setBusy(true)
    try {
      await api.post(`/api/remediation/${dialog.approve ? 'approve' : 'reject'}/${dialog.item.id}`, { reason: reason.trim() || null })
      toast.success(dialog.approve ? 'Action approved' : 'Action rejected', dialog.item.action)
    } catch (err) {
      toast.error('Could not record the decision', errorMessage(err))
    } finally {
      setBusy(false)
      setDialog(null)
      reloadAll()
    }
  }
  const open = (item, approve) => { setReason(''); setDialog({ item, approve }) }

  const rows = pending.data || []
  const past = history.data || []

  return (
    <div>
      <PageHeader title="Approval Centre" subtitle="Disruptive recovery actions wait here for a human decision" />

      <Card>
        <CardHeader title="Pending approvals" subtitle={rows.length ? `${rows.length} waiting` : undefined} />
        {pending.loading && !pending.data ? <div className="space-y-3 p-5">{[0, 1].map((i) => <Skeleton key={i} className="h-24 w-full" />)}</div>
          : pending.error && !pending.data ? <ErrorState message={pending.error} onRetry={pending.reload} />
          : rows.length === 0 ? <EmptyState icon={ShieldCheck} title="Nothing waiting">Actions that need approval appear here as soon as a plan reaches them.</EmptyState>
          : (
            <ul className="divide-y divide-line">
              {rows.map((a) => (
                <li key={a.id} className="flex flex-wrap items-start justify-between gap-4 p-5">
                  <div className="min-w-0 max-w-2xl">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono text-sm font-semibold">{a.action}</span>
                      <Badge tone={RISK[a.risk_level] || 'neutral'}>{a.risk_level} risk</Badge>
                      <span className="text-xs text-muted">expires in {expiresIn(a.expires_at, now)}</span>
                    </div>
                    <p className="mt-1 text-sm">{a.description}</p>
                    <p className="mt-1 text-[13px] text-muted">
                      Target <span className="font-medium text-ink">{a.service}</span> ·{' '}
                      <Link to={`/incidents/${a.incident_public_id ?? a.incident_id}`} className="text-accent hover:underline">{a.incident_public_id}</Link>
                      {' '}· {a.incident_title}
                    </p>
                    {a.rationale && <p className="mt-1 text-[13px] text-muted">Proposed because: {a.rationale}</p>}
                    <p className="mt-1 text-xs text-muted">Requested {formatDateTime(a.requested_at)}. The safety layer re-validates this action again just before it runs.</p>
                  </div>
                  {canDecide ? (
                    <div className="flex gap-2">
                      <Button variant="secondary" onClick={() => open(a, false)}>Reject</Button>
                      <Button onClick={() => open(a, true)}>Approve</Button>
                    </div>
                  ) : <span className="text-xs text-muted">Your role cannot decide approvals</span>}
                </li>
              ))}
            </ul>
          )}
      </Card>

      <Card className="mt-4">
        <CardHeader title="Approval history" />
        {history.loading && !history.data ? <div className="space-y-3 p-5">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-10 w-full" />)}</div>
          : history.error && !history.data ? <ErrorState message={history.error} onRetry={history.reload} />
          : past.length === 0 ? <EmptyState title="No decisions yet" />
          : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead><tr className="border-b border-line text-xs uppercase tracking-wide text-muted">
                  <th className="px-5 py-2.5 font-medium">Action</th><th className="px-3 py-2.5 font-medium">Incident</th>
                  <th className="px-3 py-2.5 font-medium">Risk</th><th className="px-3 py-2.5 font-medium">Decision</th>
                  <th className="px-3 py-2.5 font-medium">By</th><th className="px-3 py-2.5 font-medium">Reason</th>
                  <th className="px-5 py-2.5 font-medium">When</th>
                </tr></thead>
                <tbody className="divide-y divide-line">
                  {past.map((a) => (
                    <tr key={a.id}>
                      <td className="px-5 py-3 font-mono text-[13px]">{a.action}</td>
                      <td className="px-3 py-3"><Link to={`/incidents/${a.incident_public_id ?? a.incident_id}`} className="text-accent hover:underline">{a.incident_public_id}</Link></td>
                      <td className="px-3 py-3"><Badge tone={RISK[a.risk_level] || 'neutral'}>{a.risk_level}</Badge></td>
                      <td className="px-3 py-3"><Badge tone={STATUS[a.status] || 'neutral'} dot>{a.status}</Badge></td>
                      <td className="px-3 py-3">{a.decided_by || '-'}</td>
                      <td className="max-w-[14rem] truncate px-3 py-3 text-[13px] text-muted" title={a.reason || ''}>{a.reason || '-'}</td>
                      <td className="whitespace-nowrap px-5 py-3 text-[13px] text-muted">{formatDateTime(a.decided_at || a.expires_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
      </Card>

      <ConfirmDialog
        open={!!dialog} busy={busy} tone={dialog && !dialog.approve ? 'danger' : 'primary'}
        title={dialog?.approve ? 'Approve this action?' : 'Reject this action?'}
        confirmLabel={dialog?.approve ? 'Approve' : 'Reject'} onConfirm={decide} onCancel={() => setDialog(null)}
        message={(
          <div className="space-y-3">
            <p>{dialog?.approve
              ? <><span className="font-mono">{dialog?.item.action}</span> will run on <span className="font-medium">{dialog?.item.service}</span>. It is disruptive.</>
              : 'The plan stops and the incident is escalated to a human.'}</p>
            <input aria-label="Reason" maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Reason (optional)" className={`${INPUT} w-full`} />
          </div>
        )}
      />
    </div>
  )
}