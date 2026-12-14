import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react'
import { api, setUnauthorizedHandler, tokenStore } from '../lib/api'
import { useToast } from './ToastContext'

const AuthCtx = createContext(null)

export function AuthProvider({ children }) {
  const toast = useToast()
  const [user, setUser] = useState(null)
  const [booting, setBooting] = useState(() => !!tokenStore.get())
  const userRef = useRef(null)
  userRef.current = user

  const logout = useCallback(() => {
    tokenStore.clear()
    setUser(null)
  }, [])

  useEffect(() => {
    setUnauthorizedHandler(() => {
      if (!userRef.current) return
      tokenStore.clear()
      setUser(null)
      toast.info('Session expired', 'Please sign in again.')
    })
  }, [toast])

  useEffect(() => {
    if (!tokenStore.get()) return undefined
    let live = true
    api.get('/api/auth/me')
      .then((r) => live && setUser(r.data))
      .catch((err) => { if (err.response?.status === 401) tokenStore.clear() })  // keep the token on network errors
      .finally(() => live && setBooting(false))
    return () => { live = false }
  }, [])

  const login = useCallback(async (email, password) => {
    const { data } = await api.post('/api/auth/login', { email, password })
    tokenStore.set(data.access_token)
    setUser(data.user)
    return data.user
  }, [])

  const register = useCallback(async ({ email, username, password }) => {
    await api.post('/api/auth/register', { email, username, password })
    return login(email, password)
  }, [login])

  const can = useCallback((code) => !!userRef.current?.permissions?.includes(code), [])

  const value = useMemo(() => ({ user, booting, login, register, logout, can }), [user, booting, login, register, logout, can])
  return <AuthCtx.Provider value={value}>{children}</AuthCtx.Provider>
}

export const useAuth = () => useContext(AuthCtx)