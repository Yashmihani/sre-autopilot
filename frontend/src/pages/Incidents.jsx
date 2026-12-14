import { useEffect, useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Search, SearchX } from 'lucide-react'
import { Card, PageHeader } from '../components/common/Card'
import { EmptyState, ErrorState } from '../components/common/States'
import { Skeleton } from '../components/common/Skeleton'
import Pagination from '../components/common/Pagination'
import Button from '../components/common/button'
import IncidentTable from '../components/incidents/IncidentTable'
import { INPUT, SEVERITIES, STATUSES } from '../lib/ui'
import { useApi } from '../hooks/useApi'
import useLiveRefresh from '../hooks/useLiveRefresh'

const LIMIT = 20

export default function Incidents() {
  const [params, setParams] = useSearchParams()
  const status = params.get('status') || ''
  const severity = params.get('severity') || ''
  const q = params.get('q') || ''
  const offset = Math.max(0, Number(params.get('offset')) || 0)
  const [text, setText] = useState(q)

  const setFilter = (key, value) => {
    const next = new URLSearchParams(params)
    if (value) next.set(key, value); else next.delete(key)
    if (key !== 'offset') next.delete('offset')
    setParams(next, { replace: true })
  }

  useEffect(() => { setText(q) }, [q])
  useEffect(() => {
    if (text === q) return undefined
    const t = setTimeout(() => setFilter('q', text.trim()), 350)
    return () => clearTimeout(t)
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [text])

  const query = useMemo(
    () => ({ status: status || undefined, severity: severity || undefined, q: q || undefined, limit: LIMIT, offset }),
    [status, severity, q, offset],
  )
  const { data, error, loading, reload, refresh } = useApi('/api/incidents', { params: query })
  useLiveRefresh(refresh, { types: ['incident.created', 'incident.updated'] })

  const filtered = !!(status || severity || q)
  const clear = () => { setText(''); setParams({}, { replace: true }) }

  return (
    <div>
      <PageHeader title="Incidents" subtitle="Every detected incident, with status and severity" />
      <Card>
        <div className="flex flex-wrap items-center gap-3 border-b border-line p-4">
          <div className="relative min-w-[14rem] flex-1">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted" />
            <input aria-label="Search incidents" value={text} onChange={(e) => setText(e.target.value)}
              placeholder="Search by title, ID or category" className={`${INPUT} w-full pl-9`} />
          </div>
          <select aria-label="Filter by status" value={status} onChange={(e) => setFilter('status', e.target.value)} className={INPUT}>
            <option value="">All statuses</option>
            {STATUSES.map((s) => <option key={s} value={s}>{s.replace(/_/g, ' ')}</option>)}
          </select>
          <select aria-label="Filter by severity" value={severity} onChange={(e) => setFilter('severity', e.target.value)} className={INPUT}>
            <option value="">All severities</option>
            {SEVERITIES.map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
          {filtered && <Button variant="ghost" size="sm" onClick={clear}>Clear filters</Button>}
        </div>

        {loading && !data ? (
          <div className="space-y-3 p-5">{[0, 1, 2, 3, 4].map((i) => <Skeleton key={i} className="h-10 w-full" />)}</div>
        ) : error && !data ? (
          <ErrorState message={error} onRetry={reload} />
        ) : data.items.length === 0 ? (
          filtered
            ? <EmptyState icon={SearchX} title="No incidents match these filters" action={<Button variant="secondary" size="sm" onClick={clear}>Clear filters</Button>} />
            : <EmptyState title="No incidents yet">Incidents appear here when the monitor detects a problem.</EmptyState>
        ) : (
          <>
            <IncidentTable items={data.items} />
            <Pagination total={data.total} limit={data.limit} offset={data.offset} onChange={(o) => setFilter('offset', o ? String(o) : '')} />
          </>
        )}
      </Card>
    </div>
  )
}