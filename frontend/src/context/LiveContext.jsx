import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react'
import { WS_URL, tokenStore } from "../lib/api";
import { useAuth } from './AuthContext'

const LiveCtx = createContext(null)

const NOTABLE = {
  'incident.created': (d) => ({ title: `Incident ${d.public_id ?? ''} detected`, detail: d.title, to: `/incidents/${d.public_id ?? d.id}`, tone: 'crit' }),
  'approval.requested': (d) => ({ title: 'Approval needed', detail: `${d.action} (${d.risk_level} risk)`, to: '/approvals', tone: 'warn' }),
  'approval.decided': (d) => ({ title: `Approval ${d.status}`, detail: d.action, to: '/approvals', tone: d.status === 'approved' ? 'ok' : 'neutral' }),
  'report.generated': (d) => ({ title: 'RCA report ready', detail: d.public_id, to: '/reports', tone: 'info' }),
}

export function LiveProvider({ children }) {
  const { user, logout } = useAuth()
  const userId = user?.id
  const [status, setStatus] = useState('offline') // offline | connecting | live
  const [notes, setNotes] = useState([])
  const [unread, setUnread] = useState(0)
  const listeners = useRef(new Set())
  const counter = useRef(0)

  const subscribe = useCallback((fn) => {
    listeners.current.add(fn)
    return () => listeners.current.delete(fn)
  }, [])
  const markRead = useCallback(() => setUnread(0), [])

  useEffect(() => {
    if (!userId) { setStatus('offline'); return undefined }
    let ws
    let timer
    let retry = 0
    let stopped = false

    const connect = () => {
      const token = tokenStore.get()
      if (!token || stopped) return
      setStatus('connecting')
      ws = new WebSocket(WS_URL)
      ws.onopen = () => ws.send(JSON.stringify({ type: 'auth', token }))  // first-message auth, never in the URL
      ws.onmessage = (ev) => {
        let msg
        try { msg = JSON.parse(ev.data) } catch { return }
        if (msg.type === 'auth.ok') { retry = 0; setStatus('live'); return }
        if (msg.type === 'pong') return
        listeners.current.forEach((fn) => { try { fn(msg) } catch { /* a bad listener must not break others */ } })
        const make = NOTABLE[msg.type]
        if (make) {
          const note = { id: ++counter.current, type: msg.type, ts: msg.ts, ...make(msg.data || {}) }
          setNotes((n) => [note, ...n].slice(0, 30))
          setUnread((u) => u + 1)
        }
      }
      ws.onclose = (ev) => {
        if (stopped) return
        setStatus('offline')
        if (ev.code === 4401) { logout(); return }  // token expired or invalid
        timer = setTimeout(connect, Math.min(30000, 1000 * 2 ** retry++))
      }
    }

    connect()
    const ping = setInterval(() => { if (ws?.readyState === 1) ws.send('{"type":"ping"}') }, 25000)
    return () => {
      stopped = true
      clearTimeout(timer)
      clearInterval(ping)
      ws?.close()
    }
  }, [userId, logout])

  const value = useMemo(() => ({ status, notes, unread, markRead, subscribe }), [status, notes, unread, markRead, subscribe])
  return <LiveCtx.Provider value={value}>{children}</LiveCtx.Provider>
}

export const useLive = () => useContext(LiveCtx)