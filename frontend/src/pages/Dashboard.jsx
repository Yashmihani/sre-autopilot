import { useState } from 'react'
import { Link } from 'react-router-dom'
import { AlertTriangle, CheckCircle2, Layers, Server } from 'lucide-react'
import { Card, CardHeader, PageHeader } from '../components/common/Card'
import { HealthBadge } from '../components/common/Badge'
import { EmptyState, ErrorState } from '../components/common/States'
import { Skeleton } from '../components/common/Skeleton'
import { INPUT } from '../lib/ui'
import { duration } from '../lib/format'
import { useApi } from '../hooks/useApi'
import useLiveRefresh from '../hooks/useLiveRefresh'
import StatCard from '../components/dashboard/StatCard'
import TrendChart from '../components/dashboard/TrendChart'
import ServiceHealthList from '../components/dashboard/ServiceHealthList'
import AgentActivity from '../components/dashboard/AgentActivity'
import QuickSimulation from '../components/dashboard/QuickSimulation'
import IncidentTable from '../components/incidents/IncidentTable'

export default function Dashboard() {
  const [days, setDays] = useState(7)
  const overview = useApi('/api/dashboard/overview', { interval: 30000 })
  const metrics = useApi('/api/dashboard/metrics', { params: { days }, interval: 60000 })
  const activity = useApi('/api/ai/activity', { params: { limit: 6 } })

  useLiveRefresh(() => { overview.refresh(); activity.refresh() },
    { types: ['incident.', 'approval.', 'plan.updated', 'agent.status', 'metrics.tick'] })
  useLiveRefresh(() => metrics.refresh(), { types: ['incident.created'] })

  const o = overview.data
  if (overview.error && !o) {
    return <div><PageHeader title="Dashboard" /><Card><ErrorState message={overview.error} onRetry={overview.reload} /></Card></div>
  }
  const loading = !o
  const trend = metrics.data?.trend || []
  const trendEmpty = trend.every((d) => d.total === 0)

  return (
    <div>
      <PageHeader title="Dashboard" subtitle="Live overview of incidents, services and AI agent activity" />

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <StatCard label="Total incidents" value={o?.total_incidents} icon={Layers} loading={loading} hint="All time" />
        <StatCard label="Active incidents" value={o?.active_incidents} icon={AlertTriangle} tone={o?.active_incidents ? 'crit' : 'ok'} loading={loading}
          hint={o ? `${o.active_by_severity.critical} critical · ${o.active_by_severity.high} high` : ''} />
        <StatCard label="Resolved incidents" value={o?.resolved_incidents} icon={CheckCircle2} tone="ok" loading={loading}
          hint={o?.pending_approvals ? `${o.pending_approvals} approval(s) waiting` : 'No approvals waiting'} />
        <StatCard label="Monitored services" value={o?.monitored_services} icon={Server} tone="accent" loading={loading} hint="Simulated logistics services" />
      </div>

      <div className="mt-4 grid gap-4 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader
            title="Incident trend"
            subtitle={metrics.data?.mttr_seconds != null
              ? `Mean time from detection to resolution: ${duration(metrics.data.mttr_seconds)}`
              : 'Incidents per day by severity'}
            action={(
              <select aria-label="Time range" value={days} onChange={(e) => setDays(Number(e.target.value))} className={INPUT}>
                <option value={7}>7 days</option><option value={14}>14 days</option><option value={30}>30 days</option>
              </select>
            )}
          />
          <div className="p-5">
            {metrics.loading && !metrics.data ? <Skeleton className="h-60 w-full" />
              : metrics.error && !metrics.data ? <ErrorState message={metrics.error} onRetry={metrics.reload} />
              : trendEmpty ? <EmptyState icon={CheckCircle2} title="No incidents in this period" />
              : <TrendChart data={trend} />}
          </div>
        </Card>

        <Card>
          <CardHeader title="System health" subtitle="From the latest service samples" />
          <div className="p-5">
            {loading ? <Skeleton className="h-24 w-full" /> : (
              <>
                <div className="flex items-end gap-3">
                  <span className="text-[40px] font-semibold leading-none tracking-tight">{o.health_score ?? '-'}{o.health_score != null && <span className="text-xl text-muted">%</span>}</span>
                  <HealthBadge value={o.health_overall} />
                </div>
                <dl className="mt-5 grid grid-cols-2 gap-3 text-[13px]">
                  {['healthy', 'degraded', 'unhealthy', 'unknown'].map((k) => (
                    <div key={k} className="flex items-center justify-between rounded-lg bg-bg-2 px-3 py-2">
                      <dt className="capitalize text-muted">{k}</dt><dd className="font-semibold">{o.health_counts[k] ?? 0}</dd>
                    </div>
                  ))}
                </dl>
              </>
            )}
          </div>
        </Card>
      </div>

      <div className="mt-4 grid gap-4 lg:grid-cols-3">
        <Card className="lg:col-span-1">
          <CardHeader title="Service health" action={<Link to="/monitoring" className="text-[13px] text-accent hover:underline">Details</Link>} />
          {loading ? <div className="space-y-3 p-5">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-9 w-full" />)}</div> : <ServiceHealthList services={o.services} />}
        </Card>
        <Card className="lg:col-span-2">
          <CardHeader title="Recent incidents" action={<Link to="/incidents" className="text-[13px] text-accent hover:underline">View all</Link>} />
          {loading ? <div className="space-y-3 p-5">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-9 w-full" />)}</div>
            : o.recent_incidents.length ? <IncidentTable items={o.recent_incidents} compact />
            : <EmptyState icon={CheckCircle2} title="No incidents yet">Detected incidents will appear here.</EmptyState>}
        </Card>
      </div>

      <div className="mt-4 grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader title="AI agent activity" subtitle="Latest runs" action={<Link to="/agents" className="text-[13px] text-accent hover:underline">All activity</Link>} />
          {activity.loading && !activity.data ? <div className="space-y-3 p-5">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-9 w-full" />)}</div>
            : activity.error && !activity.data ? <ErrorState message={activity.error} onRetry={activity.reload} />
            : <AgentActivity items={activity.data || []} />}
        </Card>
        <Card>
          <CardHeader title="Quick simulation" subtitle="Inject a controlled fault" />
          <QuickSimulation services={o?.services || []} />
        </Card>
      </div>
    </div>
  )
}