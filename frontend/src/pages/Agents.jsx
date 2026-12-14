import { useEffect, useState } from 'react'
import { Bot } from 'lucide-react'
import { Card, CardHeader, PageHeader } from '../components/common/Card'
import { Badge } from '../components/common/Badge'
import { EmptyState, ErrorState } from '../components/common/States'
import { Skeleton } from '../components/common/Skeleton'
import Tabs from '../components/common/Tabs'
import AgentCards from '../components/agents/AgentCards'
import ModelStatus from '../components/agents/ModelStatus'
import ExecutionDetail from '../components/agents/ExecutionDetail'
import { useApi } from '../hooks/useApi'
import useLiveRefresh from '../hooks/useLiveRefresh'
import { timeAgo } from '../lib/format'

const FILTERS = [['all', 'All'], ['orchestrator', 'Orchestrator'], ['triage', 'Triage'], ['mitigation', 'Mitigation']]
const TONE = { running: 'info', succeeded: 'ok', failed: 'crit' }

export default function Agents() {
  const agents = useApi('/api/ai/agents', { interval: 20000 })
  const model = useApi('/api/ai/models/status', { interval: 30000 })
  const activity = useApi('/api/ai/activity', { params: { limit: 100 }, interval: 30000 })
  const [filter, setFilter] = useState('all')
  const [selectedId, setSelectedId] = useState(null)

  useLiveRefresh(() => { agents.refresh(); activity.refresh() }, { types: ['agent.status', 'incident.updated'] })

  const items = (activity.data || []).filter((a) => filter === 'all' || a.agent === filter)
  useEffect(() => {
    if (!items.length) return
    if (selectedId == null || !items.some((a) => a.id === selectedId)) setSelectedId(items[0].id)
  }, [items, selectedId])
  const selected = items.find((a) => a.id === selectedId) || null

  return (
    <div>
      <PageHeader title="AI Agents" subtitle="What the agents did, which engine produced it, and the evidence trail" />

      <div className="grid gap-4 lg:grid-cols-3">
        <div className="lg:col-span-2">
          {agents.error && !agents.data ? <Card><ErrorState message={agents.error} onRetry={agents.reload} /></Card> : <AgentCards agents={agents.data} />}
        </div>
        <Card>
          <CardHeader title="Model status" />
          {model.error && !model.data ? <ErrorState message={model.error} onRetry={model.reload} /> : <ModelStatus status={model.data} />}
        </Card>
      </div>

      <div className="mt-4 grid gap-4 lg:grid-cols-5">
        <Card className="lg:col-span-2">
          <CardHeader title="Task history" subtitle="Newest first" />
          <div className="px-3"><Tabs value={filter} onChange={setFilter} tabs={FILTERS.map(([id, label]) => ({ id, label }))} /></div>
          {activity.loading && !activity.data ? <div className="space-y-3 p-5">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-12 w-full" />)}</div>
            : activity.error && !activity.data ? <ErrorState message={activity.error} onRetry={activity.reload} />
            : items.length === 0 ? <EmptyState icon={Bot} title="No runs yet">Agents run when an incident is detected or when you start an investigation.</EmptyState>
            : (
              <ul className="max-h-[44rem] divide-y divide-line overflow-y-auto">
                {items.map((a) => (
                  <li key={a.id}>
                    <button type="button" onClick={() => setSelectedId(a.id)} aria-current={a.id === selectedId}
                      className={`w-full px-5 py-3 text-left transition-colors hover:bg-bg-2 ${a.id === selectedId ? 'bg-accent/5' : ''}`}>
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-sm font-medium capitalize">{a.agent}</span>
                        <Badge tone={TONE[a.status] || 'neutral'} dot>{a.status}</Badge>
                        {a.agent !== 'orchestrator' && (a.used_fallback ? <Badge tone="warn">Rule-based</Badge> : <Badge tone="ok">{a.model || 'LLM'}</Badge>)}
                        <span className="ml-auto text-xs text-muted">{timeAgo(a.started_at)}</span>
                      </div>
                      <p className="mt-1 truncate text-[13px] text-muted">{a.incident_public_id} · {a.service}{a.summary ? ` · ${a.summary}` : ''}</p>
                    </button>
                  </li>
                ))}
              </ul>
            )}
        </Card>
        <Card className="lg:col-span-3">
          <CardHeader title="Run details" />
          <ExecutionDetail item={selected} />
        </Card>
      </div>
    </div>
  )
}