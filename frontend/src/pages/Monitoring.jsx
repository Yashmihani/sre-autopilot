import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { Activity, Cpu, Server } from 'lucide-react'
import { Card, CardHeader, PageHeader } from '../components/common/Card'
import { HealthBadge } from '../components/common/Badge'
import { EmptyState, ErrorState } from '../components/common/States'
import { Skeleton } from '../components/common/Skeleton'
import StatCard from '../components/dashboard/StatCard'
import ServiceTable from '../components/monitoring/ServiceTable'
import MetricChart from '../components/monitoring/MetricChart'
import { useApi } from '../hooks/useApi'
import useLiveRefresh from '../hooks/useLiveRefresh'
import { toSeries } from '../lib/series'
import { INPUT } from '../lib/ui'

const RANGES = [['1h', 'Last hour'], ['6h', 'Last 6 hours'], ['24h', 'Last 24 hours']]
const fmt = (v) => (v == null ? '-' : `${v.toFixed(0)}%`)

export default function Monitoring() {
  const [selected, setSelected] = useState(null)
  const [range, setRange] = useState('1h')

  const overview = useApi('/api/monitoring/metrics', { interval: 30000 })
  const services = overview.data?.services || []
  useEffect(() => { if (selected == null && services.length) setSelected(services[0].id) }, [services, selected])

  const metrics = useApi(`/api/services/${selected}/metrics`, { params: { range }, enabled: selected != null })
  const health = useApi(`/api/services/${selected}/health`, { enabled: selected != null })
  useLiveRefresh(() => { overview.refresh(); metrics.refresh(); health.refresh() }, { types: ['metrics.tick'] })

  const series = useMemo(() => toSeries(metrics.data || []), [metrics.data])
  const current = services.find((s) => s.id === selected)
  const counts = services.reduce((a, s) => ({ ...a, [s.health]: (a[s.health] || 0) + 1 }), {})

  if (overview.error && !overview.data) {
    return <div><PageHeader title="Monitoring" /><Card><ErrorState message={overview.error} onRetry={overview.reload} /></Card></div>
  }
  const loading = !overview.data

  return (
    <div>
      <PageHeader title="Monitoring" subtitle="Per-service resource usage, error rate and latency from the monitoring loop" />

      <div className="grid gap-4 sm:grid-cols-3">
        <StatCard label="Average CPU" value={fmt(overview.data?.avg_cpu_percent)} icon={Cpu} tone="accent" loading={loading} hint="Services with a recent sample" />
        <StatCard label="Average memory" value={fmt(overview.data?.avg_memory_percent)} icon={Activity} tone="accent" loading={loading} hint="Services with a recent sample" />
        <StatCard label="Healthy services" value={`${counts.healthy || 0} / ${services.length}`} icon={Server}
          tone={counts.unhealthy ? 'crit' : counts.degraded ? 'warn' : 'ok'} loading={loading}
          hint={`${counts.degraded || 0} degraded · ${counts.unhealthy || 0} unhealthy · ${counts.unknown || 0} no data`} />
      </div>

      <Card className="mt-4">
        <CardHeader title="Services" subtitle="Select a service to see its history" />
        {loading ? <div className="space-y-3 p-5">{[0, 1, 2, 3, 4].map((i) => <Skeleton key={i} className="h-10 w-full" />)}</div>
          : <ServiceTable services={services} selectedId={selected} onSelect={setSelected} />}
      </Card>

      {current && (
        <Card className="mt-4">
          <CardHeader
            title={current.name}
            subtitle={health.data ? `${health.data.open_incidents} unresolved incident(s) on this service` : undefined}
            action={(
              <div className="flex items-center gap-3">
                <HealthBadge value={current.health} />
                {health.data?.open_incidents > 0 && <Link to="/incidents" className="text-[13px] text-accent hover:underline">View incidents</Link>}
                <select aria-label="Time range" value={range} onChange={(e) => setRange(e.target.value)} className={INPUT}>
                  {RANGES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                </select>
              </div>
            )}
          />
          <div className="p-5">
            {metrics.loading && !metrics.data ? <Skeleton className="h-56 w-full" />
              : metrics.error && !metrics.data ? <ErrorState message={metrics.error} onRetry={metrics.reload} />
              : series.length === 0 ? (
                <EmptyState icon={Activity} title="No samples in this range">The monitor stores one sample per service every few seconds while the backend is running.</EmptyState>
              ) : (
                <div className="grid gap-6 lg:grid-cols-2">
                  <div className="lg:col-span-2">
                    <p className="mb-2 text-[13px] font-medium">CPU and memory <span className="font-normal text-muted">(% , peak per interval)</span></p>
                    <MetricChart data={series} unit="%" domain={[0, 100]} label="CPU and memory over time"
                      lines={[{ key: 'cpu', name: 'CPU', color: 'accent' }, { key: 'mem', name: 'Memory', color: 'steel' }]} />
                  </div>
                  <div>
                    <p className="mb-2 text-[13px] font-medium">Error rate <span className="font-normal text-muted">(%)</span></p>
                    <MetricChart data={series} unit="%" label="Error rate over time" lines={[{ key: 'err', name: 'Error rate', color: 'crit' }]} />
                  </div>
                  <div>
                    <p className="mb-2 text-[13px] font-medium">Response time p95 <span className="font-normal text-muted">(ms)</span></p>
                    <MetricChart data={series} unit=" ms" label="p95 latency over time" lines={[{ key: 'p95', name: 'p95', color: 'warn' }]} />
                  </div>
                </div>
              )}
            <p className="mt-4 text-xs text-muted">Gaps mean no sample was collected (the service was unreachable or the monitor was not running). Long ranges show the peak of each interval so short spikes stay visible.</p>
          </div>
        </Card>
      )}
    </div>
  )
}