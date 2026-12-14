import { useMemo, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { ArrowLeft, Download } from 'lucide-react'
import { api, downloadFile, errorMessage } from '../lib/api'
import { useAuth } from '../context/AuthContext'
import { useToast } from '../context/ToastContext'
import { useApi } from '../hooks/useApi'
import useLiveRefresh from '../hooks/useLiveRefresh'
import { formatDateTime } from '../lib/format'
import Button from '../components/common/button'
import ConfirmDialog from '../components/common/ConfirmDialog'
import Tabs from '../components/common/Tabs'
import { Card } from '../components/common/Card'
import { SeverityBadge, StatusBadge } from '../components/common/Badge'
import { ErrorState } from '../components/common/States'
import { Skeleton } from '../components/common/Skeleton'
import LogViewer from '../components/incidents/LogViewer'
import InvestigationPanel from '../components/incidents/InvestigationPanel'
import RemediationPanel from '../components/incidents/RemediationPanel'
import TimelinePanel from '../components/incidents/TimelinePanel'

const TERMINAL = ['resolved', 'escalated']

export default function IncidentDetail() {
  const { id } = useParams()
  const ident = encodeURIComponent(id)
  const { can } = useAuth()
  const toast = useToast()
  const [tab, setTab] = useState('evidence')
  const [confirmResolve, setConfirmResolve] = useState(false)
  const [busy, setBusy] = useState('')

  const incident = useApi(`/api/incidents/${ident}`)
  const logs = useApi(`/api/incidents/${ident}/logs`)
  const execs = useApi(`/api/incidents/${ident}/executions`)
  const plans = useApi(`/api/remediation/plans/${ident}`)
  const timeline = useApi(`/api/incidents/${ident}/timeline`)
  const inc = incident.data
  const report = useApi(`/api/reports/by-incident/${ident}`, { enabled: !!inc && TERMINAL.includes(inc.status) })

  const refreshAll = () => [incident, logs, execs, plans, timeline, report].forEach((r) => r.refresh())
  useLiveRefresh(refreshAll, {
    types: ['incident.updated', 'agent.status', 'agent.message', 'plan.', 'approval.', 'report.generated'],
    match: (m) => !inc || [m.data?.incident_id, m.data?.id].includes(inc.id),
  })

  const cited = useMemo(() => {
    const s = new Set()
    ;(execs.data || []).filter((e) => e.agent_name === 'triage').forEach((e) =>
      (e.output?.result?.hypotheses || []).forEach((h) => h.evidence_ids.forEach((x) => s.add(x))))
    return s
  }, [execs.data])

  if (incident.error && !inc) {
    return (
      <div>
        <Link to="/incidents" className="mb-4 inline-flex items-center gap-1.5 text-sm text-muted hover:text-ink"><ArrowLeft className="h-4 w-4" /> Incidents</Link>
        <Card><ErrorState message={incident.error} onRetry={incident.reload} /></Card>
      </div>
    )
  }
  if (!inc) return <div className="space-y-4"><Skeleton className="h-8 w-64" /><Skeleton className="h-32 w-full" /><Skeleton className="h-64 w-full" /></div>

  const planList = plans.data || []
  const pendingCount = planList.flatMap((p) => p.steps).filter((s) => s.approval?.status === 'pending').length
  const canReport = !!report.data

  async function act(key, fn, okTitle, okMessage) {
    setBusy(key)
    try {
      await fn()
      toast.success(okTitle, okMessage)
      refreshAll()
    } catch (err) {
      toast.error('Action failed', errorMessage(err))
    } finally { setBusy('') }
  }

  const investigate = () => act('inv', () => api.post(`/api/ai/investigate/${ident}`), 'Investigation started', 'Follow progress on the AI investigation tab.')
  const replan = () => act('plan', () => api.post(`/api/remediation/plan/${ident}`), 'New plan requested', 'Generated from the stored triage report.')
  const resolve = async () => {
    await act('res', () => api.patch(`/api/incidents/${inc.id}`, { status: 'resolved' }), 'Incident resolved', inc.public_id)
    setConfirmResolve(false)
  }
  const download = (fmt) => downloadFile(`/api/reports/${report.data.id}/download`, { format: fmt }, `RCA-${inc.public_id}.${fmt}`)
    .catch((err) => toast.error('Download failed', errorMessage(err)))

  const meta = [
    ['Service', inc.service.name],
    ['Monitor category (rule-based hint)', inc.category || '-'],
    ['Source', inc.source],
    ['Detected', formatDateTime(inc.detected_at)],
    ['Resolved', inc.resolved_at ? formatDateTime(inc.resolved_at) : 'Not resolved'],
  ]

  return (
    <div>
      <Link to="/incidents" className="mb-4 inline-flex items-center gap-1.5 text-sm text-muted hover:text-ink"><ArrowLeft className="h-4 w-4" /> Incidents</Link>

      <Card className="p-5">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0">
            <p className="font-mono text-[13px] text-muted">{inc.public_id}</p>
            <h1 className="mt-0.5 text-xl font-semibold tracking-tight">{inc.title}</h1>
            <div className="mt-2 flex flex-wrap items-center gap-2"><SeverityBadge value={inc.severity} /><StatusBadge value={inc.status} /></div>
          </div>
          <div className="flex flex-wrap gap-2">
            {can('run:investigation') && ['open', 'escalated'].includes(inc.status) && (
              <Button onClick={investigate} loading={busy === 'inv'}>Investigate</Button>
            )}
            {can('run:investigation') && inc.status === 'escalated' && (
              <Button variant="secondary" onClick={replan} loading={busy === 'plan'}>Re-plan</Button>
            )}
            {can('write:incidents') && inc.status !== 'resolved' && (
              <Button variant="secondary" onClick={() => setConfirmResolve(true)}>Mark resolved</Button>
            )}
            {canReport && (
              <>
                <Button variant="secondary" onClick={() => download('pdf')}><Download className="h-4 w-4" /> PDF</Button>
                <Button variant="ghost" onClick={() => download('md')}>Markdown</Button>
              </>
            )}
          </div>
        </div>
        {inc.description && <p className="mt-4 text-sm text-muted">{inc.description}</p>}
        <dl className="mt-4 grid gap-x-6 gap-y-3 border-t border-line pt-4 sm:grid-cols-2 lg:grid-cols-5">
          {meta.map(([k, v]) => (
            <div key={k}><dt className="text-xs text-muted">{k}</dt><dd className="mt-0.5 break-words text-sm font-medium">{v}</dd></div>
          ))}
        </dl>
      </Card>

      <Card className="mt-4">
        <div className="px-3">
          <Tabs value={tab} onChange={setTab} tabs={[
            { id: 'evidence', label: 'Evidence', count: logs.data?.length },
            { id: 'investigation', label: 'AI investigation', count: execs.data?.length },
            { id: 'remediation', label: 'Remediation', count: pendingCount || undefined },
            { id: 'timeline', label: 'Timeline' },
          ]} />
        </div>
        {tab === 'evidence' && (logs.error && !logs.data ? <ErrorState message={logs.error} onRetry={logs.reload} /> : <LogViewer logs={logs.data || []} cited={cited} />)}
        {tab === 'investigation' && (execs.error && !execs.data ? <ErrorState message={execs.error} onRetry={execs.reload} /> : <InvestigationPanel executions={execs.data || []} />)}
        {tab === 'remediation' && (plans.error && !plans.data ? <ErrorState message={plans.error} onRetry={plans.reload} />
          : <RemediationPanel plans={planList} canApprove={can('approve:remediation')} onChanged={refreshAll} />)}
        {tab === 'timeline' && (timeline.error && !timeline.data ? <ErrorState message={timeline.error} onRetry={timeline.reload} /> : <TimelinePanel entries={timeline.data || []} />)}
      </Card>

      <ConfirmDialog
        open={confirmResolve} busy={busy === 'res'} title="Mark this incident as resolved?" confirmLabel="Mark resolved"
        message="Use this when you have confirmed recovery yourself. The RCA report will show it as resolved manually, not by automated remediation."
        onConfirm={resolve} onCancel={() => setConfirmResolve(false)}
      />
    </div>
  )
}