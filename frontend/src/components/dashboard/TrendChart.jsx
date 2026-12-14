import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import useThemeColors from '../../hooks/useThemeColors'

const SERIES = [['low', 'accent2'], ['medium', 'info'], ['high', 'warn'], ['critical', 'crit']]

export default function TrendChart({ data }) {
  const c = useThemeColors()
  return (
    <div>
      <div className="mb-2 flex flex-wrap gap-4 text-xs text-muted">
        {SERIES.map(([name, color]) => (
          <span key={name} className="flex items-center gap-1.5">
            <span className="h-2 w-2 rounded-sm" style={{ background: c[color] }} />{name}
          </span>
        ))}
      </div>
      <div className="h-60" role="img" aria-label="Incidents per day by severity">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={data} margin={{ top: 4, right: 4, left: -20, bottom: 0 }}>
            <CartesianGrid stroke={c.line} vertical={false} />
            <XAxis dataKey="date" tickFormatter={(d) => d.slice(5)} stroke={c.muted} tick={{ fontSize: 12 }} tickLine={false} axisLine={false} />
            <YAxis allowDecimals={false} stroke={c.muted} tick={{ fontSize: 12 }} tickLine={false} axisLine={false} />
            <Tooltip
              cursor={{ fill: c.line, opacity: 0.4 }}
              contentStyle={{ background: c.card, border: `1px solid ${c.line}`, borderRadius: 8, fontSize: 12, color: c.ink }}
              labelStyle={{ color: c.ink, fontWeight: 600 }}
            />
            {SERIES.map(([name, color], i) => (
              <Bar key={name} dataKey={name} stackId="sev" fill={c[color]} radius={i === SERIES.length - 1 ? [3, 3, 0, 0] : 0} maxBarSize={36} />
            ))}
          </BarChart>
        </ResponsiveContainer>
      </div>
    </div>
  )
}