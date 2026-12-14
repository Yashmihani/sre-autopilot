import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import useThemeColors from '../../hooks/useThemeColors'

/** lines: [{ key, name, color }] where color is a PALETTE key. Null values leave a gap (no sample). */
export default function MetricChart({ data, lines, unit = '', domain, label }) {
  const c = useThemeColors()
  return (
    <div className="h-56" role="img" aria-label={label}>
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={data} margin={{ top: 6, right: 8, left: -16, bottom: 0 }}>
          <CartesianGrid stroke={c.line} vertical={false} />
          <XAxis dataKey="label" stroke={c.muted} tick={{ fontSize: 12 }} tickLine={false} axisLine={false} minTickGap={40} />
          <YAxis stroke={c.muted} tick={{ fontSize: 12 }} tickLine={false} axisLine={false} domain={domain || [0, 'auto']} unit={unit} />
          <Tooltip
            contentStyle={{ background: c.card, border: `1px solid ${c.line}`, borderRadius: 8, fontSize: 12, color: c.ink }}
            labelStyle={{ color: c.ink, fontWeight: 600 }}
            formatter={(v) => (v == null ? 'no sample' : `${v}${unit}`)}
          />
          {lines.length > 1 && <Legend iconType="plainline" wrapperStyle={{ fontSize: 12 }} />}
          {lines.map((l) => (
            <Line key={l.key} type="monotone" dataKey={l.key} name={l.name} stroke={c[l.color]} strokeWidth={2}
              dot={false} connectNulls={false} isAnimationActive={false} />
          ))}
        </LineChart>
      </ResponsiveContainer>
    </div>
  )
}