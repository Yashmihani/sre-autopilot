import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'

const ThemeCtx = createContext(null)
const KEY = 'sre-theme'

function initialPref() {
  try {
    const s = localStorage.getItem(KEY)
    if (s === 'light' || s === 'dark' || s === 'system') return s
  } catch { /* ignore */ }
  return 'system'
}

export function ThemeProvider({ children }) {
  const [pref, setPref] = useState(initialPref)
  const [systemDark, setSystemDark] = useState(() => window.matchMedia('(prefers-color-scheme: dark)').matches)

  useEffect(() => {
    const mq = window.matchMedia('(prefers-color-scheme: dark)')
    const on = (e) => setSystemDark(e.matches)
    mq.addEventListener('change', on)
    return () => mq.removeEventListener('change', on)
  }, [])

  const dark = pref === 'dark' || (pref === 'system' && systemDark)
  useEffect(() => { document.documentElement.classList.toggle('dark', dark) }, [dark])

  const setTheme = useCallback((p) => {
    setPref(p)
    try { localStorage.setItem(KEY, p) } catch { /* ignore */ }
  }, [])

  const value = useMemo(() => ({ pref, dark, setTheme }), [pref, dark, setTheme])
  return <ThemeCtx.Provider value={value}>{children}</ThemeCtx.Provider>
}

export const useTheme = () => useContext(ThemeCtx)