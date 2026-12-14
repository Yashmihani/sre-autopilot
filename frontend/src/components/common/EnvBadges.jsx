import { useApi } from '../../hooks/useApi'
import { Badge } from './Badge'

/** Honest environment labels, driven by real endpoints (never assumed). */
export default function EnvBadges() {
  const health = useApi('/api/health', { interval: 15000 })
  const models = useApi('/api/ai/models/status', { interval: 30000 })
  const h = health.data
  const m = models.data

  if (health.error && !h) return <Badge tone="crit" dot title={health.error}>API unreachable</Badge>
  if (!h) return null

  return (
    <div className="flex items-center gap-2">
      {h.infra_mode === 'cloud_sim' ? (
        <Badge tone="warn" title="Cloud mode: services are simulated in memory, not real containers">Simulated infrastructure</Badge>
      ) : h.executor_reachable === false ? (
        <Badge tone="crit" dot title="Recovery actions will fail until the executor is running">Executor offline</Badge>
      ) : (
        <Badge tone="neutral" title="Local Docker containers, recovery through the restricted executor">Local Docker</Badge>
      )}
      {m && (m.fallback_active ? (
        <Badge tone="warn" title="Investigations use the deterministic rule engine, not an LLM">Fallback AI</Badge>
      ) : (
        <Badge tone="ok" dot title="Investigations use the local LLM">{`LLM ${m.model ?? ''}`.trim()}</Badge>
      ))}
      {h.demo_mode && <Badge tone="info" title="Demo mode is enabled">Demo data</Badge>}
    </div>
  )
}