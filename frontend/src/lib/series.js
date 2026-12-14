const KEYS = ['cpu_percent', 'memory_percent', 'error_rate', 'p95_ms']

const maxOrNull = (vals) => {
  const v = vals.filter((x) => x != null)
  return v.length ? Math.max(...v) : null
}

/** Reduce points to at most `max` buckets, keeping the MAX per bucket so spikes stay visible. */
export function toSeries(points, max = 240) {
  const step = Math.max(1, Math.ceil(points.length / max))
  const out = []
  for (let i = 0; i < points.length; i += step) {
    const bucket = points.slice(i, i + step)
    const m = Object.fromEntries(KEYS.map((k) => [k, maxOrNull(bucket.map((p) => p[k]))]))
    out.push({
      ts: bucket[0].ts,
      label: new Date(bucket[0].ts).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
      cpu: m.cpu_percent,
      mem: m.memory_percent,
      err: m.error_rate == null ? null : Number((m.error_rate * 100).toFixed(2)),
      p95: m.p95_ms,
    })
  }
  return out
}