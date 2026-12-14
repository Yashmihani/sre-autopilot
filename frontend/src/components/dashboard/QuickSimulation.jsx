import { useEffect, useState } from 'react'
import { FlaskConical } from 'lucide-react'
import { api, errorMessage } from '../../lib/api'
import { useAuth } from '../../context/AuthContext'
import { useToast } from '../../context/ToastContext'
import { useApi } from '../../hooks/useApi'
import { INPUT } from '../../lib/ui'
import Button from '../common/button'
import ConfirmDialog from '../common/ConfirmDialog'
import { EmptyState } from '../common/States'

const DURATIONS = [60, 180, 300]

export default function QuickSimulation({ services }) {
  const { can } = useAuth()
  const toast = useToast()
  const allowed = can('simulate:trigger')
  const scenarios = useApi('/api/simulation/scenarios', { enabled: allowed })
  const [scenario, setScenario] = useState('')
  const [service, setService] = useState('')
  const [duration, setDuration] = useState(300)
  const [confirm, setConfirm] = useState(false)
  const [busy, setBusy] = useState(false)

  const list = scenarios.data || []
  useEffect(() => {
    if (list.length && !scenario) { setScenario(list[0].id); setService(list[0].default_service) }
  }, [list, scenario])

  if (!allowed) {
    return <EmptyState icon={FlaskConical} title="Simulation is not available">Your role cannot run failure simulations.</EmptyState>
  }

  const onScenario = (id) => {
    setScenario(id)
    setService(list.find((s) => s.id === id)?.default_service || service)
  }

  async function trigger() {
    setBusy(true)
    try {
      await api.post('/api/simulation/trigger', { service, scenario, duration_seconds: duration })
      toast.success('Fault injected', `${service}: detection takes about 30 seconds.`)
      setConfirm(false)
    } catch (err) {
      toast.error('Could not inject the fault', errorMessage(err))
    } finally { setBusy(false) }
  }

  async function clearFaults() {
    try {
      await api.post(`/api/simulation/clear/${encodeURIComponent(service)}`)
      toast.success('Faults cleared', service)
    } catch (err) { toast.error('Could not clear faults', errorMessage(err)) }
  }

  return (
    <div className="space-y-3 p-5">
      <p className="text-[13px] text-muted">Injects a controlled fault into a simulated service. The platform detects and handles it like a real incident.</p>
      <div className="grid gap-3 sm:grid-cols-2">
        <label className="text-[13px] font-medium">Scenario
          <select aria-label="Scenario" value={scenario} onChange={(e) => onScenario(e.target.value)} className={`${INPUT} mt-1.5 w-full`}>
            {list.map((s) => <option key={s.id} value={s.id}>{s.description}</option>)}
          </select>
        </label>
        <label className="text-[13px] font-medium">Service
          <select aria-label="Service" value={service} onChange={(e) => setService(e.target.value)} className={`${INPUT} mt-1.5 w-full`}>
            {services.map((s) => <option key={s.id} value={s.name}>{s.name}</option>)}
          </select>
        </label>
        <label className="text-[13px] font-medium">Duration
          <select aria-label="Duration" value={duration} onChange={(e) => setDuration(Number(e.target.value))} className={`${INPUT} mt-1.5 w-full`}>
            {DURATIONS.map((d) => <option key={d} value={d}>{d / 60} min</option>)}
          </select>
        </label>
      </div>
      <div className="flex gap-2">
        <Button onClick={() => setConfirm(true)} disabled={!scenario || !service}>Inject fault</Button>
        <Button variant="secondary" onClick={clearFaults} disabled={!service}>Clear faults on service</Button>
      </div>
      <ConfirmDialog
        open={confirm} busy={busy} title="Inject a fault?" confirmLabel="Inject fault" onConfirm={trigger} onCancel={() => setConfirm(false)}
        message={`This starts "${list.find((s) => s.id === scenario)?.description}" on ${service} for ${duration / 60} min. It is a simulation, but agents will respond to it for real.`}
      />
    </div>
  )
}