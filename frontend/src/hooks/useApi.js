import { useCallback, useEffect, useRef, useState } from 'react'
import { api, errorMessage } from '../lib/api'

/** GET helper with loading/error state, optional polling and stale-response protection. */
export function useApi(path, { params, interval = 0, enabled = true } = {}) {
  const [state, setState] = useState({ data: null, error: null, loading: enabled })
  const key = JSON.stringify(params ?? {})
  const reqId = useRef(0)
  const alive = useRef(true)

  const load = useCallback(async (silent = false) => {
    const id = ++reqId.current
    if (!silent) setState((s) => ({ ...s, loading: true, error: null }))
    try {
      const res = await api.get(path, { params: JSON.parse(key) })
      if (alive.current && id === reqId.current) setState({ data: res.data, error: null, loading: false })
    } catch (err) {
      if (alive.current && id === reqId.current) {
        setState((s) => ({ data: silent ? s.data : null, error: errorMessage(err), loading: false }))
      }
    }
  }, [path, key])

  useEffect(() => {
    alive.current = true
    if (!enabled) return undefined
    load(false)
    const timer = interval ? setInterval(() => load(true), interval) : null
    return () => { alive.current = false; if (timer) clearInterval(timer) }
  }, [load, interval, enabled])

  const reload = useCallback(() => load(false), [load])
  const refresh = useCallback(() => load(true), [load])
  return { ...state, reload, refresh }
}