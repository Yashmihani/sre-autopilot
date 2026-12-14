import { Monitor, Moon, Sun } from 'lucide-react'
import { Card, CardHeader, PageHeader } from '../components/common/Card'
import { Badge } from '../components/common/Badge'
import { ErrorState } from '../components/common/States'
import { Skeleton } from '../components/common/Skeleton'
import ModelStatus from '../components/agents/ModelStatus'
import UserAdmin from '../components/settings/UserAdmin'
import { useAuth } from '../context/AuthContext'
import { useTheme } from '../context/ThemeContext'
import { useToast } from '../context/ToastContext'
import { useApi } from '../hooks/useApi'
import { api, errorMessage } from '../lib/api'

const THEMES = [['light', 'Light', Sun], ['dark', 'Dark', Moon], ['system', 'System', Monitor]]

function Rows({ rows }) {
  return (
    <dl className="divide-y divide-line px-5">
      {rows.map(([k, v]) => (
        <div key={k} className="flex items-center justify-between gap-4 py-2.5">
          <dt className="text-[13px] text-muted">{k}</dt><dd className="text-right text-sm font-medium">{v}</dd>
        </div>
      ))}
    </dl>
  )
}

export default function Settings() {
  const { user, can } = useAuth()
  const { pref, setTheme } = useTheme()
  const toast = useToast()
  const settings = useApi('/api/settings')
  const model = useApi('/api/ai/models/status', { interval: 30000 })
  const s = settings.data

  async function setAuto(enabled) {
    try {
      await api.put('/api/settings/auto-investigate', { enabled })
      toast.success(enabled ? 'Auto-investigation on' : 'Auto-investigation off', 'Applies until the API restarts.')
    } catch (err) { toast.error('Could not change the setting', errorMessage(err)) }
    settings.refresh()
  }

  return (
    <div>
      <PageHeader title="Settings" subtitle="Preferences, and the configuration this deployment is running with" />
      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader title="Appearance" />
          <div className="p-5">
            <div role="radiogroup" aria-label="Theme" className="grid grid-cols-3 gap-2">
              {THEMES.map(([id, label, Icon]) => (
                <button key={id} type="button" role="radio" aria-checked={pref === id} onClick={() => setTheme(id)}
                  className={`flex flex-col items-center gap-1.5 rounded-lg border px-3 py-3 text-sm transition-colors ${pref === id ? 'border-accent bg-accent/10 text-accent' : 'border-line text-muted hover:bg-bg-2 hover:text-ink'}`}>
                  <Icon className="h-5 w-5" />{label}
                </button>
              ))}
            </div>
            <p className="mt-3 text-xs text-muted">Saved in this browser only.</p>
          </div>
        </Card>

        <Card>
          <CardHeader title="Your account" />
          <Rows rows={[['Username', user.username], ['Email', user.email], ['Role', <span className="capitalize">{user.role}</span>],
            ['Permissions', <span className="text-[13px] font-normal text-muted">{user.permissions.length} granted</span>]]} />
        </Card>

        <Card>
          <CardHeader title="AI model" subtitle="Read-only: set in the server environment" />
          {model.error && !model.data ? <ErrorState message={model.error} onRetry={model.reload} /> : <ModelStatus status={model.data} />}
          {s && (
            <div className="border-t border-line">
              <Rows rows={[
                ['Agent engine', s.ai.agent_engine], ['Model call timeout', `${s.ai.timeout_seconds} s`],
                ['Context window', `${s.ai.context_tokens} tokens`],
                ['Auto-investigate detected incidents', s.ai.auto_investigate == null ? 'n/a' : (
                  can('manage:settings')
                    ? <button type="button" role="switch" aria-checked={s.ai.auto_investigate} onClick={() => setAuto(!s.ai.auto_investigate)}
                        className={`relative h-6 w-11 rounded-full transition-colors ${s.ai.auto_investigate ? 'bg-accent' : 'bg-line'}`}>
                        <span className={`absolute top-0.5 h-5 w-5 rounded-full bg-white transition-all ${s.ai.auto_investigate ? 'left-[1.375rem]' : 'left-0.5'}`} />
                        <span className="sr-only">Auto-investigate</span>
                      </button>
                    : <Badge tone={s.ai.auto_investigate ? 'ok' : 'neutral'}>{s.ai.auto_investigate ? 'on' : 'off'}</Badge>)],
              ]} />
              <p className="px-5 pb-4 text-xs text-muted">The auto-investigate switch is in memory and returns to its configured value when the API restarts.</p>
            </div>
          )}
        </Card>

        <Card>
          <CardHeader title="Infrastructure and monitoring" subtitle="Read-only: set in the server environment" />
          {settings.error && !s ? <ErrorState message={settings.error} onRetry={settings.reload} /> : !s ? <div className="p-5"><Skeleton className="h-48 w-full" /></div> : (
            <Rows rows={[
              ['Infrastructure mode', s.environment.simulated_infrastructure ? <Badge tone="warn">Simulated (cloud)</Badge> : <Badge>Local Docker</Badge>],
              ['Environment', s.environment.app_env],
              ['Monitoring loop', s.monitoring.enabled ? <Badge tone="ok" dot>running</Badge> : <Badge tone="warn">disabled</Badge>],
              ['Sampling interval', `${s.monitoring.interval_seconds} s`],
              ['Detection: samples in a row', s.monitoring.consecutive_samples],
              ['CPU / memory thresholds', `${s.monitoring.cpu_threshold}% / ${s.monitoring.memory_threshold}%`],
              ['Error-rate threshold', `${Math.round(s.monitoring.error_rate_threshold * 100)}%`],
              ['p95 latency threshold', `${s.monitoring.latency_p95_ms} ms`],
              ['Incident cooldown', `${s.monitoring.incident_cooldown_seconds} s`],
              ['Metric retention', `${s.monitoring.metrics_retention_hours} h`],
              ['Approval expiry', `${s.safety.approval_ttl_minutes} min`],
              ['Action timeout', `${s.safety.action_timeout_seconds} s`],
            ]} />
          )}
        </Card>

        {can('manage:users') && (
          <Card className="lg:col-span-2">
            <CardHeader title="Users" subtitle="New accounts start as viewers. Role changes apply immediately." />
            <UserAdmin />
          </Card>
        )}
      </div>
    </div>
  )
}