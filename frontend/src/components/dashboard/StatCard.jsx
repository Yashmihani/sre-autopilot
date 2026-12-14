import { Skeleton } from '../common/Skeleton'

const TONES = { neutral: 'bg-bg-2 text-muted', ok: 'bg-ok/10 text-ok', warn: 'bg-warn/10 text-warn', crit: 'bg-crit/10 text-crit', accent: 'bg-accent/10 text-accent' }

export default function StatCard({ label, value, hint, icon: Icon, tone = 'neutral', loading }) {
  return (
    <div className="card p-5">
      <div className="flex items-start justify-between">
        <p className="text-[13px] font-medium text-muted">{label}</p>
        <span className={`grid h-8 w-8 place-items-center rounded-lg ${TONES[tone]}`}><Icon className="h-4 w-4" /></span>
      </div>
      {loading ? <Skeleton className="mt-3 h-8 w-16" /> : <p className="mt-2 text-[28px] font-semibold leading-none tracking-tight">{value}</p>}
      {hint && <p className="mt-2 text-xs text-muted">{hint}</p>}
    </div>
  )
}