import { createContext, useCallback, useContext, useMemo, useRef, useState } from 'react'
import { AlertTriangle, CheckCircle2, Info, X, XCircle } from 'lucide-react'

const ToastCtx = createContext(null)

const STYLE = {
  success: { icon: CheckCircle2, color: 'text-ok' },
  error: { icon: XCircle, color: 'text-crit' },
  warning: { icon: AlertTriangle, color: 'text-warn' },
  info: { icon: Info, color: 'text-info' },
}

export function ToastProvider({ children }) {
  const [items, setItems] = useState([])
  const idRef = useRef(0)

  const dismiss = useCallback((id) => setItems((xs) => xs.filter((x) => x.id !== id)), [])
  const push = useCallback(({ type = 'info', title, message }) => {
    const id = ++idRef.current
    setItems((xs) => [...xs.slice(-3), { id, type, title, message }])
    setTimeout(() => dismiss(id), type === 'error' ? 8000 : 5000)
  }, [dismiss])

  const api = useMemo(() => ({
    push,
    success: (title, message) => push({ type: 'success', title, message }),
    error: (title, message) => push({ type: 'error', title, message }),
    warning: (title, message) => push({ type: 'warning', title, message }),
    info: (title, message) => push({ type: 'info', title, message }),
  }), [push])

  return (
    <ToastCtx.Provider value={api}>
      {children}
      <div aria-live="polite" className="pointer-events-none fixed bottom-4 right-4 z-[60] flex w-[min(24rem,calc(100vw-2rem))] flex-col gap-2">
        {items.map((t) => {
          const { icon: Icon, color } = STYLE[t.type] || STYLE.info
          return (
            <div key={t.id} role="status" className="card pointer-events-auto flex items-start gap-3 p-3 shadow-pop">
              <Icon className={`mt-0.5 h-[18px] w-[18px] shrink-0 ${color}`} />
              <div className="min-w-0 flex-1">
                <p className="text-sm font-medium">{t.title}</p>
                {t.message && <p className="mt-0.5 break-words text-[13px] text-muted">{t.message}</p>}
              </div>
              <button type="button" aria-label="Dismiss" onClick={() => dismiss(t.id)} className="text-muted hover:text-ink">
                <X className="h-4 w-4" />
              </button>
            </div>
          )
        })}
      </div>
    </ToastCtx.Provider>
  )
}

export const useToast = () => useContext(ToastCtx)