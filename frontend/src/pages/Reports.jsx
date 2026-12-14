import { useEffect, useMemo, useState } from 'react'
import { FileText, Search } from 'lucide-react'
import { Card, CardHeader, PageHeader } from '../components/common/Card'
import { Badge } from '../components/common/Badge'
import { EmptyState, ErrorState } from '../components/common/States'
import { Skeleton } from '../components/common/Skeleton'
import ReportView, { OUTCOME } from '../components/reports/ReportView'
import { useToast } from '../context/ToastContext'
import { useApi } from '../hooks/useApi'
import useLiveRefresh from '../hooks/useLiveRefresh'
import { downloadFile, errorMessage } from '../lib/api'
import { timeAgo } from '../lib/format'
import { INPUT } from '../lib/ui'

export default function Reports() {
  const toast = useToast()
  const [q, setQ] = useState('')
  const [debounced, setDebounced] = useState('')
  const [status, setStatus] = useState('')
  const [selectedId, setSelectedId] = useState(null)

  useEffect(() => { const t = setTimeout(() => setDebounced(q.trim()), 300); return () => clearTimeout(t) }, [q])

  const params = useMemo(() => ({ q: debounced || undefined, status: status || undefined, limit: 100 }), [debounced, status])
  const list = useApi('/api/reports', { params })
  const items = list.data || []
  useLiveRefresh(list.refresh, { types: ['report.generated'] })

  useEffect(() => {
    if (!items.length) return
    if (selectedId == null || !items.some((r) => r.id === selectedId)) setSelectedId(items[0].id)
  }, [items, selectedId])

  const detail = useApi(`/api/reports/${selectedId}`, { enabled: selectedId != null })
  const download = (fmt) => downloadFile(`/api/reports/${selectedId}/download`, { format: fmt }, `report.${fmt}`)
    .catch((err) => toast.error('Download failed', errorMessage(err)))

  return (
    <div>
      <PageHeader title="RCA Reports" subtitle="Root cause analysis for every resolved or escalated incident" />
      <div className="grid gap-4 lg:grid-cols-5">
        <Card className="lg:col-span-2">
          <CardHeader title="Reports" subtitle="Newest first" />
          <div className="flex flex-wrap gap-3 border-b border-line p-4">
            <div className="relative min-w-[10rem] flex-1">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted" />
              <input aria-label="Search reports" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search by title or ID" className={`${INPUT} w-full pl-9`} />
            </div>
            <select aria-label="Filter by status" value={status} onChange={(e) => setStatus(e.target.value)} className={INPUT}>
              <option value="">All</option><option value="resolved">Resolved</option><option value="escalated">Escalated</option>
            </select>
          </div>
          {list.loading && !list.data ? <div className="space-y-3 p-5">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-12 w-full" />)}</div>
            : list.error && !list.data ? <ErrorState message={list.error} onRetry={list.reload} />
            : items.length === 0 ? <EmptyState icon={FileText} title="No reports">Reports are generated automatically once an incident is resolved or escalated.</EmptyState>
            : (
              <ul className="max-h-[44rem] divide-y divide-line overflow-y-auto">
                {items.map((r) => {
                  const [tone, label] = OUTCOME[r.outcome] || ['neutral', r.outcome || '-']
                  return (
                    <li key={r.id}>
                      <button type="button" onClick={() => setSelectedId(r.id)} aria-current={r.id === selectedId}
                        className={`w-full px-5 py-3 text-left transition-colors hover:bg-bg-2 ${r.id === selectedId ? 'bg-accent/5' : ''}`}>
                        <div className="flex items-center gap-2">
                          <span className="font-mono text-[13px] text-accent">{r.incident_public_id}</span>
                          <Badge tone={tone} dot>{label}</Badge>
                          <span className="ml-auto text-xs text-muted">{timeAgo(r.generated_at)}</span>
                        </div>
                        <p className="mt-1 truncate text-sm">{r.title}</p>
                      </button>
                    </li>
                  )
                })}
              </ul>
            )}
        </Card>
        <Card className="lg:col-span-3">
          {selectedId == null ? <EmptyState icon={FileText} title="Select a report" />
            : detail.error && !detail.data ? <ErrorState message={detail.error} onRetry={detail.reload} />
            : !detail.data ? <div className="space-y-3 p-5"><Skeleton className="h-8 w-64" /><Skeleton className="h-40 w-full" /></div>
            : <ReportView report={detail.data} onDownload={download} />}
        </Card>
      </div>
    </div>
  )
}